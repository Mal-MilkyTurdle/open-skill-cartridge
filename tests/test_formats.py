"""Conformance cases for cartridge files. Run from the package root."""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
import zipfile

from skillpm import formats as f

ROOT = Path(__file__).resolve().parents[1]


class Cartridges(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "src"
        (self.src / "cards").mkdir(parents=True)
        self.bundle = self.root / "demo.cartridge.zip"
        self.out = self.root / "out"
        self.m = dict(spec_version="0.2", publisher="demo", name="tool_4", version="2.3.1",
                      domain="test", license="MIT", sdk_target="Tool 4", x_order=7)
        self.card = dict(id="api1", title="  One  ", kind="api_rule", content="Check Δ.\n",
                         source_file=r"lib\api.py", symbols=["  abc  "], x_example=True)
        self.recipe()

    def recipe(self):
        (self.src / "cartridge.json").write_text(json.dumps(self.m), encoding="utf-8")
        (self.src / f.CARDS).write_text(json.dumps(self.card) + "\n", encoding="utf-8")

    def reflex(self, **kwargs):
        entry = dict(name="editor", base_model_id="demo/Model", base_revision="rev-42",
                     output_contract="script_block", format="bmind_158", path="reflex/m.bmind",
                     rank=4, default_lora_scale=1.0, gain_mode="proj1", x_hint="cpu")
        entry.update(kwargs)
        self.m["reflex_entries"] = [entry]
        (self.src / "reflex").mkdir(exist_ok=True)
        (self.src / "reflex/m.bmind").write_bytes(b"opaque test bytes, never load")
        self.recipe()

    def test_vendor_example_test_vectors(self):
        doc = (ROOT / "spec" / "FORMAT.md").read_text(encoding="utf-8")
        examples = doc.split("```json\n")
        for rel, data in zip(("cartridge.json", f.CARDS), examples[1:]):
            (self.src / rel).write_bytes(data.split("```")[0].encode())
        archive_digest = f.build(self.src, self.bundle)
        m = f.unpack(self.bundle, self.out)
        card = json.loads((self.out / f.CARDS).read_bytes())
        for digest in (archive_digest, f.sha(self.out / "manifest.json"),
                       m["cards_sha256"], card["sha256"]):
            self.assertIn(digest, doc)

    def test_reproducible_build_and_observable_hashes(self):
        sha = f.build(self.src, self.bundle)
        m = f.unpack(self.bundle, self.out)
        again = self.root / "again.zip"
        self.assertEqual(sha, f.pack(self.out, again))
        self.assertEqual(again.read_bytes(), self.bundle.read_bytes())
        self.assertEqual(m["mode"], "cards_only")
        self.assertEqual(m["x_order"], 7)
        self.assertEqual(m["cards_sha256"], f.sha(self.out / f.CARDS))
        c = json.loads((self.out / f.CARDS).read_bytes())
        payload = '{"content":"Check Δ.\\n","domain":"test","id":"api1","kind":"api_rule",' \
                  '"source_file":"lib/api.py","symbols":["abc"],"title":"One"}'
        self.assertEqual(c["sha256"], hashlib.sha256(payload.encode()).hexdigest())
        self.assertTrue(c["x_example"])
        self.assertEqual(f.verify(self.out), f.unpack(self.out, self.root / "copy"))
        with self.assertRaises(ValueError):
            f.build(self.src, self.bundle)
        with self.assertRaises(ValueError):
            f.pack(self.out, again)
        with self.assertRaises(ValueError):
            f.unpack(self.bundle, self.out)
        self.assertEqual(f.sha(self.bundle), sha)

    def test_deflated_zip_with_directories_and_safetensors(self):
        self.reflex(format="safetensors", path="reflex/m.safetensors")
        (self.src / "reflex/m.bmind").rename(self.src / "reflex/m.safetensors")
        f.build(self.src, self.bundle)
        archive = self.root / "compressed.zip"
        with zipfile.ZipFile(self.bundle) as src, zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("cards/", b"")
            z.writestr("reflex/", b"")
            for name in src.namelist():
                z.writestr(name, src.read(name))
        m = f.unpack(archive, self.out)
        self.assertEqual(m["reflex_entries"][0]["format"], "safetensors")
        archive.write_bytes(b"unexpected prefix" + archive.read_bytes())
        with self.assertRaises(ValueError):
            f.unpack(archive, self.root / "bad")

    def test_reflex_payload_and_closed_inventory(self):
        self.reflex()
        f.build(self.src, self.bundle)
        self.out.mkdir()
        m = f.unpack(self.bundle, self.out)
        self.assertTrue(m["needs_reflex"])
        r = m["reflex_entries"][0]
        self.assertEqual(r["sha256"], f.sha(self.out / r["path"]))
        (self.out / "gate.py").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "Undeclared"):
            f.verify(self.out)
        (self.out / "gate.py").unlink()
        (self.out / r["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            f.verify(self.out)

    def test_release_domain_requires_exact_match_even_when_projection_trims(self):
        f.build(self.src, self.bundle)
        m = f.unpack(self.bundle, self.out)
        cards = self.out / f.CARDS
        cards.write_bytes(cards.read_bytes().replace(b'"domain":"test"', b'"domain":" test "'))
        m["cards_sha256"] = f.sha(cards)
        (self.out / "manifest.json").write_text(json.dumps(m))
        with self.assertRaisesRegex(ValueError, "mismatched domain"):
            f.verify(self.out)

    def test_double_hash_defends_card_identity(self):
        f.build(self.src, self.bundle)
        m = f.unpack(self.bundle, self.out)
        cards = self.out / f.CARDS
        cards.write_bytes(cards.read_bytes().replace(b"Check", b"CHEAT"))
        m["cards_sha256"] = f.sha(cards)
        (self.out / "manifest.json").write_text(json.dumps(m))
        with self.assertRaisesRegex(ValueError, "Card hash mismatch"):
            f.verify(self.out)

    def test_reject_invalid_source(self):
        for key, value in (("publisher", "legacy"), ("name", "A"), ("name", "con"),
                           ("version", "2.02.1"), ("mode", "cards_only"), ("licence", ""),
                           ("license", ""), ("router_prototypes", [False]),
                           ("spec_version", "0.1"), ("x_bad", float("nan"))):
            old = self.m.copy()
            self.m[key] = value
            self.recipe()
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                f.build(self.src, self.bundle)
            self.m = old
        for key, value in (("output_contract", "xml"), ("base_revision", "*"),
                           ("rank", False), ("rank", 0), ("default_lora_scale", True),
                           ("default_lora_scale", -1.0), ("path", "reflex/m.py"),
                           ("path", "reflex/../m.bmind"), ("format", "pickle"),
                           ("sha256", "f" * 64)):
            self.reflex(**{key: value})
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                f.build(self.src, self.bundle)
        self.assertFalse(self.bundle.exists())

    def test_duplicate_keys_ids_and_unknowns(self):
        p = self.src / f.CARDS
        row = p.read_bytes()
        for data in (row+row, b"\n", row.replace(b"{", b'{"id":"dup",'),
                     row.replace(b"{", b'{"url":"bad",'),
                     row.replace(b"{", b'{"line_start":true,'),
                     row.replace(b"{", b'{"domain":"other",'),
                     row.replace(b"{", b'{"x_max":1e999,'),
                     row.replace(b"{", b'{"x_invalid":"\\udfff",')):
            p.write_bytes(data)
            with self.subTest(data=data[:25]), self.assertRaises(ValueError):
                f.build(self.src, self.bundle)

    def test_links_in_directory(self):
        try:
            (self.src / "unsafe").symlink_to(self.src / f.CARDS)
        except OSError:
            self.skipTest("Symlinks unavailable")
        with self.assertRaisesRegex(ValueError, "no links"):
            f.build(self.src, self.bundle)

    def test_reject_nonportable_archive_members(self):
        for name in ("../outside", "/outside", "X:/outside", "cards/CON.json", "cards/a.",
                     "a/b:c", "cards/?", "cards/a ", "cards//x"):
            with zipfile.ZipFile(self.bundle, "w") as z:
                z.writestr(name, "bad")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Invalid path"):
                f.unpack(self.bundle, self.out)
        self.assertFalse((self.root / "outside").exists())
        self.assertFalse(self.out.exists())

    def test_raw_zip_backslash_and_nul(self):
        # ZipInfo normalizes backslashes on Windows. Change both filenames after writing.
        for delim in (b"\\", b"\x00"):
            with zipfile.ZipFile(self.bundle, "w") as z:
                z.writestr("aXb", "bad")
            raw = self.bundle.read_bytes()
            self.assertEqual(raw.count(b"aXb"), 2)
            self.bundle.write_bytes(raw.replace(b"aXb", b"a" + delim + b"b"))
            with self.assertRaisesRegex(ValueError, "Invalid path"):
                f.unpack(self.bundle, self.out)

    def test_reject_zip_collisions_links_and_truncation(self):
        with zipfile.ZipFile(self.bundle, "w") as z:
            z.writestr("cards/a", "a")
            z.writestr("Cards/b", "b")
        with self.assertRaisesRegex(ValueError, "case collision"):
            f.unpack(self.bundle, self.out)
        with zipfile.ZipFile(self.bundle, "w") as z:
            info = zipfile.ZipInfo("cards/link")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "somewhere")
        with self.assertRaisesRegex(ValueError, "Unsupported ZIP"):
            f.unpack(self.bundle, self.out)
        self.bundle.write_bytes(b"PK")
        with self.assertRaises(ValueError):
            f.unpack(self.bundle, self.out)

    @unittest.skipUnless(importlib.util.find_spec("jsonschema"), "Optional schema checker absent")
    def test_packaged_json_schemas(self):
        import jsonschema
        self.reflex()
        f.build(self.src, self.bundle)
        m = f.unpack(self.bundle, self.out)
        for name, instance in (("manifest", m), ("card", json.loads((self.out / f.CARDS).read_bytes()))):
            schema = json.loads((ROOT / "spec" / f"{name}.schema.json").read_bytes())
            jsonschema.validate(instance, schema)
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate(dict(instance, unknown=True), schema)
