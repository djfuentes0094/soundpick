"""Your taste profile: style words plus thumbs up/down on sounds you've heard."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from .embed import cos
from .intent import parse_absolute, closeness

VEC_DIMS = ("brightness", "bass", "loud", "noise", "impact")


def _vec(feats: dict):
    return np.array([feats.get(d, 0.0) for d in VEC_DIMS], dtype=np.float32)


class TasteProfile:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.like: list = []      # style words you want, e.g. ["dark", "gritty"]
        self.avoid: list = []     # style words you don't, e.g. ["bright", "twinkly"]
        self.ratings: list = []   # {id, feats, emb|None, liked, weight}
        if self.path.exists():
            d = json.loads(self.path.read_text())
            self.like, self.avoid = d.get("like", []), d.get("avoid", [])
            self.ratings = d.get("ratings", [])

    def save(self):
        self.path.write_text(json.dumps(
            {"like": self.like, "avoid": self.avoid, "ratings": self.ratings}))

    def set_style(self, like=None, avoid=None):
        if like is not None:
            self.like = [w.strip() for w in like if w.strip()]
        if avoid is not None:
            self.avoid = [w.strip() for w in avoid if w.strip()]
        self.save()

    def rate(self, sound_id, feats, emb, liked: bool, weight: float = 1.0):
        self.ratings = [r for r in self.ratings if r["id"] != sound_id]
        self.ratings.append({
            "id": sound_id, "feats": {k: float(v) for k, v in feats.items()},
            "emb": None if emb is None else [float(x) for x in emb],
            "liked": bool(liked), "weight": float(weight)})
        self.ratings = self.ratings[-500:]
        self.save()

    @property
    def active(self) -> bool:
        return bool(self.like or self.avoid or self.ratings)

    def score(self, feats: dict, emb=None, kind: str = "sfx"):
        """0..1 (0.5 = neutral) or None when the profile has nothing to say."""
        parts = []
        if self.like:
            c = closeness(feats, parse_absolute(" ".join(self.like), kind))
            if c is not None:
                parts.append(c)
        if self.avoid:
            c = closeness(feats, parse_absolute(" ".join(self.avoid), kind))
            if c is not None:
                parts.append(1 - c)
        if self.ratings:
            v = _vec(feats)
            num = den = 0.0
            for r in self.ratings:
                d = float(np.linalg.norm(v - _vec(r["feats"])))
                k = math.exp(-(d ** 2) / (2 * 0.25 ** 2))
                if emb is not None and r.get("emb"):
                    ke = math.exp((cos(emb, r["emb"]) - 1) / 0.15)
                    k = 0.5 * (k + ke)
                k *= r.get("weight", 1.0)
                num += k if r["liked"] else -k
                den += k
            parts.append(0.5 + 0.5 * num / (den + 0.5))
        return sum(parts) / len(parts) if parts else None
