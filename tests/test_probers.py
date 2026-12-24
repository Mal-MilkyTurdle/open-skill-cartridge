"""Tests for active Boolean discovery, quarantine-on-fault, cartridge export, and live Blender probe."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from skillpm import catalog
from skillpm.probers.active_boolean import discover_and_certify, export_certified_rules_to_cartridge
from skillpm.probers.blender_barriers import run_blender_barrier_probe
from skillpm.probers.sensor_discovery import run_blender_sensor_discovery, select_sensor_blindly


def _hidden_moths_oracle(x: int) -> list[bool]:
    """8-bit synthetic mechanical system with a 4-way interaction jam condition."""
    # bits: 0=latch, 1=cord, 2=flywheel, 3=gauze, 4=streamers, 5=fold_wings, 6=lantern, 7=unused
    latch = bool(x & 1)
    cord = bool(x & 2)
    flywheel = bool(x & 4)
    gauze = bool(x & 8)
    streamers = bool(x & 16)
    fold_wings = bool(x & 32)
    jammed = streamers and gauze and flywheel and cord
    airborne = latch and (cord or flywheel) and (not fold_wings) and (not jammed)
    return [airborne]


class ActiveProbersTests(unittest.TestCase):
    def test_active_learner_discovers_four_way_interaction_and_exports_cartridge(self):
        labels = ["latch", "cord", "flywheel", "gauze", "streamers", "fold_wings", "lantern", "spare"]
        cert = discover_and_certify(
            operation="launch_moths",
            input_labels=labels,
            sensor_labels=["moths_airborne"],
            probe_fn=_hidden_moths_oracle,
            budget=96,
            seed=7,
        )
        self.assertTrue(cert["certified"])
        self.assertEqual(cert["errors"], 0)
        self.assertEqual(cert["grid_size"], 256)

        with tempfile.TemporaryDirectory() as td:
            out_zip = Path(td) / "theatre-1.0.0.cartridge.zip"
            exp = export_certified_rules_to_cartridge(
                [cert],
                out_zip,
                publisher="lab",
                name="theatre",
                version="1.0.0",
                sdk_target="Mechanical Theatre 1.0",
                domain="theatre",
            )
            self.assertTrue(exp["ok"])
            self.assertEqual(exp["promoted"], ["launch_moths"])
            with catalog.unpacked(out_zip) as (m, _):
                self.assertEqual(m["spec_version"], "0.2")
                self.assertEqual(m["cards_count"], 1)

    def test_quarantines_faulty_oracle_and_refuses_export(self):
        labels = ["a", "b", "c", "d", "e", "f"]
        calls = {"n": 0}

        def flaky_judge(x: int) -> list[bool]:
            # Introduces a single-state discrepancy during independent verification
            base = bool(x & 1) and not bool(x & 2)
            return [not base] if x == 63 else [base]

        def clean_probe(x: int) -> list[bool]:
            calls["n"] += 1
            return [bool(x & 1) and not bool(x & 2)]

        cert = discover_and_certify(
            operation="flaky_op",
            input_labels=labels,
            sensor_labels=["ok"],
            probe_fn=clean_probe,
            judge_fn=flaky_judge,
            budget=32,
            seed=1,
        )
        self.assertFalse(cert["certified"])
        self.assertEqual(cert["status"], "quarantined")
        self.assertGreaterEqual(cert["errors"], 1)

        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                export_certified_rules_to_cartridge(
                    [cert],
                    Path(td) / "should-fail.cartridge.zip",
                    publisher="lab",
                    name="flaky",
                    version="1.0.0",
                    sdk_target="Flaky 1.0",
                    domain="flaky",
                )

    def test_live_blender_4x_dynamic_barrier_probe_if_installed(self):
        blender_exe = os.environ.get("BLENDER_EXE") or (r"F:\Blender\blender.exe" if Path(r"F:\Blender\blender.exe").is_file() else "")
        if not blender_exe:
            self.skipTest("Local Blender binary not configured")
        with tempfile.TemporaryDirectory() as td:
            out1 = Path(td) / "run1"
            out2 = Path(td) / "run2"
            r1 = run_blender_barrier_probe(blender_exe, out1)
            r2 = run_blender_barrier_probe(blender_exe, out2)
            self.assertTrue(r1["ok"])
            self.assertEqual(r1["validation_matches"], 96)
            self.assertEqual(r1["validation_checks"], 96)
            self.assertIn("seam", r1["discovered_boolean_schema"])
            self.assertIn("sharp", r1["discovered_boolean_schema"])
            self.assertIn("materials", r1["discovered_boolean_schema"])
            # Byte-identical deterministic rebuild!
            self.assertEqual(r1["sha256"], r2["sha256"])
            self.assertEqual(Path(r1["archive"]).read_bytes(), Path(r2["archive"]).read_bytes())
            # Receipt must be LF-only on Windows
            self.assertNotIn(b"\r\n", Path(r1["receipt"]).read_bytes())

    def test_blind_sensor_selection_uses_only_empirical_contrast(self):
        legacy = {"mergeable_off": False, "mergeable_on": False, "blocked_off": True, "blocked_on": True}
        traces = {
            "mergeable_off": {"polygons.opaque_a:any_false": False, "polygons.opaque_b:any_false": False, "edges.opaque_b:any_false": False},
            "mergeable_on":  {"polygons.opaque_a:any_false": False, "polygons.opaque_b:any_false": True,  "edges.opaque_b:any_false": True},
            "blocked_off":   {"polygons.opaque_a:any_false": True,  "polygons.opaque_b:any_false": False, "edges.opaque_b:any_false": False},
            "blocked_on":    {"polygons.opaque_a:any_false": True,  "polygons.opaque_b:any_false": False, "edges.opaque_b:any_false": False},
        }
        sel = select_sensor_blindly(traces, legacy)
        self.assertEqual(sel["selected_key"], "polygons.opaque_b:any_false")
        self.assertTrue(sel["causal_interaction_detected"])

    def test_live_blender_45_autonomous_sensor_discovery_if_installed(self):
        blender_exe = os.environ.get("BLENDER_EXE") or (r"F:\Blender\blender.exe" if Path(r"F:\Blender\blender.exe").is_file() else "")
        if not blender_exe:
            self.skipTest("Local Blender binary not configured")
        with tempfile.TemporaryDirectory() as td:
            res = run_blender_sensor_discovery(blender_exe, Path(td) / "out")
            self.assertTrue(res["ok"])
            s = res["summary"]
            self.assertIn("deselect_joined", s["unknown_flags"])
            self.assertTrue(s["blindness"]["deselect_joined"]["observability_deficit"])
            self.assertEqual(s["sensor_discovery"]["selected_key"], "polygons.select:any_false")
            self.assertTrue(s["sensor_discovery"]["causal_interaction_detected"])
            self.assertEqual(s["grid_size"], 4096)
            self.assertEqual(s["methods"]["active"]["64"]["wrong_vectors"], 0)
            self.assertEqual(s["methods"]["active"]["128"]["wrong_vectors"], 0)
            self.assertNotIn(b"\r\n", Path(res["receipt"]).read_bytes())
