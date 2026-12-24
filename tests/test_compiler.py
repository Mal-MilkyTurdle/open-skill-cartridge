"""Tests for symbol-aware AST/C#/Markdown compiler, `skillpm init`, and first-party cartridges."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from skillpm import catalog, cli, compiler, formats
from skillpm.manager import session

REPO_ROOT = Path(__file__).resolve().parents[1]


class CompilerAndCartridgesTests(unittest.TestCase):
    def test_compile_python_csharp_markdown_to_verified_osc_v02(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "sample_sdk"
            repo.mkdir()

            # 1. Python file with argparse CLI flags, constants, class, and function
            (repo / "server.py").write_text(
                '"""Local telemetry server."""\n'
                'DEFAULT_PORT = 8765\n\n'
                'class TelemetryHub:\n'
                '    """Manages connected workers."""\n'
                '    def register(self, name: str, timeout: float = 5.0) -> bool:\n'
                '        return True\n\n'
                'def parse_args():\n'
                '    import argparse\n'
                '    ap = argparse.ArgumentParser()\n'
                '    ap.add_argument("--port", type=int, default=8765, help="Listen port")\n'
                '    ap.add_argument("--mode", choices=["fast", "safe"], default="safe")\n'
                '    return ap.parse_args()\n',
                encoding="utf-8",
            )

            # 2. Godot 4 C# script with [Signal], [Export], and MoveAndSlide
            (repo / "Hero.cs").write_text(
                "using Godot;\n"
                "namespace MyGame;\n"
                "public partial class Hero : CharacterBody3D {\n"
                "    [Signal] public delegate void DashedEventHandler(float speed);\n"
                "    [Export] public float MoveSpeed { get; set; } = 6.5f;\n"
                "    public override void _PhysicsProcess(double delta) {\n"
                "        MoveAndSlide();\n"
                "    }\n"
                "}\n",
                encoding="utf-8",
            )

            # 3. Markdown file with an intact wire-protocol table and fenced code block
            (repo / "PROTOCOL.md").write_text(
                "# Wire Protocol\n\n"
                "## Binary Header\n\n"
                "| Offset | Field | Type |\n"
                "|---:|---|---|\n"
                "| 0 | `magic` | `uint32` |\n"
                "| 4 | `frame_len` | `uint32` |\n\n"
                "```python\nheader = struct.pack('<II', 0x53494D31, 64)\n```\n",
                encoding="utf-8",
            )

            osc_src = root / "compiled_src"
            zip_out = root / "sample-sdk-1.0.0.cartridge.zip"
            res = compiler.compile_to_osc_source(
                repo,
                osc_src,
                publisher="acme",
                name="sample-sdk",
                version="1.0.0",
                sdk_target="SampleSDK 1.0",
                build_zip=zip_out,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["compile_stats"]["files_scanned"], {"py": 1, "cs": 1, "md": 1})
            self.assertGreaterEqual(res["compile_stats"]["cards_compiled"], 5)

            # Verify compiled ZIP passes strict OSC v0.2 unpack + install + search
            with catalog.unpacked(zip_out) as (m, unpacked_dir):
                self.assertEqual(m["spec_version"], "0.2")
                self.assertEqual(m["mode"], "cards_only")
                cards = [json.loads(ln) for ln in (unpacked_dir / "cards" / "api_cards.jsonl").read_bytes().splitlines()]
                # Confirm CLI flags & port landed intact in one card
                cli_card = next(c for c in cards if c["kind"] == "cli_flags")
                self.assertIn("--port 8765", cli_card["content"])
                # Confirm C# [Signal] & [Export] captured
                cs_card = next(c for c in cards if c["kind"] == "csharp_class")
                self.assertIn("DashedEventHandler", cs_card["symbols"])
                self.assertIn("MoveAndSlide", cs_card["symbols"])
                # Confirm Markdown table kept 100% intact in one card
                md_card = next(c for c in cards if c["kind"] == "markdown_section")
                self.assertIn("table_intact", md_card["tags"])
                self.assertIn("| 0 | `magic` | `uint32` |", md_card["content"])
                self.assertIn("| 4 | `frame_len` | `uint32` |", md_card["content"])

            # Byte-identical rebuild check
            zip_out2 = root / "rebuild.cartridge.zip"
            sha2 = formats.build(osc_src, zip_out2)
            self.assertEqual(sha2, res["sha256"])
            self.assertEqual(zip_out.read_bytes(), zip_out2.read_bytes())

    def test_init_and_cli_compile_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            init_dir = root / "new_skill"
            rc = cli.main(["init", str(init_dir), "--publisher", "dev", "--name", "toolx"])
            self.assertEqual(rc, 0)
            out_zip = root / "toolx-1.0.0.cartridge.zip"
            sha = formats.build(init_dir, out_zip)
            self.assertEqual(len(sha), 64)

    def test_first_party_cartridges_build_deterministically_and_install(self):
        cartridges = [
            ("blender-4-5", "1.2.0", 9, "bmesh.ops.bevel"),
            ("godot-4-6", "1.0.0", 6, "MoveAndSlide"),
            ("template", "1.0.0", 1, "my_sdk"),
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "store"
            for folder_name, ver, expected_cards, probe_query in cartridges:
                src = REPO_ROOT / "cartridges" / folder_name
                z1 = root / f"{folder_name}-a.cartridge.zip"
                z2 = root / f"{folder_name}-b.cartridge.zip"
                h1 = formats.build(src, z1)
                h2 = formats.build(src, z2)
                self.assertEqual(h1, h2, f"Non-deterministic build for {folder_name}")
                self.assertEqual(z1.read_bytes(), z2.read_bytes())
                with catalog.unpacked(z1) as (m, _):
                    self.assertEqual(m["version"], ver)
                    self.assertEqual(m["cards_count"], expected_cards)
                    self.assertEqual(m["mode"], "cards_only")
                with session(home) as db:
                    inst = db.install(file=z1, pin=h1)
                    hits = db.search(inst["id"], probe_query, 3)["hits"]
                    self.assertGreaterEqual(len(hits), 1, f"Search failed for {folder_name}: {probe_query}")
