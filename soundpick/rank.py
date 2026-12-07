"""Scoring, filtering and diverse top-N selection."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .embed import cos
from .intent import keywords, stem, tokens, closeness
from .sources import Candidate


@dataclass
class Request:
    text: str
    kind: str = "sfx"                    # sfx | music | ambience
    loop: bool = False
    min_seconds: float | None = None
    max_seconds: float | None = None
    commercial_ok: bool = True
    count: int = 4                       # 1 pick + (count-1) backups
    targets: dict = field(default_factory=dict)   # acoustic targets from descriptive words
    extra_terms: list = field(default_factory=list)

    def query_text(self) -> str:
        return ", ".join([self.text, *self.extra_terms]) if self.extra_terms else self.text

    def to_dict(self):
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Prepared:
    cand: Candidate
    a: dict
    feats: dict
    key: str
    emb: object = None


@dataclass
class Scored:
    cand: Candidate
    a: dict
    feats: dict
    key: str
    score: float
    breakdown: dict
    reasons: list
    warnings: list
    emb: object = None

    def view(self) -> dict:
        """What the UI / MCP clients see (no file paths or embeddings)."""
        c = self.cand
        return {
            "id": c.id, "title": c.title, "source": c.source, "license": c.license,
            "commercial_ok": c.commercial_ok, "author": c.author, "url": c.url,
            "duration": round(self.a.get("duration", 0.0), 2), "score": round(self.score, 3),
            "reasons": self.reasons, "warnings": self.warnings, "tags": c.tags[:8],
        }

    def to_dict(self) -> dict:
        return {"cand": self.cand.to_dict(), "key": self.key, "score": self.score,
                "breakdown": self.breakdown, "reasons": self.reasons,
                "warnings": self.warnings, "a": self.a, "feats": self.feats}


def _sig(x):
    return 1 / (1 + math.exp(-x))


def lexical(cand: Candidate, kws):
    if not kws:
        return 0.0, []
    strong = {stem(t) for t in tokens(cand.title)} | {
        stem(t) for tag in cand.tags for t in tokens(tag)}
    weak = {stem(t) for t in tokens(cand.description)}
    total, hits = 0.0, []
    for k in kws:
        if k in strong:
            total += 1.0
            hits.append(k)
        elif k in weak:
            total += 0.6
            hits.append(k)
    return total / len(kws), hits


def quality_score(a: dict):
    q = 1.0
    notes = []
    q -= min(a["clip_ratio"] * 20, 0.5)
    if a["clip_ratio"] >= 0.01:
        notes.append(f"clipping ({a['clip_ratio'] * 100:.1f}% of samples)")
    if a["lufs"] < -45:
        q -= 0.3
        notes.append("very quiet recording")
    elif a["lufs"] < -35:
        q -= 0.12
    if a["silence_ratio"] > 0.6:
        q -= (a["silence_ratio"] - 0.6) * 0.8
        notes.append("mostly silence")
    if a["dc"] > 0.05:
        q -= 0.1
        notes.append("DC offset")
    if a["sr"] < 22050:
        q -= 0.1
        notes.append("low sample rate")
    if a["duration"] < 0.05:
        q -= 0.5
        notes.append("extremely short")
    return max(q, 0.0), notes


def fit_score(a: dict, req: Request):
    """Kind-specific suitability. Returns (score|None, reasons, warnings)."""
    d, kind = a["duration"], req.kind
    reasons, warns = [], []
    if kind == "sfx":
        s_dur = 1.0 if d <= 3 else (1 - (d - 3) / 7 * 0.6 if d <= 10 else max(0.1, 0.4 - (d - 10) / 40))
        s_lead = 1.0 if a["lead_silence"] <= 0.05 else max(0.3, 1 - (a["lead_silence"] - 0.05) * 1.5)
        s = 0.6 * s_dur + 0.4 * s_lead
        if a["lead_silence"] <= 0.03:
            reasons.append("tight start (no dead air)")
        elif a["lead_silence"] > 0.25:
            warns.append(f"{a['lead_silence']:.2f}s of silence before it starts")
        if d > 10:
            warns.append(f"long for a sound effect ({d:.0f}s)")
    elif kind in ("music", "ambience"):
        lo = 20 if kind == "music" else 15
        s_dur = 1.0 if d >= lo else max(0.2, d / lo)
        lp = a.get("loop")
        if req.loop or kind == "ambience":
            if lp is None:
                s = 0.5 * s_dur
            else:
                s = 0.35 * s_dur + 0.65 * lp
                if lp >= 0.8:
                    reasons.append("loops cleanly")
                elif lp < 0.5 and req.loop:
                    warns.append("loop seam likely audible")
            if a["trail_silence"] > 2 and (req.loop or kind == "ambience"):
                s *= 0.8
                warns.append(f"{a['trail_silence']:.1f}s of silence at the end (bad for looping)")
        else:
            s = s_dur
        if kind == "ambience":
            s *= 0.7 + 0.3 * (1 - min(max((a["crest_db"] - 6) / 14, 0), 1))
    else:
        return None, reasons, warns
    if req.min_seconds is not None and d < req.min_seconds:
        s *= 0.5
    if req.max_seconds is not None and d > req.max_seconds:
        s *= 0.5
    return s, reasons, warns


def _sim(x: Scored, y: Scored) -> float:
    if x.emb is not None and y.emb is not None:
        s = max(cos(x.emb, y.emb), 0.0)
    else:
        fx = np.array([x.feats[k] for k in ("brightness", "bass", "loud", "noise", "impact")])
        fy = np.array([y.feats[k] for k in ("brightness", "bass", "loud", "noise", "impact")])
        dd = abs(math.log2(max(x.feats["duration"], 0.05) / max(y.feats["duration"], 0.05))) / 5
        s = 1 - min(float(np.linalg.norm(fx - fy)) / math.sqrt(5) + dd * 0.3, 1)
    if x.cand.author and x.cand.author == y.cand.author:
        s = min(1.0, s + 0.2)
    return s


def select_diverse(scored: list, n: int, lam: float = 0.35) -> list:
    """Best first, then backups that differ from each other; the remainder follow by score."""
    pool = sorted(scored, key=lambda s: -s.score)
    if len(pool) <= 1:
        return pool
    chosen = [pool.pop(0)]
    while pool and len(chosen) < n:
        best = max(pool, key=lambda s: s.score - lam * max(_sim(s, c) for c in chosen))
        pool.remove(best)
        chosen.append(best)
    return chosen + pool


def rank(prepared: list, req: Request, text_emb, profile) -> list:
    """Score every prepared candidate and return them best-first (diverse top-N)."""
    kws = keywords(req.query_text())
    sims = [cos(text_emb, p.emb) for p in prepared if text_emb is not None and p.emb is not None]
    mu = float(np.mean(sims)) if sims else 0.0
    sd = float(np.std(sims)) + 1e-6 if sims else 1.0

    out = []
    for p in prepared:
        a, c = p.a, p.cand
        lex, hits = lexical(c, kws)
        prior = c.source_rank if c.source_rank is not None else None
        lex_part = 0.75 * lex + 0.25 * prior if prior is not None else lex
        clap_sim = None
        if text_emb is not None and p.emb is not None:
            clap_sim = cos(text_emb, p.emb)
            z = (clap_sim - mu) / sd if len(sims) >= 3 else 0.0
            clip_part = 0.5 * _sig((clap_sim - 0.25) / 0.08) + 0.5 * _sig(z * 1.5)
            match = 0.7 * clip_part + 0.3 * lex_part
        else:
            match = lex_part
        style = closeness(p.feats, req.targets) if req.targets else None
        qual, qnotes = quality_score(a)
        fit, fit_reasons, fit_warns = fit_score(a, req)
        taste = profile.score(p.feats, p.emb, req.kind) if profile and profile.active else None

        n_rated = len(profile.ratings) if profile else 0
        weights = {"match": 0.40, "style": 0.15, "quality": 0.20, "fit": 0.15,
                   "taste": 0.10 + 0.15 * min(n_rated / 30, 1.0)}
        vals = {"match": match, "style": style, "quality": qual, "fit": fit, "taste": taste}
        used = {k: w for k, w in weights.items() if vals[k] is not None}
        total = sum(used.values())
        score = sum(vals[k] * w for k, w in used.items()) / total
        if a["clip_ratio"] > 0.05:
            score *= 0.6

        reasons = []
        if hits:
            reasons.append("matches " + ", ".join(f"'{h}'" for h in hits[:3]) + " in its tags")
        if clap_sim is not None and clap_sim >= 0.3:
            reasons.append(f"sounds like the description (CLAP {clap_sim:.2f})")
        if style is not None and style >= 0.8:
            reasons.append("tone fits (" + ", ".join(k for k in req.targets if k != "duration") + ")"
                           if any(k != "duration" for k in req.targets) else "length fits")
        reasons += fit_reasons
        if taste is not None and taste >= 0.65 and p.cand.id:
            reasons.append("close to sounds you've liked")
        warnings = list(qnotes) + fit_warns
        if match < 0.15 and kws:
            warnings.append("weak match for your description")
        if c.commercial_ok is False:
            warnings.append(f"licence {c.license}: not for commercial use")
        elif c.commercial_ok is None and c.source != "local":
            warnings.append("licence unclear")
        if c.license == "CC-BY":
            warnings.append("CC-BY: credit the author")
        if not reasons:
            reasons.append("closest available match")
        out.append(Scored(c, a, p.feats, p.key, float(score),
                          {k: (None if v is None else round(float(v), 3)) for k, v in vals.items()},
                          reasons[:4], warnings, p.emb))
    return select_diverse(out, req.count)
