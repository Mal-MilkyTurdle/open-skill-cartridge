"""Host runtime adapters for Open Skill Cartridge (OpenAI-compatible & read-only MCP)."""
from .openai_compat import PreparedContext, Runtime, format_cards_block, inject_cards_into_messages

__all__ = [
    "PreparedContext",
    "Runtime",
    "format_cards_block",
    "inject_cards_into_messages",
]
