"""Data adapters. Each one downloads a source into <data_dir>/sources/<name>/ on the user's machine.

Only sources whose terms allow personal, non-commercial use are included.
"""
from __future__ import annotations

from pathlib import Path

SOURCES = ("plonkit", "geometas")


def scrape(name: str, data_dir: Path, images: bool = False, only: list[str] | None = None) -> Path:
    if name == "plonkit":
        from . import plonkit
        return plonkit.scrape(data_dir, images=images, only=only)
    if name == "geometas":
        from . import geometas
        return geometas.scrape(data_dir, images=images)
    raise ValueError(f"unknown source {name!r}; known: {', '.join(SOURCES)}")
