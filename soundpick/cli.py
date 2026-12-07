"""Command line: `soundpick --help`."""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys

from .config import Config


def _engine():
    from .engine import SoundPick
    return SoundPick(Config.load())


def _print_view(v: dict):
    if v.get("session"):
        print(f"\nsession {v['session']}  ({v.get('kind')})  \"{v.get('query')}\"")
    p = v.get("pick")
    if not p:
        print("  no options left.")
    else:
        rows = [("★ PICK", p)] + [(f"  {i + 2}.", b) for i, b in enumerate(v.get("backups", []))]
        for label, it in rows:
            print(f"\n {label:7s}{it['title']}   {it['duration']}s · {it['source']} · "
                  f"{it['license']} · score {it['score']:.2f}")
            for r in it["reasons"]:
                print(f"         + {r}")
            for w in it["warnings"]:
                print(f"         ! {w}")
    for n in v.get("notes", []):
        print(f"\n  note: {n}")
    if p:
        print("\n  next:  soundpick use NAME   |  soundpick play  |  soundpick next  |  "
              "soundpick refine \"darker\"")


def _play(path):
    path = str(path)
    if platform.system() == "Darwin":
        cmd = ["afplay", path]
    elif platform.system() == "Windows":
        os.startfile(path)  # type: ignore[attr-defined]
        return
    elif shutil.which("ffplay"):
        cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", path]
    elif shutil.which("paplay"):
        cmd = ["paplay", path]
    else:
        print(f"open this file to listen: {path}")
        return
    subprocess.run(cmd)


def _sid(eng, given):
    sid = given or eng.latest_session_id()
    if not sid:
        sys.exit("no search yet: run  soundpick find \"...\"")
    return sid


def main(argv=None):
    ap = argparse.ArgumentParser(prog="soundpick",
                                 description="Pick the best sound for a scene, with backups.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("init", help="set up this project")
    a.add_argument("--folder", action="append", default=[], help="your sound library folder (repeatable)")
    a.add_argument("--freesound-key", help="Freesound API key (https://freesound.org/apiv2/apply)")
    a.add_argument("--assets", help="where chosen sounds go (default assets/audio)")
    a.add_argument("--allow-noncommercial", action="store_true")

    for name, hlp in (("find", "search and rank"), ("add", "search and use the best pick in one go")):
        a = sub.add_parser(name, help=hlp)
        a.add_argument("text")
        a.add_argument("--kind", default="auto", choices=["auto", "sfx", "music", "ambience"])
        a.add_argument("--loop", action="store_true", default=None)
        a.add_argument("--min-seconds", type=float)
        a.add_argument("--max-seconds", type=float)
        if name == "add":
            a.add_argument("--name")
            a.add_argument("--format", choices=["wav", "ogg", "flac"])

    a = sub.add_parser("use", help="put the pick (or backup N) into your project")
    a.add_argument("name", nargs="?")
    a.add_argument("--choice", type=int, default=0, help="0 = pick, 1.. = backups")
    a.add_argument("--format", choices=["wav", "ogg", "flac"])
    a.add_argument("--session")

    a = sub.add_parser("play", help="listen to the pick (or backup N)")
    a.add_argument("choice", nargs="?", type=int, default=0)
    a.add_argument("--session")

    a = sub.add_parser("next", help="not this one: show the next option")
    a.add_argument("--session")
    a = sub.add_parser("refine", help="tweak: darker, shorter, less bass, punchier...")
    a.add_argument("text")
    a.add_argument("--session")
    a = sub.add_parser("show", help="show the current search again")
    a.add_argument("--session")

    a = sub.add_parser("swap", help="replace a used sound with one of its backups")
    a.add_argument("name")
    a.add_argument("--to", type=int, default=0)
    sub.add_parser("list", help="sounds placed in this project")

    a = sub.add_parser("style", help="set your standing taste")
    a.add_argument("--like", help='e.g. "dark, gritty"')
    a.add_argument("--avoid", help='e.g. "bright, twinkly"')

    sub.add_parser("index", help="analyse your whole library once (faster searches)")
    sub.add_parser("doctor", help="show what's set up")
    a = sub.add_parser("ui", help="open the web interface")
    a.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8765)))
    a.add_argument("--host", default="127.0.0.1",
                   help="0.0.0.0 to open it from your phone or another device")
    a.add_argument("--no-browser", action="store_true")
    sub.add_parser("mcp", help="run as an MCP server for Claude / AI tools")

    args = ap.parse_args(argv)

    if args.cmd == "init":
        cfg = Config.load()
        if not (cfg.state_dir / "config.json").exists():
            cfg.root = os.getcwd()
        cfg.folders = list(dict.fromkeys(cfg.folders + [os.path.abspath(os.path.expanduser(f))
                                                        for f in args.folder]))
        if args.freesound_key:
            cfg.freesound_key = args.freesound_key
        if args.assets:
            cfg.assets_dir = args.assets
        if args.allow_noncommercial:
            cfg.commercial_ok = False
        cfg.save()
        print(f"saved {cfg.state_dir / 'config.json'}")
        print("tip: add .soundpick/ to .gitignore (it holds caches and your API key)")
        return

    if args.cmd == "mcp":
        from .mcp_server import run
        run()
        return

    eng = _engine()
    progress = (lambda n: print(f"\r  listening… {n} sounds analysed", end="", flush=True)) \
        if sys.stdout.isatty() else None

    if args.cmd in ("find", "add"):
        s = eng.find(args.text, args.kind, args.loop, args.min_seconds, args.max_seconds,
                     progress=progress)
        if progress:
            print()
        _print_view(s.view())
        if args.cmd == "add" and s.view()["pick"]:
            r = eng.accept(s.id, args.name, 0, args.format)
            print(f"\n  saved → {r['file']}  ({len(r['backups'])} backups kept; "
                  f"swap with: soundpick swap {r['name']})")
    elif args.cmd == "use":
        r = eng.accept(_sid(eng, args.session), args.name, args.choice, args.format)
        print(f"saved → {r['file']}\n{len(r['backups'])} backups kept. "
              f"Don't like it later? soundpick swap {r['name']}")
    elif args.cmd == "play":
        v = eng.load(_sid(eng, args.session)).view()
        opts = [v["pick"]] + v["backups"] if v["pick"] else []
        if args.choice >= len(opts):
            sys.exit("no such option")
        print(f"playing: {opts[args.choice]['title']}")
        _play(eng.session_audio_path(v["session"], opts[args.choice]["id"]))
    elif args.cmd == "next":
        _print_view(eng.next_option(_sid(eng, args.session)))
    elif args.cmd == "refine":
        _print_view(eng.refine(_sid(eng, args.session), args.text))
    elif args.cmd == "show":
        _print_view(eng.load(_sid(eng, args.session)).view())
    elif args.cmd == "swap":
        r = eng.swap(args.name, args.to)
        print(f"{r['name']} now uses \"{r['chosen']['title']}\" → {r['file']}")
    elif args.cmd == "list":
        m = eng.manifest()
        if not m:
            print("nothing placed yet")
        for n, e in m.items():
            print(f"{n:24s} {e['file']:32s} \"{e['chosen']['title']}\"  ({len(e['backups'])} backups)")
    elif args.cmd == "style":
        split = lambda s: None if s is None else [w.strip() for w in s.split(",")]
        eng.set_style(split(args.like), split(args.avoid))
        print(f"like: {eng.profile.like}  avoid: {eng.profile.avoid}")
    elif args.cmd == "index":
        n = eng.index_library(lambda i, t: print(f"\r  {i}/{t}", end="", flush=True))
        print(f"\nindexed {n} sounds")
    elif args.cmd == "doctor":
        print(json.dumps(eng.doctor(), indent=2))
    elif args.cmd == "ui":
        from .web import serve
        serve(eng, host=args.host, port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
