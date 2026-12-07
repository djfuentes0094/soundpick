"""Synthetic sound library for tests and demos (no downloads needed)."""
from pathlib import Path
import numpy as np
import soundfile as sf

SR = 44100
rng = np.random.default_rng(7)


def _t(sec):
    return np.arange(int(SR * sec)) / SR


def door_creak(sec=1.6):
    t = _t(sec)
    f = 180 + 120 * np.sin(2 * np.pi * 0.9 * t) + 40 * t
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.4 + rng.normal(0, 0.05, len(t))
    return y * np.hanning(len(t)) ** 0.3


def door_slam(sec=0.9):
    t = _t(sec)
    return (rng.normal(0, 1, len(t)) * np.exp(-t * 9) * 0.8 + np.sin(2 * np.pi * 70 * t) * np.exp(-t * 12) * 0.6)


def explosion(sec=2.5):
    t = _t(sec)
    n = rng.normal(0, 1, len(t))
    return (n * np.exp(-t * 2.5) * 0.7 + np.sin(2 * np.pi * 45 * t) * np.exp(-t * 3) * 0.7)


def bell_bright(sec=1.5):
    t = _t(sec)
    y = sum(np.sin(2 * np.pi * f * t) * a for f, a in [(2400, .5), (3600, .3), (5200, .2)])
    return y * np.exp(-t * 3) * 0.5


def drone_dark(sec=24.0):
    t = _t(sec)
    # whole number of cycles per second -> loops seamlessly
    y = sum(np.sin(2 * np.pi * f * t) * a for f, a in [(55, .5), (82, .3), (110, .2)])
    y += 0.02 * rng.normal(0, 1, len(t))
    return y * 0.5


def pad_bright(sec=24.0):
    t = _t(sec)
    y = sum(np.sin(2 * np.pi * f * t) * a for f, a in [(1760, .4), (2637, .3), (3520, .3)])
    return y * 0.4


def wind_noise(sec=20.0):
    n = rng.normal(0, 1, int(SR * sec))
    k = np.ones(40) / 40
    return np.convolve(n, k, mode="same") * 0.5


def clipped_slam(sec=0.9):
    return np.clip(door_slam(sec) * 8, -1, 1)


def drone_fadeout(sec=24.0):
    y = drone_dark(sec)
    return y * np.linspace(1, 0, len(y)) ** 2


def quiet_noise(sec=1.0):
    return rng.normal(0, 0.0004, int(SR * sec))


def write_library(root: Path):
    root = Path(root)
    files = {
        "sfx/doors/wood_door_creak_01.wav": door_creak(),
        "sfx/doors/heavy_door_slam.wav": door_slam(),
        "sfx/doors/clipped_door_slam.wav": clipped_slam(),
        "sfx/explosions/big_explosion.wav": explosion(),
        "sfx/ui/bright_bell_ding.wav": bell_bright(),
        "sfx/misc/quiet_hiss.wav": quiet_noise(),
        "ambience/dark_drone_loop.wav": drone_dark(),
        "ambience/bright_pad_loop.wav": pad_bright(),
        "ambience/wind_outside.wav": wind_noise(),
        "music/dark_drone_theme_fadeout.wav": drone_fadeout(),
    }
    for rel, y in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        y = np.asarray(y, dtype=np.float32)
        if "clipped" not in rel:
            y = y / max(np.abs(y).max(), 1e-6) * 0.9 if "quiet" not in rel else y
        sf.write(str(p), y, SR, subtype="PCM_16")
    return root


if __name__ == "__main__":
    import sys
    write_library(Path(sys.argv[1] if len(sys.argv) > 1 else "demo_sounds"))
    print("wrote demo library")
