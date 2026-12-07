"""Audio<->text embeddings. CLAP when installed, otherwise a no-op backend.

Without CLAP soundpick still works: it falls back to tag/filename matching plus
acoustic features. CLAP adds real "does this *sound like* the description" matching.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import resample_poly
from math import gcd


def unit(v):
    v = np.asarray(v, dtype=np.float32)
    return v / (np.linalg.norm(v) + 1e-9)


def cos(a, b) -> float:
    return float(np.dot(unit(a), unit(b)))


class Embedder:
    name = "none"
    available = False
    reason = "CLAP not enabled"

    def embed_audio(self, y, sr):
        return None

    def embed_text(self, text):
        return None


class ClapEmbedder(Embedder):
    available = True
    name = "clap-htsat-unfused"
    SR = 48000

    def __init__(self, model_id: str = "laion/clap-htsat-unfused"):
        import torch
        from transformers import ClapModel, ClapProcessor
        self.torch = torch
        self.proc = ClapProcessor.from_pretrained(model_id)
        self.model = ClapModel.from_pretrained(model_id).eval()

    @staticmethod
    def _vec(out):
        if hasattr(out, "pooler_output"):
            out = out.pooler_output
        return out.detach().cpu().numpy()

    def embed_audio(self, y, sr):
        if sr != self.SR:
            g = gcd(int(sr), self.SR)
            y = resample_poly(y, self.SR // g, int(sr) // g).astype(np.float32)
        win = 10 * self.SR  # CLAP listens to ~10 s windows
        if len(y) <= win:
            chunks = [y]
        else:
            starts = np.linspace(0, len(y) - win, 3).astype(int)
            chunks = [y[s:s + win] for s in starts]
        with self.torch.no_grad():
            try:
                inp = self.proc(audio=chunks, sampling_rate=self.SR, return_tensors="pt")
            except TypeError:
                inp = self.proc(audios=chunks, sampling_rate=self.SR, return_tensors="pt")
            vecs = self._vec(self.model.get_audio_features(**inp))
        return unit(vecs.mean(axis=0))

    def embed_text(self, text):
        with self.torch.no_grad():
            inp = self.proc(text=[text], return_tensors="pt", padding=True)
            vec = self._vec(self.model.get_text_features(**inp))
        return unit(vec[0])


def get_embedder(name: str = "auto") -> Embedder:
    if name == "none":
        return Embedder()
    try:
        return ClapEmbedder()
    except Exception as e:  # missing torch/transformers, offline, etc.
        if name == "clap":
            raise
        emb = Embedder()
        emb.reason = f"CLAP unavailable ({type(e).__name__}); using tags + acoustic features"
        return emb
