"""Turn descriptive words ("dark", "punchy", "shorter") into acoustic targets."""
from __future__ import annotations

import math
import re

STOP = set("a an the of for to in on and or with at by from is it this that some very "
           "sound sounds sfx music track loop looping effect".split())

# word -> {dimension: target 0..1}.  Dimensions: brightness, bass, loud, noise, impact
ABS = {
    # tone colour
    "dark": {"brightness": 0.15}, "ominous": {"brightness": 0.2}, "sinister": {"brightness": 0.2},
    "muffled": {"brightness": 0.1}, "dull": {"brightness": 0.15}, "warm": {"brightness": 0.35},
    "deep": {"brightness": 0.2, "bass": 0.6}, "gloomy": {"brightness": 0.2}, "menacing": {"brightness": 0.2},
    "bright": {"brightness": 0.85}, "shiny": {"brightness": 0.85}, "twinkly": {"brightness": 0.9},
    "sparkly": {"brightness": 0.9}, "sparkle": {"brightness": 0.9}, "airy": {"brightness": 0.8},
    "shrill": {"brightness": 0.95}, "tinny": {"brightness": 0.9}, "crisp": {"brightness": 0.75},
    "metallic": {"brightness": 0.8}, "glassy": {"brightness": 0.85}, "cheerful": {"brightness": 0.75},
    # low end
    "bassy": {"bass": 0.7}, "boomy": {"bass": 0.7}, "rumble": {"bass": 0.7}, "rumbling": {"bass": 0.7},
    "sub": {"bass": 0.8}, "thump": {"bass": 0.6, "impact": 0.7}, "thin": {"bass": 0.03},
    # level / energy
    "soft": {"loud": 0.3, "impact": 0.15}, "quiet": {"loud": 0.25}, "subtle": {"loud": 0.3, "impact": 0.15},
    "gentle": {"loud": 0.3, "impact": 0.15}, "calm": {"loud": 0.3, "impact": 0.1},
    "loud": {"loud": 0.85}, "powerful": {"loud": 0.8, "impact": 0.8}, "intense": {"loud": 0.8},
    # transients
    "explosion": {"impact": 0.9, "noise": 0.6}, "explosive": {"impact": 0.9}, "punchy": {"impact": 0.85},
    "slam": {"impact": 0.9}, "crash": {"impact": 0.9, "noise": 0.6}, "hit": {"impact": 0.8},
    "gunshot": {"impact": 0.95, "noise": 0.6}, "impact": {"impact": 0.85}, "snappy": {"impact": 0.8},
    "sustained": {"impact": 0.1}, "drone": {"impact": 0.05, "noise": 0.2},
    # texture
    "harsh": {"noise": 0.75}, "gritty": {"noise": 0.7}, "distorted": {"noise": 0.75},
    "noisy": {"noise": 0.8}, "rough": {"noise": 0.65}, "static": {"noise": 0.8}, "hiss": {"noise": 0.85},
    "smooth": {"noise": 0.1}, "clean": {"noise": 0.1}, "pure": {"noise": 0.05}, "tonal": {"noise": 0.1},
}
# duration words -> seconds by kind
DUR = {
    "short": {"sfx": 0.6, "music": 30, "ambience": 20}, "brief": {"sfx": 0.4, "music": 20, "ambience": 15},
    "quick": {"sfx": 0.4, "music": 20, "ambience": 15}, "long": {"sfx": 4, "music": 120, "ambience": 90},
}
# phrases -> (dimension, delta) or ("duration", multiplier); applied relative to the current pick
REL = [
    ("less bass", ("bass", -0.25)), ("more bass", ("bass", 0.25)), ("less bright", ("brightness", -0.3)),
    ("darker", ("brightness", -0.3)), ("brighter", ("brightness", 0.3)), ("quieter", ("loud", -0.25)),
    ("softer", ("impact", -0.3)), ("louder", ("loud", 0.25)), ("punchier", ("impact", 0.3)),
    ("harsher", ("noise", 0.25)), ("grittier", ("noise", 0.25)), ("smoother", ("noise", -0.25)),
    ("cleaner", ("noise", -0.25)), ("shorter", ("duration", 0.5)), ("longer", ("duration", 2.0)),
]
DIMS = ("brightness", "bass", "loud", "noise", "impact")


def tokens(text: str):
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def keywords(text: str):
    return list(dict.fromkeys(stem(w) for w in tokens(text) if w not in STOP and len(w) > 1))


def parse_absolute(text: str, kind: str = "sfx") -> dict:
    """Targets implied by descriptive words. Phrases like 'less bass' are skipped here."""
    low = (text or "").lower()
    for phrase, _ in REL:
        low = low.replace(phrase, " ")
    out: dict = {}
    for w in tokens(low):
        if w in ABS:
            out.update(ABS[w])
        if w in DUR:
            out["duration"] = DUR[w].get(kind, DUR[w]["sfx"])
    return out


def parse_relative(text: str):
    low = (text or "").lower()
    return [(dim, val) for phrase, (dim, val) in REL if phrase in low]


def apply_refinement(targets: dict, text: str, ref_feats: dict, kind: str = "sfx") -> dict:
    """New targets after 'darker', 'shorter', 'less bass' etc., relative to the current pick."""
    out = dict(targets)
    out.update(parse_absolute(text, kind))
    for dim, val in parse_relative(text):
        if dim == "duration":
            base = out.get("duration") or ref_feats.get("duration") or 1.0
            out["duration"] = max(0.05, base * val)
        else:
            base = ref_feats.get(dim, 0.5)
            out[dim] = min(max(base + val, 0.0), 1.0)
    return out


def closeness(feats: dict, targets: dict):
    """0..1 average closeness of features to targets, or None when no targets."""
    vals = []
    for dim, t in targets.items():
        if dim == "duration":
            d = max(feats.get("duration", 0.0), 0.01)
            vals.append(1 - min(abs(math.log2(d / max(t, 0.01))) / 3.0, 1.0))
        elif dim in feats:
            f = feats[dim]
            # high targets mean "at least this much", low ones "at most"
            if (t >= 0.6 and f >= t) or (t <= 0.25 and f <= t):
                vals.append(1.0)
            else:
                vals.append(1 - min(abs(f - t) / 0.5, 1.0))
    return sum(vals) / len(vals) if vals else None


def infer_kind(text: str) -> str:
    w = set(tokens(text))
    if w & {"ambient", "ambience", "atmosphere", "atmospheric", "drone", "roomtone", "soundscape"}:
        return "ambience"
    if w & {"music", "song", "theme", "bgm", "melody", "score", "soundtrack", "beat", "instrumental"}:
        return "music"
    return "sfx"
