"""Optional detached signatures over the exact bytes of a local catalog."""
from hashlib import sha256
import os
from pathlib import Path

DOMAIN = b"OSC-CATALOG-v1\x00"


def _crypto():
    try:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ed25519
    except ImportError as exc:
        raise ValueError("Signed catalogs require the optional 'cryptography' package with Ed25519 support") from exc
    return ed25519, serialization, InvalidSignature, UnsupportedAlgorithm


def _write_new(files):
    """Create exclusive files. Restrict access to private bytes at creation."""
    created = []
    try:
        for path, content, mode in files:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            with os.fdopen(os.open(path, flags, mode), "wb") as stream:
                created.append((path, os.fstat(stream.fileno())))
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
    except OSError as exc:
        for path, identity in reversed(created):
            try:
                if os.path.samestat(path.lstat(), identity):
                    path.unlink()
            except OSError:
                pass
        raise ValueError(f"Failed to create new signing file: {exc}") from exc


def _load(path, *, private=False):
    ed, ser, _, unsupported = _crypto()
    kind = "PRIVATE" if private else "PUBLIC"
    try:
        pem = Path(path).read_bytes().strip()
        if (pem.count(b"-----BEGIN ") != 1 or
                not pem.startswith(f"-----BEGIN {kind} KEY-----".encode("ascii")) or
                not pem.endswith(f"-----END {kind} KEY-----".encode("ascii"))):
            raise ValueError("Expected one PEM key")
        if private:
            key = ser.load_pem_private_key(pem, password=None)
            expected = ed.Ed25519PrivateKey
        else:
            key = ser.load_pem_public_key(pem)
            expected = ed.Ed25519PublicKey
        if not isinstance(key, expected):
            raise ValueError("Wrong key type")
        return key
    except (ValueError, OSError, TypeError, unsupported) as exc:
        raise ValueError(f"Cannot load Ed25519 {kind.lower()} key from {path}") from exc


def _fingerprint(public_key):
    _, ser, _, _ = _crypto()
    return sha256(public_key.public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)).hexdigest()


def fingerprint(public: Path) -> str:
    """Return lowercase SHA-256 hex of the 32 raw public key bytes."""
    return _fingerprint(_load(public))


def keygen(private: Path, public: Path) -> dict:
    """Generate a local signing key and public verification key."""
    ed, ser, _, unsupported = _crypto()
    private, public = Path(private), Path(public)
    try:
        key = ed.Ed25519PrivateKey.generate()
    except unsupported as exc:
        raise ValueError("This cryptography backend lacks Ed25519 support") from exc
    pub = key.public_key()
    secret = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    spki = pub.public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo)
    _write_new([(private, secret, 0o600), (public, spki, 0o644)])
    return {"private": str(private), "public": str(public), "fingerprint": _fingerprint(pub)}


def sign(catalog: Path, private: Path, dest: Path) -> dict:
    """Sign a reviewed vendor index as bytes, preserving all whitespace."""
    key = _load(private, private=True)
    try:
        data = Path(catalog).read_bytes()
    except OSError as exc:
        raise ValueError(f"Cannot read catalog: {exc}") from exc
    signature = key.sign(DOMAIN + data)
    _write_new([(Path(dest), signature, 0o644)])
    return {"signature": str(dest), "fingerprint": _fingerprint(key.public_key()),
            "catalog_sha256": sha256(data).hexdigest()}


def verify(data: bytes, signature: bytes, public: Path) -> str:
    """Verify against a public key supplied by the host and return its fingerprint."""
    if not isinstance(data, bytes) or not isinstance(signature, bytes) or len(signature) != 64:
        raise ValueError("Expected catalog bytes and a raw 64-byte Ed25519 signature")
    key = _load(public)
    _, _, invalid, unsupported = _crypto()
    try:
        key.verify(signature, DOMAIN + data)
    except (invalid, unsupported, ValueError) as exc:
        raise ValueError("Catalog signature verification failed") from exc
    return _fingerprint(key)
