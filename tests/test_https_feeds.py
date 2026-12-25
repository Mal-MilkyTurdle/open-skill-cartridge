"""Tests for static HTTPS / loopback HTTP feeds, tamper rejection, and LF-only guarantees."""
from __future__ import annotations

from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
import threading
import unittest

from skillpm import catalog, formats, signing
from skillpm.manager import session


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


@contextmanager
def serve_directory(directory: Path):
    handler = partial(_QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _make_source(root: Path, publisher: str, name: str, version: str, card_text: str) -> Path:
    src = root / f"{name}-{version}-src"
    (src / "cards").mkdir(parents=True)
    (src / "cartridge.json").write_bytes(
        (json.dumps({
            "spec_version": "0.2",
            "publisher": publisher,
            "name": name,
            "version": version,
            "sdk_target": f"DemoSDK {version}",
            "domain": "demo_sdk",
            "license": "Apache-2.0",
        }, sort_keys=True) + "\n").encode("utf-8")
    )
    (src / "cards" / "api_cards.jsonl").write_bytes(
        (json.dumps({
            "id": "rule_1",
            "domain": "demo_sdk",
            "kind": "api_rule",
            "title": "Demo rule",
            "content": card_text,
            "symbols": ["demo.call"],
        }, sort_keys=True) + "\n").encode("utf-8")
    )
    return src


class StaticHttpFeedTests(unittest.TestCase):
    def test_rejects_plain_non_loopback_http(self):
        with self.assertRaises(ValueError):
            catalog.validate_feed_url("http://example.com/feed")
        with self.assertRaises(ValueError):
            catalog.validate_feed_url("https://user:pass@example.com/feed")
        with self.assertRaises(ValueError):
            catalog.validate_feed_url("https://example.com/feed?token=1")
        self.assertEqual(
            catalog.validate_feed_url("https://example.com/feed/"),
            "https://example.com/feed",
        )
        # Hugging Face Hub & GitHub Releases shorthands
        self.assertTrue(catalog.is_remote_url("hf://Mal-MilkyTurdle/open-skill-cartridges"))
        self.assertTrue(catalog.is_remote_url("gh://Mal-MilkyTurdle/open-skill-cartridge@v0.3.0"))
        self.assertEqual(
            catalog.validate_feed_url("hf://Mal-MilkyTurdle/open-skill-cartridges"),
            "https://huggingface.co/Mal-MilkyTurdle/open-skill-cartridges/resolve/main",
        )
        self.assertEqual(
            catalog.validate_feed_url("hf://datasets/Mal-MilkyTurdle/osc-feed@v0.3.0/catalog"),
            "https://huggingface.co/datasets/Mal-MilkyTurdle/osc-feed/resolve/v0.3.0/catalog",
        )
        self.assertEqual(
            catalog.validate_feed_url("gh://Mal-MilkyTurdle/open-skill-cartridge@v0.3.0"),
            "https://github.com/Mal-MilkyTurdle/open-skill-cartridge/releases/download/v0.3.0",
        )
        self.assertEqual(
            catalog.validate_feed_url("gh://Mal-MilkyTurdle/open-skill-cartridge"),
            "https://github.com/Mal-MilkyTurdle/open-skill-cartridge/releases/latest/download",
        )

    def test_sha256_pinned_remote_install_update_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            feed1 = root / "feed1"
            feed2 = root / "feed2"
            feed1.mkdir()
            feed2.mkdir()
            s1 = _make_source(root, "acme", "gizmo", "1.0.0", "Use demo.call(v=1).")
            s2 = _make_source(root, "acme", "gizmo", "1.1.0", "Use demo.call(v=2).")
            formats.build(s1, feed1 / "gizmo-1.0.0.cartridge.zip")
            idx1 = catalog.build_index(feed1, sequence=1)
            formats.build(s1, feed2 / "gizmo-1.0.0.cartridge.zip")
            formats.build(s2, feed2 / "gizmo-1.1.0.cartridge.zip")
            idx2 = catalog.build_index(feed2, sequence=2)

            home = root / "store"
            with serve_directory(feed1) as url1:
                with session(home) as db:
                    info = db.source("acme", url1, pin=idx1["sha256"])
                    self.assertEqual(info["path"], url1)
                    inst = db.install("gizmo@1.0.0")
                    self.assertEqual(inst["version"], "1.0.0")
                    hits = db.search("gizmo", "demo.call", 5)["hits"]
                    self.assertEqual(len(hits), 1)
                    self.assertIn("v=1", hits[0]["content"])

            with serve_directory(feed2) as url2:
                with session(home) as db:
                    db.source("acme", url2, pin=idx2["sha256"], refresh=True)
                    upd = db.update("gizmo")
                    self.assertEqual(upd["changes"][0]["version"], "1.1.0")
                    rb = db.rollback("gizmo")
                    self.assertEqual(rb["version"], "1.0.0")

    def test_remote_tampered_archive_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            feed = root / "feed"
            feed.mkdir()
            s1 = _make_source(root, "acme", "gizmo", "1.0.0", "Use demo.call(v=1).")
            zpath = feed / "gizmo-1.0.0.cartridge.zip"
            formats.build(s1, zpath)
            idx = catalog.build_index(feed, sequence=1)
            # Tamper a byte while preserving exact file size
            raw = bytearray(zpath.read_bytes())
            raw[-1] ^= 0xFF
            zpath.write_bytes(bytes(raw))

            home = root / "store"
            with serve_directory(feed) as url:
                with session(home) as db:
                    db.source("acme", url, pin=idx["sha256"])
                    with self.assertRaises(ValueError):
                        db.install("gizmo@1.0.0")

    @unittest.skipUnless(find_spec("cryptography"), "Optional signing backend absent")
    def test_ed25519_signed_remote_feed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            keys = root / "keys"
            keys.mkdir()
            kp = signing.keygen(keys / "pub.key", keys / "pub.pem")
            feed = root / "feed"
            feed.mkdir()
            s1 = _make_source(root, "acme", "gizmo", "1.0.0", "Signed rule.")
            formats.build(s1, feed / "gizmo-1.0.0.cartridge.zip")
            catalog.build_index(feed, sequence=1)
            signing.sign(feed / "index.json", keys / "pub.key", feed / "index.json.sig")

            home = root / "store"
            with serve_directory(feed) as url:
                with session(home) as db:
                    db.source("acme", url, public=keys / "pub.pem", fingerprint=kp["fingerprint"])
                    inst = db.install("acme/gizmo")
                    self.assertEqual(inst["version"], "1.0.0")
                    self.assertEqual(inst["source"], "ed25519")

    def test_lf_only_canonical_outputs_on_windows(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            feed = root / "feed"
            feed.mkdir()
            s1 = _make_source(root, "acme", "gizmo", "1.0.0", "Line1\nLine2")
            zpath = feed / "gizmo-1.0.0.cartridge.zip"
            formats.build(s1, zpath)
            catalog.build_index(feed, sequence=1)
            idx_bytes = (feed / "index.json").read_bytes()
            self.assertNotIn(b"\r\n", idx_bytes)
            with catalog.unpacked(zpath) as (_, unpacked_dir):
                self.assertNotIn(b"\r\n", (unpacked_dir / "manifest.json").read_bytes())
                self.assertNotIn(b"\r\n", (unpacked_dir / "cards" / "api_cards.jsonl").read_bytes())
