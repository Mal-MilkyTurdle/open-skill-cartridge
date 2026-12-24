"""Optional, stateless host helpers. Pass freshly verified data from one package."""
from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
import json
import math
import re

from .formats import CONTRACTS

_TYPES = {"s": (str,), "i": (int,), "n": (int, float), "b": (bool,), "?": (str, type(None))}
_MAX_TEXT = 1 << 20


def _contract(contract, recipe=None):
    if contract not in CONTRACTS:
        raise ValueError("Unknown output contract")
    if recipe is not None and (
        contract != "json_array" or type(recipe) is not str or any(c not in _TYPES for c in recipe)
    ):
        raise ValueError("A recipe is only valid for json_array and uses s, i, n, b, ?")


def _specific(value):
    return (isinstance(value, str) and value == value.strip() and bool(value)
            and value.lower() not in ("any", "unknown", "?") and "*" not in value)


def plan(manifest: dict, *, model: str, revision: str | None, contract: str,
         allow_reflex: bool = False) -> dict:
    """Choose at most one reflex from an already verified, host-selected cartridge."""
    _contract(contract)
    if type(allow_reflex) is not bool:
        raise ValueError("allow_reflex must be a boolean")
    if not isinstance(model, str) or (revision is not None and not isinstance(revision, str)):
        raise ValueError("Supply a model ID and an optional revision string")
    entries = manifest.get("reflex_entries", [])
    by_model = [r for r in entries if _specific(model) and r.get("base_model_id") == model]
    pinned = [r for r in by_model if _specific(revision) and r.get("base_revision") == revision]
    matched = [r for r in pinned if contract != "any" and r.get("output_contract", "any") == contract]
    chosen = None
    if not entries:
        reason = "no_reflex"
    elif not by_model:
        reason = "model_mismatch"
    elif not pinned:
        reason = "revision_missing_or_mismatch"
    elif not matched:
        reason = "contract_missing_or_mismatch"
    elif len(matched) > 1:
        reason = "ambiguous_reflex"
    elif not allow_reflex:
        reason = "reflex_disabled"
    else:
        reason = "explicit_exact_match"
        chosen = deepcopy(matched[0])
    return {
        "publisher": "legacy" if manifest.get("spec_version") == "0.1" else manifest.get("publisher"),
        "name": manifest["name"], "version": manifest["version"], "domain": manifest["domain"],
        "model": model, "revision": revision, "output_contract": contract,
        "primary_mode": "cards_plus_reflex" if chosen else "cards_only",
        "use_reflex": chosen is not None, "reason": reason, "reflex": chosen,
        "needs_rebake": bool(entries and not pinned),
        "on_contract_violation": "bare_base_once",
    }


def _unique(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Duplicate JSON key")
    return obj


def _finite(s):
    v = float(s)
    if not math.isfinite(v):
        raise ValueError("Non-finite JSON number")
    return v


def _boxed(text):
    # Only require a nonempty, brace-balanced terminal box. Ignore escaped braces.
    pos = text.rfind(r"\boxed{")
    if pos < 0:
        return False
    tail = text[pos + len(r"\boxed{"):]
    level, escaped = 1, False
    for i, c in enumerate(tail):
        if escaped:
            escaped = False
        elif c == "\\":
            escaped = True
        elif c == "{":
            level += 1
        elif c == "}":
            level -= 1
            if level == 0:
                return i == len(tail) - 1 and bool(tail[:i].strip())
    return False


def validate_output(text: str, contract: str, recipe: str | None = None) -> dict:
    """Check response format only. A bad contract or recipe is a caller error."""
    _contract(contract, recipe)
    if type(text) is not str:
        raise TypeError("generate must return a complete string")
    reason = "ok"
    if len(text) > _MAX_TEXT:
        reason = "too_long"
    elif not text.strip():
        reason = "empty"
    elif contract in ("json_array", "json_object"):
        try:
            data = json.loads(text, object_pairs_hook=_unique, parse_constant=_finite, parse_float=_finite)
            # Also reject unpaired Unicode surrogates in string values and object keys.
            json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (ValueError, RecursionError):
            reason = "invalid_json"
        else:
            if contract == "json_object":
                if type(data) is not dict:
                    reason = "expected_object"
            elif type(data) is not list or any(type(x) in (list, dict) for x in data):
                reason = "expected_flat_array"
            elif recipe is not None:
                if len(data) != len(recipe):
                    reason = "wrong_length"
                elif any(type(x) not in _TYPES[t] for x, t in zip(data, recipe)):
                    reason = "wrong_type"
    elif contract == "script_block":
        parts = text.strip().split("```")
        if (len(parts) != 3 or parts[-1] or not parts[1].endswith("\n")
                or not parts[1].partition("\n")[2].strip()):
            reason = "expected_one_terminal_fence"
    elif contract == "boxed_math" and not _boxed(text.strip()):
        reason = "expected_terminal_box"
    return {"ok": reason == "ok", "reason": reason}


def execute(manifest: dict, *, prompt: str, cards: list[dict], generate: Callable[..., str],
            model: str, revision: str | None, contract: str, recipe: str | None = None,
            allow_reflex: bool = False) -> dict:
    """Buffer each candidate in full. The trusted host owns model state and cleanup."""
    _contract(contract, recipe)
    request = plan(manifest, model=model, revision=revision, contract=contract,
                   allow_reflex=allow_reflex)
    if not cards or any(c.get("domain") != manifest["domain"] for c in cards):
        raise ValueError("Select cards from the chosen cartridge domain")
    attempts = []
    for mode, notes, entry in ((request["primary_mode"], cards, request["reflex"]),
                               ("bare_base", [], None)):
        text = generate(prompt=prompt, cards=deepcopy(notes), reflex=deepcopy(entry))
        verdict = validate_output(text, contract, recipe)
        attempts.append({"mode": mode, **verdict})
        if verdict["ok"]:
            return {"ok": True, "text": text, "plan": request, "attempts": attempts}
    return {"ok": False, "text": None, "plan": request, "attempts": attempts}


_TOKEN = re.compile(r"\w+(?:\.\w+)*")
_SPAN = re.compile(r"`([^`\n]*)`")


def search(cards: list[dict], query: str, limit: int = 5) -> list[dict]:
    """Opt-in lexical search. Ties sort by card ID. Never write the input cards."""
    if type(limit) is not int or limit < 1:
        raise ValueError("limit must be a positive integer")
    q = query.strip().casefold()
    terms = set(_TOKEN.findall(q))
    if not terms:
        return []
    ranked = []
    for c in cards:
        title, body = c["title"].casefold(), c["content"].casefold()
        # Pair delimiters before length filtering. Legacy data can miss symbols
        # after one-character literals, e.g. the Godot float suffix followed by Mathf.Clamp.
        spans = (m.group(1).strip() for source in (title, body) for m in _SPAN.finditer(source))
        symbols = {s for s in spans if s and len(s) <= 128}
        symbols.update(v.strip().casefold() for v in c.get("symbols", []) if v.strip())
        hits = sorted(symbols & (terms | {q}))
        score = 100 * int(q in symbols) + 10 * len(hits)
        score += 3 * len(terms.intersection(_TOKEN.findall(title)))
        score += len(terms.intersection(_TOKEN.findall(body)))
        if score:
            ranked.append((score, c, hits))
    ranked.sort(key=lambda r: (-r[0], r[1]["id"]))
    return [dict(deepcopy(c), score=score, matched_symbols=hits)
            for score, c, hits in ranked[:limit]]
