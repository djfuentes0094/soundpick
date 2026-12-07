"""Where candidate sounds come from: your own folders and Freesound."""
from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, asdict
from pathlib import Path

import soundfile as sf

from .audio import AUDIO_EXTS


@dataclass
class Candidate:
    id: str
    source: str                      # "local" | "freesound"
    title: str
    path: str | None = None          # local file (original, or cached preview)
    tags: list = field(default_factory=list)
    description: str = ""
    license: str = "unknown"
    commercial_ok: bool | None = None
    author: str = ""
    url: str = ""
    duration: float | None = None
    source_rank: float | None = None  # 0..1 relevance prior from the source
    download_url: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Candidate":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


def _http_get(url: str, timeout: float = 25.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "soundpick/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def file_key(path: str | Path) -> str:
    p = Path(path)
    st = p.stat()
    return f"{p.resolve()}|{st.st_mtime_ns}|{st.st_size}"


class LocalFolderSource:
    """Your own sound library. Folder and file names double as tags."""

    def __init__(self, folders):
        self.folders = [Path(f).expanduser() for f in folders]

    def scan(self, limit: int = 20000):
        out = []
        for root in self.folders:
            if not root.exists():
                continue
            for p in sorted(root.rglob("*")):
                if len(out) >= limit:
                    return out
                if p.suffix.lower() not in AUDIO_EXTS or any(
                        part.startswith(".") for part in p.relative_to(root).parts):
                    continue
                rel = p.relative_to(root)
                words = re.split(r"[^a-z0-9]+", " ".join([*rel.parts[:-1], p.stem]).lower()
                                 .replace("_", " "))
                tags = [w for w in dict.fromkeys(words) if len(w) > 1 and not w.isdigit()]
                dur = None
                try:
                    info = sf.info(str(p))
                    dur = info.frames / info.samplerate
                except Exception:
                    pass
                out.append(Candidate(
                    id="local:" + hashlib.sha1(str(p.resolve()).encode()).hexdigest()[:12],
                    source="local", title=p.stem.replace("_", " ").replace("-", " "),
                    path=str(p.resolve()), tags=tags, license="your library",
                    commercial_ok=True, duration=dur))
        return out


def _license_info(url: str):
    u = (url or "").lower()
    if "publicdomain/zero" in u:
        return "CC0", True
    if "by-nc" in u:
        return "CC-BY-NC", False
    if "sampling" in u:
        return "Sampling+", False
    if "/by/" in u:
        return "CC-BY", True
    return "unknown", None


class FreesoundSource:
    """Freesound.org search. Uses 'previews' (HQ mp3): fine for picking and prototyping.

    For final shipping quality, open the sound's page and download the original.
    """
    API = "https://freesound.org/apiv2"
    FIELDS = "id,name,tags,description,license,duration,previews,username,url"

    def __init__(self, api_key: str, cache_dir: Path, http=None):
        self.key = api_key
        self.cache_dir = Path(cache_dir)
        self.http = http or _http_get

    def _search(self, query, min_dur, max_dur, limit):
        flt = ""
        if min_dur is not None or max_dur is not None:
            flt = f"duration:[{min_dur if min_dur is not None else 0} TO " \
                  f"{max_dur if max_dur is not None else '*'}]"
        params = {"query": query, "fields": self.FIELDS, "page_size": limit,
                  "sort": "score", "token": self.key}
        if flt:
            params["filter"] = flt
        url = f"{self.API}/search/text/?{urllib.parse.urlencode(params)}"
        return json.loads(self.http(url)).get("results", [])

    def search(self, keywords, min_dur=None, max_dur=None, limit=30):
        """Freesound ANDs every word, so try the full phrase, then shorter ones."""
        kws = list(dict.fromkeys(keywords))
        queries = [" ".join(kws)]
        if len(kws) > 3:
            queries.append(" ".join(kws[:3]))
        if len(kws) > 2:
            queries.append(" ".join(kws[:2]))
        if len(kws) > 1:
            queries.append(kws[0])
        seen, results = set(), []
        for q in dict.fromkeys(x for x in queries if x):
            try:
                rows = self._search(q, min_dur, max_dur, limit)
            except Exception:
                continue
            for r in rows:
                if r["id"] not in seen:
                    seen.add(r["id"])
                    results.append(r)
            if len(results) >= limit:
                break
        out = []
        for i, r in enumerate(results[:limit]):
            lic, ok = _license_info(r.get("license", ""))
            prev = r.get("previews", {}) or {}
            out.append(Candidate(
                id=f"freesound:{r['id']}", source="freesound", title=r.get("name", ""),
                tags=list(r.get("tags", [])), description=r.get("description", "") or "",
                license=lic, commercial_ok=ok, author=r.get("username", ""),
                url=r.get("url", ""), duration=r.get("duration"),
                source_rank=1 - i / max(len(results), 1),
                download_url=prev.get("preview-hq-mp3") or prev.get("preview-lq-mp3")))
        return out

    def ensure_local(self, cand: Candidate) -> bool:
        dest = self.cache_dir / f"freesound_{cand.id.split(':')[1]}.mp3"
        if not dest.exists():
            if not cand.download_url:
                return False
            try:
                dest.write_bytes(self.http(cand.download_url))
            except Exception:
                return False
        cand.path = str(dest)
        return True

    def fetch_many(self, cands, workers: int = 4):
        with ThreadPoolExecutor(workers) as ex:
            return list(ex.map(self.ensure_local, cands))
