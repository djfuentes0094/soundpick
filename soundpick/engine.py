"""The SoundPick engine: find -> pick + backups -> accept/next/refine/swap."""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .audio import analyze, features, load_audio
from .config import Config
from .embed import get_embedder
from .export import (default_format, export_audio, load_manifest, save_manifest, slugify)
from .index import Index
from .intent import apply_refinement, infer_kind, keywords, parse_absolute
from .rank import Prepared, Request, Scored, lexical, rank
from .sources import Candidate, FreesoundSource, LocalFolderSource, file_key
from .taste import TasteProfile

DEFAULT_LIMITS = {"sfx": (None, 30.0), "music": (5.0, None), "ambience": (5.0, None)}


@dataclass
class Session:
    id: str
    request: dict
    items: list = field(default_factory=list)   # Scored.to_dict() + "view", best first
    cursor: int = 0
    rejected: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    def visible(self) -> list:
        """Indices of items still on offer, starting at the current pick."""
        return [i for i in range(self.cursor, len(self.items))
                if self.items[i]["cand"]["id"] not in self.rejected]

    def view(self, n_backups: int = 3) -> dict:
        vis = self.visible()
        return {
            "session": self.id, "query": self.request["text"], "kind": self.request["kind"],
            "pick": self.items[vis[0]]["view"] if vis else None,
            "backups": [self.items[i]["view"] for i in vis[1:1 + n_backups]],
            "more_available": max(len(vis) - 1 - n_backups, 0),
            "notes": self.notes,
        }


class SoundPick:
    def __init__(self, cfg: Config | None = None, embedder=None, http=None):
        self.cfg = cfg or Config.load()
        self.embedder = embedder or get_embedder(self.cfg.embedder)
        self.index = Index(self.cfg.state_dir / "index.sqlite")
        self.profile = TasteProfile(self.cfg.profile_path)
        self.local = LocalFolderSource(self.cfg.folders)
        self.freesound = (FreesoundSource(self.cfg.freesound_key, self.cfg.cache_dir, http)
                          if self.cfg.freesound_key else None)

    # ---- diagnostics -------------------------------------------------
    def doctor(self) -> dict:
        import shutil
        return {
            "project": str(self.cfg.root_path),
            "sound_folders": [{"path": f, "exists": Path(f).exists()} for f in self.cfg.folders],
            "freesound": "key set" if self.freesound else "no key (set FREESOUND_API_KEY)",
            "matching": ("CLAP (audio<->text)" if self.embedder.available else self.embedder.reason),
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "indexed_files": self.index.count(),
            "taste_ratings": len(self.profile.ratings),
            "style": {"like": self.profile.like, "avoid": self.profile.avoid},
            "assets_dir": str(self.cfg.assets_path),
        }

    # ---- analysis ----------------------------------------------------
    def _prepare(self, cand: Candidate) -> Prepared | None:
        try:
            key = file_key(cand.path)
            got = self.index.get(key, self.embedder.name)
            if got is None or (got[1] is None and self.embedder.available):
                y, sr, dur = load_audio(cand.path)
                a = got[0] if got else analyze(y, sr, dur)
                emb = self.embedder.embed_audio(y, sr) if self.embedder.available else None
                self.index.put(key, a, emb, self.embedder.name)
            else:
                a, emb = got
            if not a.get("valid"):
                return None
            return Prepared(cand, a, features(a), key, emb)
        except Exception:
            return None

    def index_library(self, progress=None) -> int:
        n = 0
        cands = self.local.scan()
        for i, c in enumerate(cands):
            if self._prepare(c):
                n += 1
            if progress:
                progress(i + 1, len(cands))
        return n

    # ---- searching ---------------------------------------------------
    def _gather(self, req: Request, progress=None):
        kws = keywords(req.query_text())
        lo, hi = DEFAULT_LIMITS.get(req.kind, (None, None))
        lo = req.min_seconds if req.min_seconds is not None else lo
        hi = req.max_seconds if req.max_seconds is not None else hi
        prepared, notes = [], []

        if self.cfg.folders:
            local = []
            for c in self.local.scan():
                d = c.duration
                if d is not None and ((hi and d > hi * 2) or (lo and d < lo * 0.5)):
                    continue
                local.append(c)
            cached, fresh = [], []
            for c in local:
                got = self.index.get(file_key(c.path), self.embedder.name)
                done = got is not None and (got[1] is not None or not self.embedder.available)
                (cached if done else fresh).append(c)
            fresh.sort(key=lambda c: -lexical(c, kws)[0])
            skipped = max(len(fresh) - self.cfg.max_analyze, 0)
            if skipped:
                notes.append(f"{skipped} unanalysed library files skipped this time; "
                             f"run `soundpick index` once to include them all")
            for c in cached + fresh[: self.cfg.max_analyze]:
                p = self._prepare(c)
                if p:
                    prepared.append(p)
                if progress:
                    progress(len(prepared))

        if self.freesound:
            fk = list(kws) + (["loop"] if req.loop and "loop" not in kws else [])
            found = self.freesound.search(fk, lo, hi)
            if req.commercial_ok:
                found = [c for c in found if c.commercial_ok is not False]
            found = found[: self.cfg.freesound_fetch]
            self.freesound.fetch_many(found)
            for c in found:
                if c.path:
                    p = self._prepare(c)
                    if p:
                        prepared.append(p)
        elif not self.cfg.folders:
            notes.append("no sound folders or Freesound key configured: run `soundpick init`")
        if req.commercial_ok:
            prepared = [p for p in prepared if p.cand.commercial_ok is not False]
        return prepared, notes

    def find(self, text: str, kind: str = "auto", loop: bool | None = None,
             min_seconds: float | None = None, max_seconds: float | None = None,
             commercial_ok: bool | None = None, count: int = 4, progress=None) -> Session:
        kind = infer_kind(text) if kind in ("auto", "any", None) else kind
        if loop is None:
            loop = kind == "ambience"
        req = Request(text=text, kind=kind, loop=loop, min_seconds=min_seconds,
                      max_seconds=max_seconds,
                      commercial_ok=self.cfg.commercial_ok if commercial_ok is None else commercial_ok,
                      count=count, targets=parse_absolute(text, kind))
        prepared, notes = self._gather(req, progress)
        s = Session(id=uuid.uuid4().hex[:10], request=req.to_dict(), notes=notes)
        if not prepared:
            s.notes.append("no usable candidates found; try different words or add a sound folder")
        s.items = self._rank_items(prepared, req)
        self._save(s)
        return s

    def _rank_items(self, prepared, req: Request) -> list:
        text_emb = self.embedder.embed_text(req.query_text()) if self.embedder.available else None
        out = []
        for sc in rank(prepared, req, text_emb, self.profile):
            d = sc.to_dict()
            d["view"] = sc.view()
            out.append(d)
        return out

    # ---- sessions ----------------------------------------------------
    def _save(self, s: Session):
        (self.cfg.sessions_dir / f"{s.id}.json").write_text(json.dumps(s.__dict__))

    def load(self, sid: str) -> Session:
        f = self.cfg.sessions_dir / f"{sid}.json"
        if not f.exists():
            raise KeyError(f"unknown session {sid}")
        return Session(**json.loads(f.read_text()))

    def latest_session_id(self) -> str | None:
        files = sorted(self.cfg.sessions_dir.glob("*.json"), key=lambda p: p.stat().st_mtime)
        return files[-1].stem if files else None

    # ---- learning ----------------------------------------------------
    def _rate_key(self, sound_id, key, liked, weight=1.0):
        got = self.index.get(key, self.embedder.name)
        if got:
            self.profile.rate(sound_id, features(got[0]), got[1], liked, weight)

    def rate(self, sid: str, which, liked: bool):
        s = self.load(sid)
        for it in s.items:
            if it["cand"]["id"] == which or (isinstance(which, int) and it is s.items[which]):
                self._rate_key(it["cand"]["id"], it["key"], liked)
                return True
        return False

    def set_style(self, like=None, avoid=None):
        self.profile.set_style(like, avoid)

    # ---- session actions ----------------------------------------------
    def next_option(self, sid: str, learn: bool = True) -> dict:
        s = self.load(sid)
        vis = s.visible()
        if vis:
            it = s.items[vis[0]]
            s.rejected.append(it["cand"]["id"])
            if learn:
                self._rate_key(it["cand"]["id"], it["key"], False, weight=0.4)
            s.cursor = vis[0] + 1
        self._save(s)
        v = s.view()
        if not v["pick"]:
            v["notes"] = v["notes"] + ["that was the last option; try `refine` or new wording"]
        return v

    def refine(self, sid: str, text: str) -> dict:
        s = self.load(sid)
        req = Request.from_dict(s.request)
        vis = s.visible()
        ref = s.items[vis[0]]["feats"] if vis else {}
        req.targets = apply_refinement(req.targets, text, ref, req.kind)
        req.extra_terms = [*req.extra_terms, text]
        prepared = []
        for it in s.items:
            cand = Candidate.from_dict(it["cand"])
            got = self.index.get(it["key"], self.embedder.name)
            if got and got[0].get("valid") and cand.path:
                prepared.append(Prepared(cand, got[0], features(got[0]), it["key"], got[1]))
        items = self._rank_items(prepared, req)
        fresh = [i for i in items if i["cand"]["id"] not in s.rejected]
        old = [i for i in items if i["cand"]["id"] in s.rejected]
        s.request, s.items, s.cursor = req.to_dict(), fresh + old, 0
        s.notes = [f"refined: {text}"]
        self._save(s)
        return s.view()

    # ---- using a sound -------------------------------------------------
    def _entry_meta(self, it: dict) -> dict:
        v = dict(it["view"])
        v["path"] = it["cand"]["path"]
        v["key"] = it["key"]
        return v

    def accept(self, sid: str, name: str | None = None, choice: int = 0,
               fmt: str | None = None, normalize: bool | None = None) -> dict:
        s = self.load(sid)
        vis = s.visible()
        if not vis or choice >= len(vis):
            raise ValueError("no such option in this session")
        it = s.items[vis[choice]]
        req = Request.from_dict(s.request)
        name = slugify(name or req.text)
        kind = req.kind
        fmt = fmt or default_format(kind)
        norm = self.cfg.normalize if normalize is None else normalize
        dest = export_audio(it["cand"]["path"], self.cfg.assets_path / kind, name, kind, norm, fmt)
        backups = [self._entry_meta(s.items[i]) for i in vis if i != vis[choice]][:3]
        mpath = self.cfg.manifest_path
        m = load_manifest(mpath)
        m["sounds"][name] = {
            "file": f"{kind}/{dest.name}", "kind": kind, "query": req.text, "format": fmt,
            "chosen": self._entry_meta(it), "backups": backups, "normalized": norm,
            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        save_manifest(mpath, m)
        self._rate_key(it["cand"]["id"], it["key"], True)
        return {"name": name, "file": str(dest), "relative_file": f"{kind}/{dest.name}",
                "chosen": it["view"], "backups": [b for b in
                                                  (s.items[i]["view"] for i in vis if i != vis[choice])][:3],
                "manifest": str(mpath)}

    def swap(self, name: str, to: int = 0) -> dict:
        mpath = self.cfg.manifest_path
        m = load_manifest(mpath)
        e = m["sounds"].get(name)
        if not e:
            raise KeyError(f"no sound named {name!r} in {mpath}")
        if not e["backups"]:
            raise ValueError("no backups left for this sound; run find again")
        new = e["backups"].pop(to)
        old = e["chosen"]
        kind = e["kind"]
        dest = export_audio(new["path"], self.cfg.assets_path / kind, name, kind,
                            e.get("normalized", True), e.get("format"))
        e["backups"].append(old)
        e["chosen"] = new
        e["file"] = f"{kind}/{dest.name}"
        save_manifest(mpath, m)
        self._rate_key(old["id"], old["key"], False, weight=0.4)
        self._rate_key(new["id"], new["key"], True, weight=0.7)
        return {"name": name, "file": str(dest), "chosen": _public(new),
                "backups": [_public(b) for b in e["backups"]]}

    def manifest(self) -> dict:
        m = load_manifest(self.cfg.manifest_path)
        return {n: {"file": e["file"], "kind": e["kind"], "query": e["query"],
                    "chosen": _public(e["chosen"]),
                    "backups": [_public(b) for b in e["backups"]]}
                for n, e in m["sounds"].items()}

    def manifest_audio_path(self, name: str, n: int) -> Path:
        """n = -1 for the file in use, 0.. for backups."""
        e = load_manifest(self.cfg.manifest_path)["sounds"][name]
        if n < 0:
            return self.cfg.assets_path / e["file"]
        return Path(e["backups"][n]["path"])

    def session_audio_path(self, sid: str, sound_id: str) -> Path:
        for it in self.load(sid).items:
            if it["cand"]["id"] == sound_id:
                return Path(it["cand"]["path"])
        raise KeyError(sound_id)


def _public(meta: dict) -> dict:
    return {k: v for k, v in meta.items() if k not in ("path", "key")}
