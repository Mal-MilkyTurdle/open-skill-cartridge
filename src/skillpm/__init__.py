"""Open Skill Cartridge (OSC v0.3) — local package manager, compiler, self-verifying probes, and runtime SDK."""
from __future__ import annotations

__version__ = "0.3.1"

from . import catalog, compiler, formats, manager, reprobe, runtime, signing
from .adapters.openai_compat import PreparedContext, Runtime

__all__ = [
    "__version__",
    "PreparedContext",
    "Runtime",
    "catalog",
    "compiler",
    "formats",
    "manager",
    "reprobe",
    "runtime",
    "signing",
]
