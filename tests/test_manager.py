"""Exercise the public session API against real temporary, offline catalogs."""
from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from skillpm import catalog, formats, signing
from skillpm.manager import session


class ManagerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / "user"
        self.state = self.home / "state.json"

    def archive(self, folder, name="tools", version="1.0.0", publisher="acme", text="View bevels"):
        src = self.root / "source"
        (src / "cards").mkdir(parents=True, exist_ok=True)
        m = dict(spec_version="0.2", name=name, version=version, publisher=publisher,
                 domain="mesh", sdk_target="demo 1", license="MIT")
        card = dict(id="one", kind="topic", title="Demo", content=text)
        (src / "cartridge.json").write_bytes(catalog.encoded(m))
        (src / formats.CARDS).write_bytes(catalog.encoded(card))
        target = folder / f"{name}-{version}.cartridge.zip"
        formats.build(src, target)
        return target

    def feed(self, sequence, publisher="acme", version="1.0.0", names=("tools",)):
        path = self.root / f"{publisher}-{sequence}"
        for name in names:
            self.archive(path, name, version, publisher)
        return path, catalog.build_index(path, sequence)["sha256"]

    def test_catalog_lifecycle_with_numeric_versions(self):
        path = self.root / "feed"
        self.archive(path, version="1.10.0")
        self.archive(path, version="1.2.0")
        pin = catalog.build_index(path, 1)["sha256"]
        with session(self.home) as db:
            db.source("acme", path, pin=pin)
            self.assertEqual(db.available()[0]["latest"], "1.10.0")
            row = db.install("tools@1.2.0")
            self.assertTrue(row["active"])
            self.assertEqual(row["source"], "sha256")
        before = self.state.read_bytes()
        with session(self.home) as db:
            preview = db.update(dry_run=True)
            self.assertEqual(preview["changes"],
                             [dict(id="acme/tools", previous="1.2.0", version="1.10.0")])
            self.assertEqual(len(db.listing(cached=True)), 1)
        self.assertEqual(before, self.state.read_bytes())
        with session(self.home) as db:
            self.assertEqual(db.update("tools")["changes"], preview["changes"])
            self.assertEqual(db.show("acme/tools")["retained"], ["1.2.0", "1.10.0"])
            self.assertEqual(db.verify(cached=True)["count"], 2)
            self.assertEqual(db.search("tools", "bevels", 1)["hits"][0]["id"], "one")
            plan = db.plan("tools", model="demo", revision="r1", contract="freeform")
            self.assertEqual(plan["primary_mode"], "cards_only")
            self.assertTrue(Path(plan["cards_path"]).is_file())
        with self.assertRaises(ValueError), session(self.home) as db:
            db.install("tools@1.2.0")
        with session(self.home) as db:
            self.assertEqual(db.rollback("tools")["version"], "1.2.0")
            self.assertEqual(db.install("tools")["version"], "1.10.0")
            self.assertEqual(db.rollback("acme/tools@1.2.0")["version"], "1.2.0")
            self.assertTrue(db.uninstall("tools")["cache_retained"])
        with session(self.home) as db:
            self.assertEqual(db.listing(), [])
            self.assertEqual(db.verify(cached=True)["count"], 2)

    def test_lock_restore_uses_retained_objects_and_preserves_unrelated_skills(self):
        source, pin = self.feed(1, names=("tools", "extra"))
        with session(self.home) as db:
            db.source("acme", source, pin=pin)
            db.install("tools")
            db.install("extra")
            lock = db.snapshot()
        local = self.archive(self.root / "mine", publisher="local", name="third")
        with session(self.home) as db:
            db.uninstall("tools")
            db.uninstall("extra")
            db.install(file=local)
        source.rename(self.root / "offline")
        before = self.state.read_bytes()
        for change in ("digest", "version", "duplicate"):
            bad = deepcopy(lock)
            tail = bad["packages"][-1]
            if change == "digest":
                tail["manifest_sha256"] = "0" * 64
            elif change == "version":
                tail["version"] = "9.9.9"
            else:
                bad["packages"].append(tail)
            with self.subTest(change=change), self.assertRaises(ValueError), session(self.home) as db:
                db.restore(bad)
            self.assertEqual(self.state.read_bytes(), before)
        with session(self.home) as db:
            result = db.restore(catalog.decode(catalog.encoded(lock)))
            self.assertEqual(result["restored"], ["acme/extra", "acme/tools"])
        with session(self.home) as db:
            self.assertEqual([r["id"] for r in db.listing()],
                             ["acme/extra", "acme/tools", "local/third"])
            self.assertEqual(db.verify()["count"], 3)

    def test_multi_update_aborts_after_second_archive_fails(self):
        first, pin = self.feed(1, names=("alpha", "beta"))
        newer, new_pin = self.feed(2, version="2.0.0", names=("alpha", "beta"))
        with session(self.home) as db:
            db.source("acme", first, pin=pin)
            db.install("alpha")
            db.install("beta")
            db.source("acme", newer, pin=new_pin, refresh=True)
        before = self.state.read_bytes()
        second = newer / "beta-2.0.0.cartridge.zip"
        good = second.read_bytes()
        second.write_bytes(good[:-1] + bytes([good[-1] ^ 1]))
        with self.assertRaises(ValueError), session(self.home) as db:
            db.update()
        self.assertEqual(self.state.read_bytes(), before)
        with session(self.home) as db:
            self.assertEqual([r["version"] for r in db.listing()], ["1.0.0", "1.0.0"])
            self.assertEqual(len(db.listing(cached=True)), 2)
        second.write_bytes(good)
        with session(self.home) as db:
            self.assertEqual(len(db.update()["changes"]), 2)
            self.assertEqual([r["version"] for r in db.listing()], ["2.0.0", "2.0.0"])
            self.assertEqual(db.verify(cached=True)["count"], 4)

    def test_local_archive_and_directory_pins_and_version_conflicts(self):
        release = self.archive(self.root / "mine")
        tree = self.root / "extracted"
        formats.unpack(release, tree)
        with self.assertRaises(ValueError), session(self.home) as db:
            db.install(file=release, pin="0" * 64)
        with self.assertRaises(ValueError), session(self.home) as db:
            db.install(file=tree, pin=formats.sha(release))
        with session(self.home) as db:
            self.assertTrue(db.install(file=release, pin=formats.sha(release))["pinned"])
            row = db.install(file=tree, pin=formats.sha(tree / "manifest.json"))
            self.assertEqual(row["source"], "file")
            self.assertEqual(db.update()["without_offer"], ["acme/tools"])
        impostor = self.archive(self.root / "changed", text="Rewritten")
        with self.assertRaises(ValueError), session(self.home) as db:
            db.install(file=impostor)
        with session(self.home) as db:
            self.assertEqual(db.show("tools")["manifest_sha256"], row["manifest_sha256"])

    def test_imported_publisher_and_digest_source_are_mutually_exclusive(self):
        path, pin = self.feed(1)
        local = self.archive(self.root / "mine", name="different")
        with session(self.home) as db:
            db.install(file=local)
            db.uninstall("different")
        with self.assertRaises(ValueError), session(self.home) as db:
            db.source("acme", path, pin=pin)
        other = self.root / "second-user"
        with session(other) as db:
            db.source("acme", path, pin=pin)
        with self.assertRaises(ValueError), session(other) as db:
            db.install(file=local)

    def test_ambiguous_name_requires_publisher(self):
        with session(self.home) as db:
            for pub in ("acme", "second"):
                path, pin = self.feed(1, publisher=pub)
                db.source(pub, path, pin=pin)
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                db.install("tools")
            db.install("acme/tools")
            db.install("second/tools")
            self.assertEqual(len(db.listing()), 2)
            with self.assertRaisesRegex(ValueError, "Ambiguous"):
                db.uninstall("tools")
            db.uninstall("second/tools")
            self.assertEqual(db.show("tools")["id"], "acme/tools")

    def test_tampered_retained_object_fails_verification_and_rollback(self):
        old = self.archive(self.root / "mine")
        new = self.archive(self.root / "mine", version="1.1.0")
        with session(self.home) as db:
            db.install(file=old)
            _, obj = db.current("tools")
            db.install(file=new)
        (obj / formats.CARDS).write_bytes(b"{}\n")
        before = self.state.read_bytes()
        with self.assertRaises(ValueError), session(self.home) as db:
            db.verify(cached=True)
        with self.assertRaises(ValueError), session(self.home) as db:
            db.rollback("tools")
        self.assertEqual(before, self.state.read_bytes())
        with session(self.home) as db:
            self.assertEqual(db.verify()["count"], 1)
            self.assertEqual(db.show("tools")["version"], "1.1.0")

    def test_active_manifest_change_blocks_search_and_planning(self):
        local = self.archive(self.root / "mine")
        with session(self.home) as db:
            db.install(file=local)
            manifest, obj = db.current("tools")
        # The contents still satisfy the schema, but no longer match the local pin.
        manifest["license"] = "Changed"
        (obj / "manifest.json").write_bytes(catalog.encoded(manifest))
        with session(self.home) as db:
            with self.assertRaises(ValueError):
                db.search("tools", "bevels", 1)
            with self.assertRaises(ValueError):
                db.plan("tools", model="demo", revision="r1", contract="freeform")

    @unittest.skipUnless(find_spec("cryptography"), "Optional cryptography backend unavailable")
    def test_signed_refresh_uses_pinned_copy_and_rejects_local_import(self):
        private, public = self.root / "key.pem", self.root / "pub.pem"
        fp = signing.keygen(private, public)["fingerprint"]
        first, _ = self.feed(1)
        next_dir, _ = self.feed(2, version="2.0.0")
        for folder in (first, next_dir):
            signing.sign(folder / "index.json", private, folder / "index.json.sig")
        with session(self.home) as db:
            db.source("acme", first, public=public, fingerprint=fp)
            self.assertEqual(db.install("tools")["source"], "ed25519")
        public.unlink()
        with self.assertRaises(ValueError), session(self.home) as db:
            db.install(file=next_dir / "tools-2.0.0.cartridge.zip")
        with session(self.home) as db:
            db.source("acme", next_dir, refresh=True)
            db.update()
            self.assertEqual(db.show("tools")["version"], "2.0.0")
            self.assertEqual(db.verify(cached=True)["count"], 2)
        stored = self.home / "keys" / (fp + ".pem")
        self.assertEqual(signing.fingerprint(stored), fp)
        stored.write_bytes(b"damaged")
        with self.assertRaises(ValueError), session(self.home) as db:
            db.verify()


if __name__ == "__main__":
    unittest.main()
