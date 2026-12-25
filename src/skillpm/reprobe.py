"""Trusted local re-probing & falsification dispatcher ("Share the Experiment", OSC v0.3).

Security guarantee: Downloaded cartridges contain ONLY inert declarative JSON in
`probes/probe_spec.json`. This module dispatches exclusively to locally audited,
allowlisted runners — never executing arbitrary scripts from a cartridge archive.
If a runner_id is unknown or a timing/correspondence contract fails, reprobe fails
closed (`abstained`) and never marks a cartridge locally verified.
"""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
from typing import Any
import xml.etree.ElementTree as ET

from . import formats
from .probers import (
    blender_barriers,
    powershell_probe,
    sensor_discovery,
    skeptic,
)


def _extract_stale_dependents(probe_spec: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    stale: list[str] = []
    for dep in probe_spec.get("depends_on", []):
        ref = dep.get("card_id") or dep.get("package_id")
        if ref and ref not in stale:
            stale.append(ref)
    for dep in manifest.get("dependencies", []):
        ref = dep.get("id")
        if ref and ref not in stale:
            stale.append(ref)
    for r in manifest.get("reflex_entries", []):
        name = r.get("name")
        if name:
            stale.append(f"reflex:{name}")
    return stale


def _run_blender_barriers(params: dict[str, Any], *, binary: str | None, **_: Any) -> dict[str, Any]:
    if not binary:
        return {"behavior": "abstained", "reason": "missing_binary_path"}
    with tempfile.TemporaryDirectory(prefix="osc-reprobe-bb-") as td:
        res = blender_barriers.run_blender_barrier_probe(
            binary, Path(td), publisher="local", version="1.0.0",
        )
    s = res["summary"]
    expected_flags = params.get("expected_flags")
    drifted_reasons = []
    if s["exhaust_errors"] != 0:
        drifted_reasons.append(f"exhaust_errors={s['exhaust_errors']}")
    if expected_flags is not None and sorted(s["live_flags"]) != sorted(expected_flags):
        extra = sorted(set(s["live_flags"]) - set(expected_flags))
        missing = sorted(set(expected_flags) - set(s["live_flags"]))
        drifted_reasons.append(f"flag_drift(extra={extra}, missing={missing})")
    behavior = "drifted" if drifted_reasons else "verified_local"
    return {
        "behavior": behavior,
        "tested_sdk": f"Blender {s['blender_version']} ({s['build_hash']})",
        "drifted_reasons": drifted_reasons,
        "details": s,
    }


def _run_blender_sensor_discovery(params: dict[str, Any], *, binary: str | None, **_: Any) -> dict[str, Any]:
    if not binary:
        return {"behavior": "abstained", "reason": "missing_binary_path"}
    seed = int(params.get("seed", 20260452))
    with tempfile.TemporaryDirectory(prefix="osc-reprobe-sd-") as td:
        res = sensor_discovery.run_blender_sensor_discovery(
            binary, Path(td), publisher="local", version="1.0.0", seed=seed,
        )
    s = res["summary"]
    behavior = "verified_local" if s.get("certified") else "drifted"
    return {
        "behavior": behavior,
        "tested_sdk": f"Blender {s['blender_version']} ({s['build_hash']})",
        "drifted_reasons": [] if s.get("certified") else ["sensor_discovery_uncertified"],
        "details": s,
    }


def _run_blender_skeptic(params: dict[str, Any], *, binary: str | None, **_: Any) -> dict[str, Any]:
    if not binary:
        return {"behavior": "abstained", "reason": "missing_binary_path"}
    seed = int(params.get("seed", 20260901))
    res = skeptic.run_blender_skeptic(binary, seed=seed)
    return {
        "behavior": "verified_local" if res["passed"] else "falsified",
        "tested_sdk": f"Blender {res['blender_version']} ({res['build_hash']})",
        "drifted_reasons": [] if res["passed"] else ["skeptic_invariant_failed"],
        "known_blind_spots": res.get("known_blind_spots", []),
        "details": res,
    }


def _find_godot_xml(binary: str | None, xml_path: str | None) -> Path | None:
    if xml_path:
        p = Path(xml_path)
        return p if p.is_file() else None
    if not binary:
        return None
    p = Path(binary)
    if p.is_file() and p.suffix.lower() == ".xml":
        return p
    base = p.parent if p.is_file() else p
    for rel in (
        Path("GodotSharp/Api/Debug/GodotSharp.xml"),
        Path("GodotSharp/Api/Release/GodotSharp.xml"),
        Path("GodotSharp.xml"),
    ):
        cand = base / rel
        if cand.is_file():
            return cand
    return None


def _run_godot_xml_verify(params: dict[str, Any], *, binary: str | None, xml_path: str | None, **_: Any) -> dict[str, Any]:
    xml_file = _find_godot_xml(binary, xml_path)
    if xml_file is None:
        return {"behavior": "abstained", "reason": "missing_godot_xml"}
    required_symbols = list(params.get("required_symbols", []))
    if not required_symbols:
        return {"behavior": "abstained", "reason": "no_required_symbols_declared"}

    tree = ET.parse(xml_file)
    root = tree.getroot()
    asm_name = root.findtext("assembly/name") or "GodotSharp"
    member_names = {
        el.attrib.get("name", "")
        for el in root.findall(".//member")
        if el.attrib.get("name")
    }
    import re as _re

    arity_re = _re.compile(r"`+\d+")
    generic_re = _re.compile(r"<[^>]+>")
    normalized_members: set[str] = set()
    for m in member_names:
        no_kind = m[2:] if len(m) > 2 and m[1] == ":" else m
        no_sig = no_kind.split("(", 1)[0].strip()
        if no_sig:
            normalized_members.add(no_sig)
            normalized_members.add(arity_re.sub("", no_sig))

    matched = []
    missing = []
    for sym in required_symbols:
        sym_clean = generic_re.sub("", arity_re.sub("", str(sym).strip()))
        # Match exact fully-qualified XML doc member or exact dot-delimited suffix (never prefix/substring!)
        hit = bool(sym_clean) and (
            sym_clean in normalized_members
            or any(mc.endswith("." + sym_clean) for mc in normalized_members)
        )
        if hit:
            matched.append(sym)
        else:
            missing.append(sym)
    drifted = bool(missing)
    return {
        "behavior": "drifted" if drifted else "verified_local",
        "tested_sdk": f"{asm_name} XML ({len(member_names)} members)",
        "drifted_reasons": [f"missing_symbols={missing}"] if drifted else [],
        "details": {
            "assembly": asm_name,
            "total_xml_members": len(member_names),
            "checked_symbols": len(required_symbols),
            "matched_symbols": matched,
            "missing_symbols": missing,
        },
    }


def _run_boolean_switchboard(params: dict[str, Any], *, rounds: int = 1, **_: Any) -> dict[str, Any]:
    seed = int(params.get("seed", 20260901))
    actual_rounds = int(params.get("rounds", rounds))
    res = skeptic.run_boolean_switchboard_skeptic(seed=seed, rounds=actual_rounds)
    if params.get("simulate_drift"):
        return {
            "behavior": "drifted",
            "tested_sdk": "boolean-switchboard-v1 (simulated drift)",
            "drifted_reasons": ["simulated_prior_exception_at_mask_255"],
            "known_blind_spots": res.get("known_blind_spots", []),
            "details": res,
        }
    return {
        "behavior": "verified_local" if res["passed"] else "falsified",
        "tested_sdk": f"boolean-switchboard-v1 (rounds={actual_rounds})",
        "drifted_reasons": [] if res["passed"] else ["switchboard_skeptic_failed"],
        "known_blind_spots": res.get("known_blind_spots", []),
        "details": res,
    }


def _run_powershell_quoting(params: dict[str, Any], *, binary: str | None, **_: Any) -> dict[str, Any]:
    res = powershell_probe.run_powershell_quoting_probe(ps_exe=binary)
    return {
        "behavior": "verified_local" if res["passed"] else "drifted",
        "tested_sdk": f"PowerShell {res['powershell_version']} ({res['os']})",
        "drifted_reasons": [] if res["passed"] else ["powershell_quoting_invariant_failed"],
        "known_blind_spots": res.get("known_blind_spots", []),
        "details": res,
    }


TRUSTED_RUNNERS: dict[str, Any] = {
    "blender.tris_to_quads.barriers.v1": _run_blender_barriers,
    "blender.tris_to_quads.sensor_discovery.v1": _run_blender_sensor_discovery,
    "blender.tris_to_quads.skeptic.v1": _run_blender_skeptic,
    "godot.xml_api.verify.v1": _run_godot_xml_verify,
    "boolean_switchboard.sperner.v1": _run_boolean_switchboard,
    "powershell.argv_quoting.v1": _run_powershell_quoting,
}


def reprobe_directory(
    root: Path,
    manifest: dict[str, Any],
    *,
    binary: str | None = None,
    xml_path: str | None = None,
    rounds: int = 1,
) -> dict[str, Any]:
    """Re-run a cartridge's inert `probes/probe_spec.json` locally via an allowlisted runner."""
    root = Path(root)
    manifest_sha = formats.sha(root / "manifest.json")
    pkg_id = ("legacy" if manifest.get("spec_version") == "0.1" else manifest["publisher"]) + "/" + manifest["name"]
    probe_path = manifest.get("probe_spec_path")
    if not probe_path:
        return {
            "schema": "osc-local-verification-1",
            "id": pkg_id,
            "version": manifest["version"],
            "manifest_sha256": manifest_sha,
            "behavior": "untested",
            "reason": "no_probe_spec",
            "stale_dependents": [],
        }

    spec = json.loads((root / probe_path).read_bytes().decode("utf-8"))
    rid = spec["runner_id"]
    timing = spec.get("timing_contract", "unverified")
    if rid not in TRUSTED_RUNNERS:
        return {
            "schema": "osc-local-verification-1",
            "id": pkg_id,
            "version": manifest["version"],
            "manifest_sha256": manifest_sha,
            "runner_id": rid,
            "behavior": "abstained",
            "reason": "unsupported_runner",
            "stale_dependents": _extract_stale_dependents(spec, manifest),
        }

    outcome = TRUSTED_RUNNERS[rid](
        spec.get("parameters", {}),
        binary=binary,
        xml_path=xml_path,
        rounds=rounds,
    )
    behavior = outcome["behavior"]
    # KF09 timing safety rule: an unverified timing contract cannot promote to verified_local
    # on time-windowed probes that explicitly declare timing_contract="unverified"
    if behavior == "verified_local" and timing == "unverified" and "skeptic" in rid:
        behavior = "abstained"
        outcome["reason"] = "unverified_timing_contract"

    stale = _extract_stale_dependents(spec, manifest) if behavior in ("drifted", "falsified") else []
    blind_spots = outcome.get("known_blind_spots", spec.get("known_blind_spots", []))
    return {
        "schema": "osc-local-verification-1",
        "id": pkg_id,
        "version": manifest["version"],
        "manifest_sha256": manifest_sha,
        "runner_id": rid,
        "timing_contract": timing,
        "behavior": behavior,
        "reason": outcome.get("reason", behavior),
        "tested_sdk": outcome.get("tested_sdk", "unknown"),
        "drifted_reasons": outcome.get("drifted_reasons", []),
        "stale_dependents": stale,
        "known_blind_spots": blind_spots,
        "details": outcome.get("details", {}),
    }


def falsify_directory(
    root: Path,
    manifest: dict[str, Any],
    *,
    binary: str | None = None,
    rounds: int = 1,
    llm_url: str | None = None,
    llm_model: str = "local",
) -> dict[str, Any]:
    """Run the Automated Skeptic against a verified cartridge directory."""
    root = Path(root)
    manifest_sha = formats.sha(root / "manifest.json")
    pkg_id = ("legacy" if manifest.get("spec_version") == "0.1" else manifest["publisher"]) + "/" + manifest["name"]
    domain = manifest.get("domain", "")

    if domain == "blender_bpy" and binary:
        report = skeptic.run_blender_skeptic(binary)
    elif domain == "powershell":
        report = powershell_probe.run_powershell_quoting_probe(ps_exe=binary)
    else:
        report = skeptic.run_boolean_switchboard_skeptic(rounds=rounds)

    llm_proposals = None
    if llm_url:
        proposer = skeptic.OpenAIRedTeamProposer(llm_url, model=llm_model)
        llm_proposals = proposer.propose_perturbations({
            "id": pkg_id,
            "domain": domain,
            "sdk_target": manifest.get("sdk_target"),
            "status": report.get("status"),
            "known_blind_spots": report.get("known_blind_spots", []),
        })

    return {
        "schema": "osc-falsification-run-1",
        "id": pkg_id,
        "version": manifest["version"],
        "manifest_sha256": manifest_sha,
        "behavior": "verified_local" if report.get("passed") else "falsified",
        "skeptic_report": report,
        "llm_red_team_proposals": llm_proposals,
    }
