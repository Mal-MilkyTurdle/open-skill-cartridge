"""Offline tests. Every signing key is freshly generated in a temporary folder."""
from hashlib import sha256
from importlib.util import find_spec
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from skillpm import signing


class OptionalSigning(unittest.TestCase):
    def test_missing_backend_fails_closed(self):
        with patch.dict("sys.modules", {"cryptography.exceptions": None}):
            with self.assertRaisesRegex(ValueError, "optional 'cryptography'"):
                signing.verify(b"index", bytes(64), Path("unused"))


@unittest.skipUnless(find_spec("cryptography"), "Optional cryptography backend unavailable")
class Ed25519Signing(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.key = self.root / "private.pem"
        self.pub = self.root / "public.pem"
        self.cat = self.root / "index.json"
        self.sig = self.root / "index.json.sig"
        self.data = b'{"format":"osc-index-1","packages":[],"publisher":"example","sequence":1}\n'
        self.cat.write_bytes(self.data)
        self.fp = signing.keygen(self.key, self.pub)["fingerprint"]

    def test_round_trip_and_wire_format(self):
        from cryptography.hazmat.primitives import serialization
        self.assertTrue(self.key.read_bytes().startswith(b"-----BEGIN " + b"PRIVATE KEY-----"))
        self.assertTrue(self.pub.read_bytes().startswith(b"-----BEGIN PUBLIC KEY-----"))
        if os.name == "posix":
            self.assertEqual(self.key.stat().st_mode & 0o077, 0)
        report = signing.sign(self.cat, self.key, self.sig)
        self.assertEqual(report["catalog_sha256"], sha256(self.data).hexdigest())
        self.assertEqual(report["fingerprint"], self.fp)
        self.assertEqual(signing.fingerprint(self.pub), self.fp)
        sig = self.sig.read_bytes()
        self.assertEqual(len(sig), 64)
        self.assertEqual(signing.verify(self.data, sig, self.pub), self.fp)
        pub = serialization.load_pem_public_key(self.pub.read_bytes())
        pub.verify(sig, b"OSC-CATALOG-v1\x00" + self.data)
        raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.assertEqual(self.fp, sha256(raw).hexdigest())

    def test_wrong_key_or_bytes_or_signature(self):
        signing.sign(self.cat, self.key, self.sig)
        sig = self.sig.read_bytes()
        other = self.root / "other.pem"
        signing.keygen(self.root / "other-key.pem", other)
        inputs = ((self.data, sig, other), (self.data.rstrip(), sig, self.pub),
                  (self.data.replace(b"\n", b"\r\n"), sig, self.pub),
                  (self.data, bytes([sig[0] ^ 1]) + sig[1:], self.pub),
                  (self.data, sig + b"\n", self.pub), (self.data, sig[:-1], self.pub),
                  (self.data, sig, self.key), (self.data, sig, self.cat))
        for i, args in enumerate(inputs):
            with self.subTest(index=i), self.assertRaises(ValueError):
                signing.verify(*args)

    def test_domain_required(self):
        from cryptography.hazmat.primitives import serialization
        private_key = serialization.load_pem_private_key(self.key.read_bytes(), password=None)
        with self.assertRaises(ValueError):
            signing.verify(self.data, private_key.sign(self.data), self.pub)

    def test_no_overwrites_or_partial_keypair(self):
        first = self.key.read_bytes()
        second = self.pub.read_bytes()
        other_key = self.root / "fresh.pem"
        for secret, pub in ((self.key, self.pub), (other_key, self.pub), (other_key, other_key)):
            with self.assertRaises(ValueError):
                signing.keygen(secret, pub)
            self.assertFalse(other_key.exists())
        with self.assertRaises(ValueError):
            signing.sign(self.cat, self.key, self.cat)
        with self.assertRaises(ValueError):
            signing.sign(self.cat, self.pub, self.sig)
        self.assertFalse(self.sig.exists())
        self.assertEqual(self.cat.read_bytes(), self.data)
        self.assertEqual(self.key.read_bytes(), first)
        self.assertEqual(self.pub.read_bytes(), second)

    def test_other_key_type_and_ambiguous_pem(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        self.pub.write_bytes(X25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        with self.assertRaises(ValueError):
            signing.fingerprint(self.pub)
        self.key.write_bytes(self.key.read_bytes() * 2)
        with self.assertRaises(ValueError):
            signing.sign(self.cat, self.key, self.sig)

    def test_conformance_vector(self):
        path = Path(__file__).resolve().parents[1] / "spec/signatures/vector.json"
        v = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(v["domain_hex"], signing.DOMAIN.hex())
        self.assertEqual(sha256(bytes.fromhex(v["public_raw_hex"])).hexdigest(), v["fingerprint"])
        self.pub.write_bytes(v["public_pem"].encode("ascii"))
        self.assertEqual(signing.verify(v["input_utf8"].encode("utf-8"),
                                        bytes.fromhex(v["signature_hex"]), self.pub), v["fingerprint"])


if __name__ == "__main__":
    unittest.main()
