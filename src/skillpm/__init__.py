"""Open Skill Cartridge (OSC v0.2) — local package manager, compiler, and runtime SDK."""
from __future__ import annotations

__version__ = "0.2.1"

from . import catalog, compiler, formats, manager, runtime, signing
from .adapters.openai_compat import PreparedContext, Runtime

__all__ = [
    "__version__",
    "PreparedContext",
    "Runtime",
    "catalog",
    "compiler",
    "formats",
    "manager",
    "runtime",
    "signing",
]
