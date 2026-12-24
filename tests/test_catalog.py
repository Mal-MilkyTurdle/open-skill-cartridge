"""Local catalog publication, trust pins and source revision tests."""
from copy import deepcopy
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from skillpm import catalog, formats, signing


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "releases"
        self.folder.mkdir()
        self.index = self.folder / "index.json"

    def package(self, name="demo", version="1.0.0", publisher="acme"):
        src = self.root / "source"
        (src / "cards").mkdir(parents=True, exist_ok=True)
        manifest = dict(spec_version="0.2", name=name, publisher=publisher,
                        version=version, domain="demo", sdk_target="demo 1", license="MIT")
        (src / "cartridge.json").write_bytes(catalog.encoded(manifest))
        card = dict(id="one", title="An example", kind="example", content="A local card.")
        (src / formats.CARDS).write_bytes(catalog.encoded(card))
        archive = self.folder / f"{name}-{version}.cartridge.zip"
        formats.build(src, archive)
        return archive

    def publish(self):
        self.package()
        summary = catalog.build_index(self.folder, 2)
        return catalog.approve(self.folder, pin=summary["sha256"])

    def revise(self, index, previous):
        data = catalog.encoded(index)
        self.index.write_bytes(data)
        return catalog.approve(self.folder, pin=sha256(data).hexdigest(), previous=previous)

    def test_build_orders_by_name_then_numeric_version_and_binds_both_hashes(self):
        self.package("zoo")
        self.package("demo", "1.10.0")
        first = self.package("demo", "1.2.0")
        summary = catalog.build_index(self.folder, 1)
        data = self.index.read_bytes()
        self.assertEqual(summary["sha256"], sha256(data).hexdigest())
        idx = catalog.decode(data)
        self.assertEqual(catalog.encoded(idx), data)
        rows = idx["packages"]
        self.assertEqual([(r["name"], r["version"]) for r in rows],
                         [("demo", "1.2.0"), ("demo", "1.10.0"), ("zoo", "1.0.0")])
        self.assertEqual(rows[0]["bytes"], first.stat().st_size)
        self.assertEqual(rows[0]["sha256"], sha256(first.read_bytes()).hexdigest())
        with ZipFile(first) as release:
            manifest = release.read("manifest.json")
        self.assertEqual(rows[0]["manifest_sha256"], sha256(manifest).hexdigest())
        with self.assertRaises((ValueError, FileExistsError)):
            catalog.build_index(self.folder, 2)
        self.assertEqual(data, self.index.read_bytes())

    def test_no_empty_mixed_publisher_or_renamed_feeds(self):
        with self.assertRaises(ValueError):
            catalog.build_index(self.folder, 1)
        first = self.package()
        second = self.package("demo2", publisher="second")
        with self.assertRaises(ValueError):
            catalog.build_index(self.folder, 1)
        second.unlink()
        first.rename(self.folder / "other-1.0.0.cartridge.zip")
        with self.assertRaises(ValueError):
            catalog.build_index(self.folder, 1)
        self.assertFalse(self.index.exists())

    def test_index_validation(self):
        idx = self.publish()["index"]
        item = idx["packages"][0]
        for value in [0, -1, 1.5, "3", True, 2**53]:
            with self.subTest(sequence=value), self.assertRaises(ValueError):
                catalog.valid_index(dict(idx, sequence=value))
        for rows in [[], [item, item], [dict(item, archive="../" + item["archive"])],
                     [dict(item, version="1.01.0")], [dict(item, bytes=True)],
                     [dict(item, bytes=0)], [dict(item, sha256="A" * 64)],
                     [dict(item, manifest_sha256="f" * 63)], [dict(item, extra=1)]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                catalog.valid_index(dict(idx, packages=rows))

    def test_digest_pin_checks_exact_canonical_bytes(self):
        record = self.publish()
        self.assertEqual(catalog.check_source("acme", record), record["index"])
        for pin in [None, "0" * 64, "short"]:
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                catalog.approve(self.folder, pin=pin)
        data = self.index.read_bytes()
        for variant in (data.rstrip(), data.replace(b"\n", b"\r\n"),
                        b'{"sequence":2,' + data[1:]):
            self.index.write_bytes(variant)
            with self.assertRaises(ValueError):
                catalog.approve(self.folder, pin=sha256(variant).hexdigest())
        with self.assertRaises(ValueError):
            catalog.check_source("other", record)
        record["index"]["sequence"] += 1
        with self.assertRaises(ValueError):
            catalog.check_source("acme", record)

    def test_updates_repin_and_keep_release_history_after_removal(self):
        old = self.publish()
        idx = old["index"]
        for changes in [dict(sequence=1), dict(sequence=2), dict(sequence=3, publisher="other")]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.revise(dict(idx, **changes), old)
        previous_release = idx["packages"][0]
        next_release = dict(previous_release, version="1.1.0", archive="demo-1.1.0.cartridge.zip",
                            manifest_sha256="e" * 64)
        new = self.revise(dict(idx, sequence=3, packages=[next_release]), old)
        self.assertEqual(set(new["history"]), {"demo@1.0.0", "demo@1.1.0"})
        self.assertEqual(set(old["history"]), {"demo@1.0.0"})
        changed = dict(previous_release, manifest_sha256="f" * 64)
        with self.assertRaises(ValueError):
            self.revise(dict(idx, sequence=4, packages=[changed]), new)
        with self.assertRaises(ValueError):
            catalog.approve(self.folder, previous=new)
        restored = self.revise(dict(idx, sequence=4), new)
        self.assertEqual(restored["history"], new["history"])

    @unittest.skipUnless(find_spec("cryptography"), "Optional cryptography backend unavailable")
    def test_signed_source_roundtrip_and_update(self):
        secret, public = self.root / "private.pem", self.root / "public.pem"
        fp = signing.keygen(secret, public)["fingerprint"]
        self.package()
        catalog.build_index(self.folder, 1)
        sig = self.folder / "index.json.sig"
        signing.sign(self.index, secret, sig)
        with self.assertRaises(ValueError):
            catalog.approve(self.folder, public=public, fingerprint="0" * 64)
        old = catalog.approve(self.folder, public=public, fingerprint=fp)
        self.assertEqual(old["trust"], "ed25519")
        self.assertEqual(catalog.check_source("acme", old)["sequence"], 1)
        self.index.write_bytes(catalog.encoded(dict(old["index"], sequence=2)))
        with self.assertRaises(ValueError):
            catalog.approve(self.folder, previous=old)  # Old signature over new data
        with self.assertRaises(ValueError):
            catalog.approve(self.folder, previous=old, pin=formats.sha(self.index))
        sig.unlink()
        signing.sign(self.index, secret, sig)
        new = catalog.approve(self.folder, previous=old)
        self.assertEqual(catalog.check_source("acme", new)["sequence"], 2)
        bad = deepcopy(new)
        bad["signature"] = old["signature"]
        with self.assertRaises(ValueError):
            catalog.check_source("acme", bad)
        sig.write_bytes(bytes(64))
        with self.assertRaises(ValueError):
            catalog.approve(self.folder, public=public, fingerprint=fp)



class CatalogSchemas(unittest.TestCase):
    @unittest.skipUnless(find_spec("jsonschema"), "Optional schema checker absent")
    def test_worked_vectors(self):
        import jsonschema
        here = Path(__file__).resolve().parents[1]
        index = catalog.decode((here/"examples"/"release"/"index.json").read_bytes())
        row = index["packages"][0]
        lock = dict(format="osc-lock-1",packages=[dict(id="demo/blender",version=row["version"],
                                                    manifest_sha256=row["manifest_sha256"])])
        for name, sample in (("index",index),("lock",lock)):
            schema = catalog.decode((here/"spec"/(name+".schema.json")).read_bytes())
            jsonschema.validate(sample,schema)
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate(dict(sample,token="no"),schema)


if __name__ == "__main__":
    unittest.main()
