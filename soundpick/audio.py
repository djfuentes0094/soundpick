"""Audio loading and objective analysis (no ML needed)."""
from __future__ import annotations

import math
import shutil
import subprocess

import numpy as np
import soundfile as sf

AUDIO_EXTS = {".wav", ".flac", ".ogg", ".mp3", ".aiff", ".aif", ".m4a", ".opus"}
EPS = 1e-12


def load_audio(path, max_seconds: float = 60.0):
    """Return (mono float32 samples, sample rate, full duration in seconds)."""
    path = str(path)
    try:
        info = sf.info(path)
        sr = info.samplerate
        dur = info.frames / sr if sr else 0.0
        frames = int(min(info.frames, max_seconds * sr))
        y, _ = sf.read(path, frames=frames, dtype="float32", always_2d=True)
        return y.mean(axis=1), sr, dur
    except Exception:
        return _ffmpeg_load(path, max_seconds)


def _ffmpeg_load(path, max_seconds):
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError(f"cannot decode {path} (install ffmpeg for this format)")
    sr = 44100
    p = subprocess.run(
        [exe, "-v", "error", "-i", str(path), "-t", str(max_seconds), "-ac", "1",
         "-ar", str(sr), "-f", "f32le", "-"],
        capture_output=True, check=True)
    y = np.frombuffer(p.stdout, dtype=np.float32).copy()
    return y, sr, len(y) / sr


def _frame_rms_db(y, sr, win=0.02, hop=0.01):
    w = max(int(sr * win), 1)
    h = max(int(sr * hop), 1)
    if len(y) < w:
        y = np.pad(y, (0, w - len(y)))
    n = 1 + (len(y) - w) // h
    idx = np.arange(w)[None, :] + h * np.arange(n)[:, None]
    rms = np.sqrt((y[idx] ** 2).mean(axis=1) + EPS)
    return 20 * np.log10(rms), h / sr


def _spectral(y, sr, n_fft=2048, max_frames=400):
    if len(y) < n_fft:
        y = np.pad(y, (0, n_fft - len(y)))
    hop = n_fft // 2
    n = 1 + (len(y) - n_fft) // hop
    sel = np.linspace(0, n - 1, min(n, max_frames)).astype(int)
    win = np.hanning(n_fft).astype(np.float32)
    idx = sel[:, None] * hop + np.arange(n_fft)[None, :]
    P = np.abs(np.fft.rfft(y[idx] * win, axis=1)) ** 2
    f = np.fft.rfftfreq(n_fft, 1.0 / sr)
    e = P.sum(axis=1)
    if e.max() <= 0:
        return 0.0, 0.0, 0.0
    Pk = P[e > e.max() * 1e-4]
    mean_p = Pk.mean(axis=0)
    tot = mean_p.sum() + EPS
    centroid = float((f * mean_p).sum() / tot)
    bass = float(mean_p[f < 200].sum() / tot)
    flat = float((np.exp(np.log(Pk + EPS).mean(axis=1)) / (Pk.mean(axis=1) + EPS)).mean())
    return centroid, bass, flat


def loop_score(y, sr):
    """0..1: how seamlessly the end flows back into the start. None if too short."""
    if len(y) < sr * 2:
        return None
    seg = int(sr * 0.5)
    a, b = y[:seg], y[-seg:]

    edges = np.geomspace(40, sr / 2, 33)

    def logspec(x):
        P = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
        f = np.fft.rfftfreq(len(x), 1.0 / sr)
        return np.array([np.log10(P[(f >= lo) & (f < hi)].sum() + 1e-9)
                         for lo, hi in zip(edges[:-1], edges[1:])])

    sa, sb = logspec(a), logspec(b)
    sa, sb = sa - sa.mean(), sb - sb.mean()
    cos = float(np.dot(sa, sb) / (np.linalg.norm(sa) * np.linalg.norm(sb) + EPS))
    spec_sim = max(cos, 0.0)
    ra = math.sqrt(float((a ** 2).mean()) + EPS)
    rb = math.sqrt(float((b ** 2).mean()) + EPS)
    rms_sim = 1 - min(abs(20 * math.log10(ra / rb)) / 12.0, 1.0)
    typ = float(np.abs(np.diff(y[:2048])).mean()) + EPS
    jump = abs(float(y[0] - y[-1]))
    jump_score = 1 - min(max(jump / typ - 1, 0) / 6.0, 1.0)
    return float(0.5 * spec_sim + 0.3 * rms_sim + 0.2 * jump_score)


def analyze(y, sr, duration=None) -> dict:
    """Objective descriptors used for filtering and ranking. JSON-safe floats."""
    n = len(y)
    duration = float(duration if duration is not None else n / max(sr, 1))
    if n == 0:
        return {"valid": False, "duration": 0.0, "sr": sr}
    ay = np.abs(y)
    peak = float(ay.max())
    rms = math.sqrt(float((y ** 2).mean()) + EPS)
    rms_db = 20 * math.log10(rms)
    m = ay >= 0.99
    clip_ratio = float((m[:-2] & m[1:-1] & m[2:]).mean()) if n > 3 else 0.0

    lufs = None
    if n / sr >= 0.4 and peak > 1e-5:
        try:
            import pyloudnorm as pyln
            v = pyln.Meter(sr).integrated_loudness(y.astype(np.float64))
            if math.isfinite(v):
                lufs = float(v)
        except Exception:
            lufs = None
    if lufs is None:
        lufs = rms_db

    db, hop_s = _frame_rms_db(y, sr)
    thr = max(-60.0, float(db.max()) - 45.0)
    active = db > thr
    silence_ratio = float(1 - active.mean())
    if active.any():
        first = int(np.argmax(active))
        last = len(active) - 1 - int(np.argmax(active[::-1]))
        lead, trail = first * hop_s, (len(active) - 1 - last) * hop_s
    else:
        lead = trail = duration
    centroid, bass, flat = _spectral(y, sr)
    crest_db = 20 * math.log10((peak + EPS) / rms)
    return {
        "valid": True, "duration": duration, "sr": int(sr), "peak": peak,
        "clip_ratio": clip_ratio, "lufs": lufs, "rms_db": rms_db, "crest_db": crest_db,
        "silence_ratio": silence_ratio, "lead_silence": float(lead), "trail_silence": float(trail),
        "centroid": centroid, "bass": bass, "flat": flat,
        "dc": float(abs(y.mean())), "peak_pos": float(np.argmax(ay) / n),
        "loop": loop_score(y, sr),
    }


def _clip01(x):
    return float(min(max(x, 0.0), 1.0))


def features(a: dict) -> dict:
    """Normalised 0..1 perceptual-ish dimensions (plus raw duration in seconds)."""
    if not a.get("valid"):
        return {"brightness": 0.5, "bass": 0.0, "loud": 0.0, "noise": 0.0, "impact": 0.0,
                "duration": float(a.get("duration", 0.0))}
    lo, hi = math.log(200.0), math.log(6000.0)
    brightness = _clip01((math.log(max(a["centroid"], 1.0)) - lo) / (hi - lo))
    impact = _clip01((a["crest_db"] - 6) / 14.0) * (1 - min(a["peak_pos"] * 4, 1.0))
    return {
        "brightness": brightness,
        "bass": _clip01(a["bass"]),
        "loud": _clip01((a["lufs"] + 40) / 34.0),
        "noise": _clip01(a["flat"] / 0.5),
        "impact": _clip01(impact),
        "duration": float(a["duration"]),
    }
