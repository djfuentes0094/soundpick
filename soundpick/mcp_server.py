"""MCP server so Claude (or any MCP-capable AI) can pick sounds while building your project.

Register it once:   claude mcp add soundpick -- soundpick mcp
"""
from __future__ import annotations

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from .config import Config
from .engine import SoundPick

INSTRUCTIONS = """\
Use these tools whenever a game, app or track needs a sound effect, ambience or music.
Never invent audio file names or guess a sound: call find_sound, then use_sound.
Workflow: find_sound(description) returns a best pick plus backups, each with reasons and
warnings. If the pick looks right, call use_sound(session, name). It copies a loudness-matched
file into the project's assets and records the backups in soundpick.json, so the person can
swap later with one click (`soundpick ui`, tab 'In my game') or you can call swap_sound.
If the person dislikes the pick, call next_option or refine_sound; do not start over.
Reference the file path that use_sound returns in code. You cannot hear audio yourself: be
honest that the pick is the best-ranked guess and tell the person they can audition it.
"""


def build(engine: SoundPick | None = None):
    eng = engine or SoundPick(Config.load())
    mcp = _Server("soundpick", instructions=INSTRUCTIONS)

    @mcp.tool()
    def find_sound(description: str, kind: str = "auto", loop: bool | None = None,
                   max_seconds: float | None = None, min_seconds: float | None = None) -> dict:
        """Find the best sound for a scene. kind: auto | sfx | music | ambience.
        Returns a session id, the best pick, and ranked backups with reasons/warnings."""
        return eng.find(description, kind, loop, min_seconds, max_seconds).view()

    @mcp.tool()
    def next_option(session: str) -> dict:
        """The person rejected the current pick: move to the next backup (also teaches their taste)."""
        return eng.next_option(session)

    @mcp.tool()
    def refine_sound(session: str, adjustment: str) -> dict:
        """Re-rank the same candidates with a tweak: 'darker', 'less bass', 'shorter', 'punchier'..."""
        return eng.refine(session, adjustment)

    @mcp.tool()
    def use_sound(session: str, name: str, choice: int = 0, format: str | None = None) -> dict:
        """Export the pick (choice 0) or a backup (1, 2, ...) into the project's assets folder under
        `name`. Returns the file path to reference in code, plus the backups kept for swapping."""
        return eng.accept(session, name, choice, format)

    @mcp.tool()
    def swap_sound(name: str, to: int = 0) -> dict:
        """Replace an already-used sound with one of its stored backups (same file name and path)."""
        return eng.swap(name, to)

    @mcp.tool()
    def list_sounds() -> dict:
        """Every sound soundpick has placed in the project, with its backups."""
        return eng.manifest()

    @mcp.tool()
    def set_style(like: list[str] | None = None, avoid: list[str] | None = None) -> dict:
        """Set the person's standing taste, e.g. like=['dark','gritty'], avoid=['bright','twinkly']."""
        eng.set_style(like, avoid)
        return {"like": eng.profile.like, "avoid": eng.profile.avoid}

    return mcp


def run():
    build().run()
