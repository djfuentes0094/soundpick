# soundpick

Describe a sound and soundpick gives you the **best pick plus 3 backups**, each with a short
reason it was chosen. It works for sound effects, ambience and music. If you don't like the
pick, press "Not this one" or tweak it ("darker", "shorter"). Chosen sounds go straight into your
project, and their backups are kept so you can swap them in later with one click.

It also works as an **MCP server**, so Claude (or another AI) building your game can call it
for real ranked sounds instead of guessing file names.

## Install

```bash
pip install -e .              # core: works right away using tags + acoustic analysis
pip install -e ".[clap]"      # recommended: CLAP model, matches what audio *sounds like* (~600 MB first download)
pip install -e ".[mcp]"       # to use it from Claude / other AI tools
```
For mp3/m4a decoding on older systems, have `ffmpeg` installed.

## 60-second start

```bash
cd my-game
soundpick init --folder ~/Sounds --freesound-key YOUR_KEY   # either one is enough
soundpick ui                                                # opens the web page
```
You can get a free Freesound key at https://freesound.org/apiv2/apply. Add `.soundpick/` to `.gitignore`.

In the web page:
- **Find a sound**: type a description, then play the pick. Use **Use this**, **Not this one →**,
  or a tweak chip. Backups sit underneath with their own play and "Use instead" buttons.
- **In my game**: every sound you've placed, with its backups, and one-click swap.

## Run it in the cloud (no computer needed)

**GitHub Codespaces (full version, CLAP included):**
1. On the repo page, tap **Code → Codespaces → Create codespace on main**. The first setup takes about 5 minutes.
2. In its terminal:
   ```bash
   export FREESOUND_API_KEY=your_key
   soundpick init --folder demo_sounds
   soundpick doctor          # should say "CLAP (audio<->text)" and "key set"
   soundpick ui --no-browser
   ```
3. Open the **Ports** tab and tap the globe icon next to 8765. The picker opens in your browser. That link is private to your GitHub login.

**Render (always-on picker page):**
1. In Render, go to **New → Blueprint** and pick this repo. It reads `render.yaml`.
2. When asked, enter your `FREESOUND_API_KEY` and a `SOUNDPICK_PASSWORD`.
3. Open the URL Render gives you and log in with any username and that password.

Hosted mode searches Freesound, and **Download** gives you the loudness-matched file. The free plan
sleeps when idle, so the first search after a break is slow. It also doesn't keep files between
restarts, and it runs without CLAP. For CLAP, switch to a plan with 2 GB+ memory and change
`SOUNDPICK_EMBEDDER` to `auto` and the build command to `pip install torch --index-url https://download.pytorch.org/whl/cpu && pip install ".[clap]"`.

**From your phone on home Wi-Fi:** `SOUNDPICK_PASSWORD=pick soundpick ui --host 0.0.0.0`
prints a link to open on your phone.

## Command line

| Command | What it does |
|---|---|
| `soundpick find "heavy wooden door creak"` | ranked pick + backups |
| `soundpick play [N]` | listen to the pick (or backup N) |
| `soundpick next` | not this one: show the next option |
| `soundpick refine "darker, less bass"` | re-rank the same candidates |
| `soundpick use door_creak` | export the pick to `assets/audio/sfx/door_creak.wav` |
| `soundpick add "tense ambient loop" --name corridor` | find + use in one go |
| `soundpick swap door_creak` | switch to the next stored backup (same file name) |
| `soundpick list` | everything placed in this project |
| `soundpick style --like "dark, gritty" --avoid "bright, twinkly"` | standing taste |
| `soundpick index` | analyse your whole library once (faster searches after) |
| `soundpick doctor` | show what's active (CLAP, Freesound, folders) |

`--kind sfx|music|ambience` is detected from your words if you leave it out. `--loop` asks for clean loops (ambience loops by default).

## Use it from Claude (MCP)

```bash
claude mcp add soundpick -- soundpick mcp        # Claude Code, run inside your project
```
For Claude Desktop, add `{"command": "soundpick", "args": ["mcp"], "cwd": "/path/to/project"}`
under `mcpServers`.

Tools: `find_sound`, `use_sound`, `next_option`, `refine_sound`, `swap_sound`, `list_sounds`, `set_style`.
The server tells the AI to never invent audio file names and to reference the path
`use_sound` returns. After the AI builds something, open `soundpick ui` → **In my game** to hear
every sound it picked and swap any you don't like.

## How it picks

1. **Gather**: your folders (folder and file names act as tags) + Freesound search.
   NonCommercial licences are excluded by default, which keeps you safe for Steam.
2. **Analyse** each file once (cached): loudness, clipping, silence, brightness, bass, noisiness,
   transient punch, and loop seam quality.
3. **Score**:
   - match to your words (CLAP audio↔text similarity if installed, plus tags)
   - tone targets ("dark", "punchy", "gritty" become acoustic targets)
   - technical quality
   - fit for the kind (tight start for SFX, clean loops for ambience)
   - your taste
4. **Diverse top 4**: the backups are chosen to differ from the pick and each other.
5. **Learns**: "Use" counts as a like. "Not this one" and swapping away count as soft dislikes.

When you use a sound, it's exported into `assets/audio/<kind>/<name>.<wav|ogg>`. Processing:
- SFX are trimmed and peak-matched (-3 dBFS).
- Music is set to -16 LUFS and ambience to -24 LUFS, so everything sits together.

`soundpick.json` records each sound's source, licence and backups. `ATTRIBUTION.md` lists
Freesound credits.

## Limits (honest version)

- Without CLAP, matching relies on names and tags, so a well-named library matters. With CLAP it
  matches on the actual sound.
- Freesound results use HQ preview mp3s. For final shipping quality, download the original from
  the sound's page.
- It ranks well; it doesn't replace your ears for timing and game feel. That's what the backups
  and swap are for.

## Roadmap

- AI-generated candidates (e.g. ElevenLabs sound effects, Stable Audio) added to the same ranking.
- Optional audio-LLM tie-breaker (Gemini) for the top 5.
- Engine helpers (Godot/Unity/web loader that reads `soundpick.json`).
