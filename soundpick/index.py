"""SQLite cache of per-file analysis + embeddings, so each file is analysed once."""
from __future__ import annotations

import json
import sqlite3
import threading

import numpy as np


class Index:
    def __init__(self, path):
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.lock = threading.Lock()
        self.db.execute("""CREATE TABLE IF NOT EXISTS sounds(
            key TEXT PRIMARY KEY, data TEXT NOT NULL, emb BLOB, emb_name TEXT)""")
        self.db.commit()

    def get(self, key: str, emb_name: str):
        """-> (analysis dict, embedding or None) or None if never analysed."""
        with self.lock:
            row = self.db.execute(
                "SELECT data, emb, emb_name FROM sounds WHERE key=?", (key,)).fetchone()
        if not row:
            return None
        data, blob, name = row
        emb = np.frombuffer(blob, dtype=np.float32) if blob and name == emb_name else None
        return json.loads(data), emb

    def put(self, key: str, analysis: dict, emb, emb_name: str):
        blob = None if emb is None else np.asarray(emb, dtype=np.float32).tobytes()
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO sounds(key,data,emb,emb_name) VALUES(?,?,?,?)",
                (key, json.dumps(analysis), blob, emb_name if emb is not None else None))
            self.db.commit()

    def count(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM sounds").fetchone()[0]
