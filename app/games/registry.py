"""Registry of enabled game format plug-ins."""

from __future__ import annotations

from app.games.base import GamePlugin
from app.games.clues import CluesPlugin
from app.games.grouping import GroupingPlugin
from app.games.timeline import TimelinePlugin

_PLUGINS: dict[str, GamePlugin] = {
    "timeline": TimelinePlugin(),
    "grouping": GroupingPlugin(),
    "clues": CluesPlugin(),
}


def list_plugins() -> list[GamePlugin]:
    """Return all registered game plug-ins."""
    return list(_PLUGINS.values())


def list_format_names() -> list[str]:
    """Return names of all registered game formats."""
    return list(_PLUGINS.keys())


def get_plugin(format_name: str) -> GamePlugin:
    """Look up a registered plug-in by format name."""
    plugin = _PLUGINS.get(format_name)
    if plugin is None:
        raise KeyError(f"Unknown game format plug-in: {format_name!r}")
    return plugin
