"""High-level Runtime SDK and OpenAI-compatible adapter (`llama.cpp`, Ollama, Strata, OpenAI).

Zero mandatory dependencies (pure Python stdlib). Every cartridge read re-verifies
canonical SHA-256 digests via `skillpm.manager.session`, keeps `cards/` model-agnostic,
and enforces strict `(base_model_id, base_revision, output_contract)` gating on any
optional reflex entries.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from typing import Any
import urllib.request

from .. import catalog, formats, runtime as core_runtime
from ..manager import session


@dataclass(frozen=True)
class PreparedContext:
    """Verified, request-scoped skill context ready to inject into any LLM prompt."""

    packages: tuple[str, ...]
    cards: tuple[dict[str, Any], ...]
    plans: tuple[dict[str, Any], ...]
    active_reflex: dict[str, Any] | None = None
    system_block: str = ""
    warnings: tuple[str, ...] = field(default_factory=tuple)


def format_cards_block(cards: list[dict[str, Any]] | tuple[dict[str, Any], ...], *, header: str = "Verified Local Skill Reference") -> str:
    """Render verified OSC memory cards into a compact, deterministic system prompt block."""
    if not cards:
        return ""
    sections = [f"## {header}"]
    for card in cards:
        pkg = card.get("_package") or card.get("domain") or "skill"
        title = card.get("title", card.get("id", "card"))
        body = card.get("content", "").strip()
        sections.append(f"### [{pkg}] {title}\n{body}")
    return "\n\n".join(sections)


def inject_cards_into_messages(
    messages: list[dict[str, Any]],
    system_block: str,
) -> list[dict[str, Any]]:
    """Return a copy of OpenAI-format chat messages with verified cards appended to the system role."""
    out = [dict(m) for m in messages]
    if not system_block.strip():
        return out
    if out and out[0].get("role") == "system":
        existing = out[0].get("content")
        if isinstance(existing, str):
            out[0]["content"] = (existing.rstrip() + "\n\n" + system_block).lstrip()
            return out
    return [{"role": "system", "content": system_block}] + out


class Runtime:
    """Read-only runtime facade over an installed `skillpm` store."""

    def __init__(self, home: Path | str | None = None):
        default_home = os.environ.get("SKILL_HOME") or (Path.home() / ".osc-skills")
        self.home = Path(home or default_home).expanduser().absolute()

    @classmethod
    def from_store(cls, home: Path | str | None = None) -> "Runtime":
        return cls(home=home)

    def list_active(self) -> list[dict[str, Any]]:
        with session(self.home) as db:
            return db.listing(cached=False)

    def prepare(
        self,
        *,
        query: str,
        packages: list[str] | None = None,
        model_id: str = "",
        model_revision: str | None = None,
        output_contract: str = "any",
        allow_reflex: bool = False,
        limit_per_package: int = 5,
        include_all_cards: bool = False,
    ) -> PreparedContext:
        """Verify selected active skills, retrieve matching cards, and compute reflex eligibility."""
        all_cards: list[dict[str, Any]] = []
        plans: list[dict[str, Any]] = []
        resolved_pkgs: list[str] = []
        warnings: list[str] = []
        chosen_reflex: dict[str, Any] | None = None

        with session(self.home) as db:
            target_names = list(packages) if packages is not None else [row["id"] for row in db.listing(cached=False)]
            for ref in target_names:
                manifest, obj_dir = db.current(ref)
                pkg_id = catalog.identity(manifest)
                resolved_pkgs.append(pkg_id)

                p = db.plan(
                    pkg_id,
                    model=model_id,
                    revision=model_revision,
                    contract=output_contract,
                    allow_reflex=allow_reflex,
                )
                plans.append(p)
                if p["use_reflex"]:
                    if chosen_reflex is None:
                        chosen_reflex = dict(p["reflex"])
                        chosen_reflex["reflex_path"] = p["reflex_path"]
                        chosen_reflex["package_id"] = pkg_id
                    else:
                        warnings.append(f"Multiple reflexes eligible; keeping {chosen_reflex['package_id']}")

                if include_all_cards or not query.strip():
                    with (obj_dir / formats.CARDS).open("rb") as fh:
                        hits = [catalog.decode(ln) for ln in fh if ln.strip()]
                    if not include_all_cards:
                        hits = hits[:limit_per_package]
                else:
                    hits = db.search(pkg_id, query, limit_per_package)["hits"]
                    if not hits:
                        # Fallback to top cards when lexical query has no exact term overlap
                        with (obj_dir / formats.CARDS).open("rb") as fh:
                            hits = [catalog.decode(ln) for ln in fh if ln.strip()][:limit_per_package]

                for h in hits:
                    item = dict(h)
                    item["_package"] = pkg_id
                    all_cards.append(item)

        block = format_cards_block(all_cards)
        return PreparedContext(
            packages=tuple(resolved_pkgs),
            cards=tuple(all_cards),
            plans=tuple(plans),
            active_reflex=chosen_reflex,
            system_block=block,
            warnings=tuple(warnings),
        )

    def chat_completion(
        self,
        *,
        base_url: str,
        model: str,
        messages: list[dict[str, Any]],
        packages: list[str] | None = None,
        query: str | None = None,
        output_contract: str = "any",
        recipe: str | None = None,
        fallback_bare_on_violation: bool = True,
        limit_per_package: int = 5,
        include_all_cards: bool = False,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        api_key: str | None = None,
        timeout: float = 120.0,
        extra_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Call any OpenAI-compatible `/v1/chat/completions` server with verified OSC cards.

        Implements optional `Cards -> Base` (`Subtract-Before-Add`) fallback when a strict
        `output_contract` (`json_array`, `json_object`, `script_block`, `boxed_math`) fails.
        """
        inferred_query = query
        if inferred_query is None:
            user_texts = [
                m["content"] for m in messages
                if m.get("role") == "user" and isinstance(m.get("content"), str)
            ]
            inferred_query = user_texts[-1] if user_texts else ""

        ctx = self.prepare(
            query=inferred_query,
            packages=packages,
            model_id=model,
            output_contract=output_contract,
            allow_reflex=False,
            limit_per_package=limit_per_package,
            include_all_cards=include_all_cards,
        )

        endpoint = base_url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint = f"{endpoint}/chat/completions"

        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        def _post(msgs: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
            payload: dict[str, Any] = {
                "model": model,
                "messages": msgs,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "stream": False,
            }
            if extra_body:
                payload.update(extra_body)
            req = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            text = raw["choices"][0]["message"].get("content") or ""
            return text, raw

        attempts: list[dict[str, Any]] = []
        with_cards_msgs = inject_cards_into_messages(messages, ctx.system_block)
        text, raw = _post(with_cards_msgs)
        verdict = (
            core_runtime.validate_output(text, output_contract, recipe)
            if output_contract != "any"
            else {"ok": True, "reason": "ok"}
        )
        attempts.append({"mode": "cards_only", **verdict})

        if not verdict["ok"] and fallback_bare_on_violation and ctx.cards:
            text2, raw2 = _post(messages)
            verdict2 = core_runtime.validate_output(text2, output_contract, recipe)
            attempts.append({"mode": "bare_base", **verdict2})
            if verdict2["ok"]:
                text, raw, verdict = text2, raw2, verdict2

        return {
            "ok": verdict["ok"],
            "content": text,
            "verdict": verdict,
            "attempts": attempts,
            "packages": list(ctx.packages),
            "cards_used": [c["id"] for c in ctx.cards],
            "raw": raw,
        }
