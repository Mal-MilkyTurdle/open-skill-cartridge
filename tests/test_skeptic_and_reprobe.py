"""Tests for Sperner optimal escalation, Automated Skeptic, OSC v0.3 inert probes, and skillpm reprobe/falsify."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from skillpm import cli, formats, manager, reprobe
from skillpm.probers import powershell_probe, skeptic, sperner

ROOT = Path(__file__).resolve().parents[1]


def _make_v03_source(
    dest: Path,
    *,
    runner_id: str = "boolean_switchboard.sperner.v1",
    params: dict | None = None,
    timing_contract: str = "post_focal_verified",
    include_reflex: bool = False,
) -> Path:
    (dest / "cards").mkdir(parents=True)
    (dest / "probes").mkdir(parents=True)
    header = {
        "spec_version": "0.3",
        "publisher": "acme",
        "name": "switchboard-skill",
        "version": "1.0.0",
        "sdk_target": "Switchboard 1.0",
        "domain": "switchboard",
        "license": "Apache-2.0",
    }
    if include_reflex:
        (dest / "reflex").mkdir(parents=True)
        (dest / "reflex" / "demo.bmind").write_bytes(b"BMIND_DUMMY_PAYLOAD_BYTES")
        header["reflex_entries"] = [
            {
                "name": "demo_reflex",
                "base_model_id": "Qwen/Qwen3-4B",
                "base_revision": "rev-1",
                "output_contract": "script_block",
                "format": "bmind_158",
                "path": "reflex/demo.bmind",
                "default_lora_scale": 1.0,
                "rank": 4,
                "gain_mode": "per_channel",
            }
        ]
    (dest / "cartridge.json").write_bytes(json.dumps(header, indent=2).encode("utf-8"))
    card = {
        "id": "sw_rule_1",
        "domain": "switchboard",
        "kind": "api_rule",
        "title": "Switchboard Post-Focal Rule",
        "content": "Always verify post-focal timing before trusting an anonymous window.",
        "symbols": ["calibrate_post_focal_slot"],
        "tags": ["switchboard"],
    }
    (dest / "cards" / "api_cards.jsonl").write_bytes((json.dumps(card) + "\n").encode("utf-8"))
    probe_spec = {
        "schema": "osc-probe-1",
        "runner_id": runner_id,
        "target_binary": "python",
        "tested_sdk_target": "Switchboard 1.0",
        "timing_contract": timing_contract,
        "parameters": params or {"seed": 20260901, "rounds": 1},
        "expected_invariants": [
            {"id": "sperner_148", "rule": "All 148 two-way laws identified within 5 probes."}
        ],
        "depends_on": [
            {"card_id": "sw_rule_1", "invalidation": "invalidate_dependents_on_drift"}
        ],
        "known_blind_spots": [sperner.find_blind_spot(sperner.sperner_two_way_design(), 8, 3)],
    }
    (dest / "probes" / "probe_spec.json").write_bytes(json.dumps(probe_spec, indent=2).encode("utf-8"))
    return dest


class SpernerAndSkepticTests(unittest.TestCase):
    def test_sperner_design_optimality_and_creativity01_disjoint_escalation(self):
        audit = sperner.audit_design()
        self.assertEqual(audit["masks"], [63, 230, 248, 75, 149])
        self.assertEqual(audit["identified"], 148)
        self.assertEqual(audit["unknown"], 0)
        self.assertEqual(audit["probes_sum"], 297)
        self.assertEqual(audit["sperner_width_at_4"], 6)
        self.assertEqual(audit["blind_spot"]["true_witnesses"], 32)
        self.assertNotIn(audit["blind_spot"]["first_working_mask"], audit["masks"])

        esc = sperner.sperner_escalation_pair()
        self.assertTrue(esc["disjoint_masks"])
        self.assertEqual(esc["disjoint_tied_optimal_count"], 68)
        self.assertEqual(esc["primary_cost_on_148"], 297)
        self.assertEqual(esc["secondary_cost_on_148"], 297)
        self.assertTrue(set(esc["primary"]).isdisjoint(esc["secondary"]))
        self.assertGreater(esc["three_way_coverage"]["union"], esc["three_way_coverage"]["primary"] + 75)
        self.assertGreater(esc["four_way_coverage"]["union"], esc["four_way_coverage"]["primary"] + 200)

    def test_boolean_switchboard_skeptic_and_delta_minimization(self):
        r1 = skeptic.run_boolean_switchboard_skeptic(rounds=1)
        self.assertTrue(r1["passed"])
        self.assertEqual(r1["status"], "certified_bounded")
        self.assertTrue(r1["timing_violation_negative_control"]["inversion_confirmed"])
        self.assertTrue(r1["prior_drift_cascade_check"]["downstream_dependents_invalidated"])
        self.assertEqual(r1["counterexample_minimization"]["active_bits"], [2, 5])
        outcomes = {rec["family"]: rec["outcome"] for rec in r1["calibration_records"]}
        self.assertEqual(outcomes["locked"], "abstained_locked")
        self.assertEqual(outcomes["three_bit_blind_spot"], "abstained_known_blind_spot")

    def test_v03_rejects_executable_scripts_inside_probes_dir(self):
        with tempfile.TemporaryDirectory() as td:
            src = _make_v03_source(Path(td) / "src")
            (src / "probes" / "evil.py").write_bytes(b"print('should never run')\n")
            with self.assertRaises(ValueError):
                formats.build(src, Path(td) / "bad.cartridge.zip")

    def test_v03_unknown_runner_abstains_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            src = _make_v03_source(Path(td) / "src", runner_id="untrusted.custom.runner.v9")
            z = Path(td) / "custom.cartridge.zip"
            formats.build(src, z)
            home = Path(td) / "home"
            with manager.session(home) as db:
                db.install(file=z)
                rec = db.reprobe("switchboard-skill")
                self.assertEqual(rec["behavior"], "abstained")
                self.assertEqual(rec["reason"], "unsupported_runner")

    def test_v03_reprobe_verified_and_drift_blocks_reflex_planning(self):
        with tempfile.TemporaryDirectory() as td:
            # 1. Clean verified reprobe
            src_ok = _make_v03_source(Path(td) / "src_ok", include_reflex=True)
            z_ok = Path(td) / "ok.cartridge.zip"
            formats.build(src_ok, z_ok)
            home_ok = Path(td) / "home_ok"
            with manager.session(home_ok) as db:
                db.install(file=z_ok)
                rec = db.reprobe("switchboard-skill")
                self.assertEqual(rec["behavior"], "verified_local")
                self.assertEqual(rec["stale_dependents"], [])
                ver = db.verify("switchboard-skill")
                self.assertEqual(ver["behavior"], "verified_local")
                plan = db.plan(
                    "switchboard-skill",
                    model="Qwen/Qwen3-4B",
                    revision="rev-1",
                    contract="script_block",
                    allow_reflex=True,
                )
                self.assertTrue(plan["use_reflex"])
                self.assertEqual(plan["behavior"], "verified_local")

            # 2. Drifted prior MUST cascade stale_dependents AND disable reflex fail-closed!
            src_drift = _make_v03_source(
                Path(td) / "src_drift",
                params={"seed": 20260901, "rounds": 1, "simulate_drift": True},
                include_reflex=True,
            )
            z_drift = Path(td) / "drift.cartridge.zip"
            formats.build(src_drift, z_drift)
            home_drift = Path(td) / "home_drift"
            with manager.session(home_drift) as db:
                db.install(file=z_drift)
                rec = db.reprobe("switchboard-skill")
                self.assertEqual(rec["behavior"], "drifted")
                self.assertIn("sw_rule_1", rec["stale_dependents"])
                self.assertIn("reflex:demo_reflex", rec["stale_dependents"])
                plan = db.plan(
                    "switchboard-skill",
                    model="Qwen/Qwen3-4B",
                    revision="rev-1",
                    contract="script_block",
                    allow_reflex=True,
                )
                self.assertFalse(plan["use_reflex"])
                self.assertEqual(plan["primary_mode"], "cards_only")
                self.assertEqual(plan["reason"], "prior_drifted_or_falsified")
                self.assertTrue(plan["needs_rebake"])

    def test_first_party_v03_cartridges_build_and_live_reprobe_if_installed(self):
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            b_zip = tdp / "blender-4.5.2.cartridge.zip"
            g_zip = tdp / "godot-4.7.2.cartridge.zip"
            formats.build(ROOT / "cartridges" / "blender" / "4.5.2", b_zip)
            formats.build(ROOT / "cartridges" / "godot" / "4.7.2", g_zip)

            home = tdp / "home"
            with manager.session(home) as db:
                db.install(file=b_zip)
                db.install(file=g_zip)

                # Live Godot 4.7.2 XML reprobe if local GodotSharp.xml is present via env or sibling install
                env_godot_xml = os.environ.get("OSC_GODOT_XML")
                godot_xml = (
                    Path(env_godot_xml)
                    if env_godot_xml
                    else (ROOT.parent / "Godot_v4.7.2-stable_mono_win64" / "GodotSharp" / "Api" / "Debug" / "GodotSharp.xml")
                )
                if godot_xml.is_file():
                    g_rec = db.reprobe("godot", xml_path=str(godot_xml))
                    self.assertEqual(g_rec["behavior"], "verified_local")
                    self.assertEqual(g_rec["details"]["missing_symbols"], [])

                # Live Blender 4.5.2 Skeptic reprobe if installed on PATH or via BLENDER_BIN
                env_blender = os.environ.get("BLENDER_BIN")
                blender = (env_blender if (env_blender and Path(env_blender).is_file()) else None) or shutil.which("blender")
                if blender:
                    b_rec = db.reprobe("blender", binary=blender)
                    self.assertEqual(b_rec["behavior"], "verified_local")
                    b_fal = db.falsify("blender", binary=blender)
                    self.assertEqual(b_fal["behavior"], "verified_local")
                    self.assertGreaterEqual(len(b_fal["skeptic_report"]["minimal_counterexamples_discovered"]), 4)

    def test_powershell_quoting_probe_if_windows(self):
        if os.name != "nt":
            self.skipTest("Windows PowerShell quoting test")
        res = powershell_probe.run_powershell_quoting_probe()
        self.assertTrue(res["passed"])
        self.assertEqual(res["safe_single_quote_passed"], res["cases_total"])
        self.assertGreaterEqual(res["naive_forms_falsified"], 4)

    def test_cli_reprobe_and_sperner_design(self):
        res = cli.run(cli.parser().parse_args(["probe", "sperner-design", "--escalation"]))
        self.assertEqual(res["primary"], [63, 230, 248, 75, 149])
        self.assertTrue(res["disjoint_masks"])

    def test_godot_xml_verify_rejects_prefix_substrings_and_handles_generics(self):
        with tempfile.TemporaryDirectory() as td:
            xml_p = Path(td) / "GodotSharp.xml"
            xml_p.write_text(
                '<?xml version="1.0"?>\n'
                "<doc>\n"
                "  <assembly><name>GodotSharp</name></assembly>\n"
                "  <members>\n"
                '    <member name="T:Godot.AreaLight3DFoo" />\n'
                '    <member name="P:Godot.BaseMaterial3D.StencilModeExtra" />\n'
                '    <member name="M:Godot.CharacterBody3D.MoveAndSlide()" />\n'
                '    <member name="T:Godot.Collections.Dictionary`2" />\n'
                '    <member name="M:Godot.Collections.Dictionary`2.Clear" />\n'
                "  </members>\n"
                "</doc>\n",
                encoding="utf-8",
            )
            # Prefix-only impostors (`AreaLight3DFoo`, `StencilModeExtra`) MUST fail closed as missing/drifted
            drift_res = reprobe._run_godot_xml_verify(
                {
                    "required_symbols": [
                        "Godot.AreaLight3D",
                        "AreaLight3D",
                        "BaseMaterial3D.StencilMode",
                        "CharacterBody3D.MoveAndSlide",
                        "Godot.Collections.Dictionary<TKey, TValue>",
                        "Dictionary.Clear",
                    ]
                },
                binary=None,
                xml_path=str(xml_p),
            )
            self.assertEqual(drift_res["behavior"], "drifted")
            self.assertEqual(
                drift_res["details"]["missing_symbols"],
                ["Godot.AreaLight3D", "AreaLight3D", "BaseMaterial3D.StencilMode"],
            )
            self.assertEqual(
                drift_res["details"]["matched_symbols"],
                [
                    "CharacterBody3D.MoveAndSlide",
                    "Godot.Collections.Dictionary<TKey, TValue>",
                    "Dictionary.Clear",
                ],
            )


if __name__ == "__main__":
    unittest.main()
