import json
import sys
import threading
import urllib.request
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
from synth import write_library  # noqa: E402

from soundpick.config import Config  # noqa: E402
from soundpick.embed import Embedder  # noqa: E402
from soundpick.engine import SoundPick  # noqa: E402


@pytest.fixture()
def eng(tmp_path, monkeypatch):
    monkeypatch.setenv("SOUNDPICK_HOME", str(tmp_path / "home"))
    lib = write_library(tmp_path / "lib")
    cfg = Config(root=str(tmp_path / "game"), folders=[str(lib)])
    (tmp_path / "game").mkdir()
    return SoundPick(cfg, embedder=Embedder())


def test_finds_obvious_match(eng):
    v = eng.find("heavy wooden door slam").view()
    assert v["kind"] == "sfx"
    assert v["pick"]["title"] == "heavy door slam"
    assert len(v["backups"]) == 3


def test_clipped_file_demoted(eng):
    s = eng.find("door slam")
    titles = [i["view"]["title"] for i in s.items]
    assert titles.index("heavy door slam") < titles.index("clipped door slam")
    clipped = next(i for i in s.items if i["view"]["title"] == "clipped door slam")
    assert any("clipping" in w for w in clipped["view"]["warnings"])


def test_ambience_prefers_clean_loop(eng):
    v = eng.find("dark ambient drone").view()
    assert v["kind"] == "ambience"
    assert v["pick"]["title"] == "dark drone loop"   # beats the fade-out version


def test_style_words_without_tags(eng):
    # no tag says 'menacing' or 'low': acoustic targets must carry it
    v = eng.find("menacing deep ambience").view()
    assert "dark" in v["pick"]["title"]


def test_next_refine_and_exhaustion(eng):
    s = eng.find("door slam")
    first = s.view()["pick"]["id"]
    v = eng.next_option(s.id)
    assert v["pick"]["id"] != first
    v = eng.refine(s.id, "shorter")
    assert v["pick"]["id"] != first          # rejected stays rejected after refine
    for _ in range(20):
        v = eng.next_option(s.id)
    assert v["pick"] is None


def test_accept_swap_manifest(eng):
    s = eng.find("dark ambient drone loop")
    r = eng.accept(s.id, "Corridor Bed")
    assert r["name"] == "corridor_bed"
    f = Path(r["file"])
    assert f.exists()
    y, sr = sf.read(str(f))
    assert np.abs(y).max() < 0.95            # normalised with headroom
    m = json.loads(eng.cfg.manifest_path.read_text())
    e = m["sounds"]["corridor_bed"]
    assert len(e["backups"]) == 3
    before = e["chosen"]["id"]
    out = eng.swap("corridor_bed")
    assert out["chosen"]["id"] != before
    assert before in [b["id"] for b in out["backups"]]   # rotated, not lost
    assert eng.profile.ratings                          # learned from use/swap


def test_sfx_export_trims_and_peaks(eng, tmp_path):
    src = tmp_path / "padded.wav"
    sr = 44100
    y = np.concatenate([np.zeros(sr // 2), np.random.default_rng(0).normal(0, .2, sr // 4)])
    sf.write(str(src), y, sr)
    from soundpick.export import export_audio
    out = export_audio(src, tmp_path / "out", "x", "sfx")
    z, _ = sf.read(str(out))
    assert len(z) < sr * 0.35                 # leading half-second removed
    assert abs(20 * np.log10(np.abs(z).max()) + 3) < 0.3


def test_taste_profile_shifts_ranking(eng):
    base = [i["view"]["title"] for i in eng.find("loop ambience")
            .items]
    eng.set_style(like=["bright", "airy"], avoid=["dark"])
    styled = [i["view"]["title"] for i in eng.find("loop ambience").items]
    assert styled.index("bright pad loop") < base.index("bright pad loop") or styled[0] == "bright pad loop"


def test_freesound_source_with_mock(tmp_path, monkeypatch):
    monkeypatch.setenv("SOUNDPICK_HOME", str(tmp_path / "home"))
    lib = write_library(tmp_path / "lib")
    wav = (lib / "sfx/explosions/big_explosion.wav").read_bytes()

    def http(url):
        if "search/text" in url:
            return json.dumps({"results": [
                {"id": 1, "name": "Grenade blast", "tags": ["explosion", "blast"], "description": "",
                 "license": "http://creativecommons.org/publicdomain/zero/1.0/", "duration": 2.5,
                 "previews": {"preview-hq-mp3": "https://x/1.mp3"}, "username": "a", "url": "u1"},
                {"id": 2, "name": "Explosion NC", "tags": ["explosion"], "description": "",
                 "license": "http://creativecommons.org/licenses/by-nc/3.0/", "duration": 2.5,
                 "previews": {"preview-hq-mp3": "https://x/2.mp3"}, "username": "b", "url": "u2"},
            ]}).encode()
        return wav  # preview bytes (a wav is fine for the decoder)

    cfg = Config(root=str(tmp_path / "game"), freesound_key="k")
    (tmp_path / "game").mkdir()
    e = SoundPick(cfg, embedder=Embedder(), http=http)
    s = e.find("big explosion blast")
    ids = [i["cand"]["id"] for i in s.items]
    assert ids == ["freesound:1"]             # NonCommercial filtered out
    r = e.accept(s.id, "boom")
    assert "Grenade blast" in (cfg.assets_path / "ATTRIBUTION.md").read_text()
    assert Path(r["file"]).exists()


def test_web_ui_endpoints(eng):
    from soundpick.web import make_server
    srv = make_server(eng, port=0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def post(path, body):
        req = urllib.request.Request(base + path, json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())

    assert b"soundpick" in urllib.request.urlopen(base + "/").read()
    v = post("/api/find", {"text": "heavy door slam"})
    sid, pid = v["session"], v["pick"]["id"]
    audio = urllib.request.urlopen(f"{base}/audio/s/{sid}/{urllib.parse.quote(pid)}")
    assert audio.headers["Content-Type"] == "audio/x-wav" or "wav" in audio.headers["Content-Type"]
    req = urllib.request.Request(f"{base}/audio/s/{sid}/{urllib.parse.quote(pid)}",
                                 headers={"Range": "bytes=0-99"})
    r = urllib.request.urlopen(req)
    assert r.status == 206 and len(r.read()) == 100
    v2 = post("/api/next", {"session": sid})
    assert v2["pick"]["id"] != pid
    out = post("/api/accept", {"session": sid, "name": "door", "choice": 0})
    assert out["relative_file"].startswith("sfx/door")
    man = json.loads(urllib.request.urlopen(base + "/api/manifest").read())
    assert "door" in man
    assert urllib.request.urlopen(f"{base}/audio/m/door/-1").status == 200
    post("/api/swap", {"name": "door", "to": 1})
    srv.shutdown()


def test_mcp_server_builds(eng):
    import asyncio
    from soundpick.mcp_server import build
    srv = build(eng)
    tools = asyncio.run(srv.list_tools())
    names = {t.name for t in tools}
    assert {"find_sound", "use_sound", "next_option", "refine_sound", "swap_sound"} <= names


def test_password_and_hosted_download(eng):
    import base64
    import urllib.error
    from soundpick.web import make_server
    srv = make_server(eng, port=0, password="s3cret", hosted=True)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    assert urllib.request.urlopen(base + "/healthz").status == 200   # health check is open
    with pytest.raises(urllib.error.HTTPError) as ei:
        urllib.request.urlopen(base + "/")
    assert ei.value.code == 401
    auth = {"Authorization": "Basic " + base64.b64encode(b"me:s3cret").decode()}

    def call(path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(base + path, data, {**auth, "Content-Type": "application/json"})
        return urllib.request.urlopen(req)

    assert b"const HOSTED=true" in call("/").read()
    v = json.loads(call("/api/find", {"text": "heavy door slam"}).read())
    call("/api/accept", {"session": v["session"], "name": "door"})
    r = call("/download/door")
    assert "attachment" in r.headers["Content-Disposition"] and len(r.read()) > 1000
    srv.shutdown()
