"""Project configuration. Lives in <project>/.soundpick/config.json."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

STATE_DIRNAME = ".soundpick"


def home_dir() -> Path:
    """Personal (cross-project) state, e.g. your taste profile."""
    return Path(os.environ.get("SOUNDPICK_HOME", Path.home() / ".soundpick"))


@dataclass
class Config:
    folders: list = field(default_factory=list)      # your own sound folders
    freesound_key: str | None = None                 # https://freesound.org/apiv2/apply
    commercial_ok: bool = True                       # exclude NonCommercial licences (Steam etc.)
    embedder: str = "auto"                           # auto | clap | none
    assets_dir: str = "assets/audio"                 # where chosen sounds are copied
    normalize: bool = True                           # loudness-match exported sounds
    max_analyze: int = 150                           # new local files analysed per search
    freesound_fetch: int = 12                        # Freesound previews downloaded per search
    root: str = "."

    # ---- paths -------------------------------------------------------
    @property
    def root_path(self) -> Path:
        return Path(self.root).resolve()

    @property
    def state_dir(self) -> Path:
        d = self.root_path / STATE_DIRNAME
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def cache_dir(self) -> Path:
        d = self.state_dir / "cache"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def sessions_dir(self) -> Path:
        d = self.state_dir / "sessions"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def assets_path(self) -> Path:
        p = Path(self.assets_dir)
        return p if p.is_absolute() else self.root_path / p

    @property
    def manifest_path(self) -> Path:
        return self.assets_path / "soundpick.json"

    @property
    def profile_path(self) -> Path:
        h = home_dir()
        h.mkdir(parents=True, exist_ok=True)
        return h / "profile.json"

    # ---- load / save -------------------------------------------------
    def save(self) -> None:
        data = asdict(self)
        data.pop("root", None)
        key = data.pop("freesound_key", None)
        if key:
            data["freesound_key"] = key
        (self.state_dir / "config.json").write_text(json.dumps(data, indent=2))

    @classmethod
    def load(cls, start: str | Path | None = None) -> "Config":
        start = Path(start or os.getcwd()).resolve()
        root = start
        for p in [start, *start.parents]:
            if (p / STATE_DIRNAME / "config.json").exists():
                root = p
                break
        cfg = cls(root=str(root))
        f = root / STATE_DIRNAME / "config.json"
        if f.exists():
            data = json.loads(f.read_text())
            for k, v in data.items():
                if hasattr(cfg, k) and k != "root":
                    setattr(cfg, k, v)
        if os.environ.get("SOUNDPICK_EMBEDDER"):
            cfg.embedder = os.environ["SOUNDPICK_EMBEDDER"]
        env_key = os.environ.get("FREESOUND_API_KEY")
        if env_key:
            cfg.freesound_key = env_key
        cfg.folders = [str(Path(p).expanduser()) for p in cfg.folders]
        return cfg
