"""Approved local and static HTTPS publisher catalogs. Zero central registry required."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import json
from pathlib import Path
import re
import ssl
import stat
import tempfile
import urllib.parse
import urllib.request

from . import formats

DEFAULT_HTTP_TIMEOUT = 30.0
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


_SLUG_SEG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")


def is_remote_url(value) -> bool:
    return isinstance(value, str) and value.startswith(("https://", "http://", "hf://", "gh://"))


def expand_feed_url(url: str) -> str:
    """Expand `hf://[datasets/]<owner>/<repo>[@rev][/subpath]` and `gh://<owner>/<repo>[@tag]` shorthands."""
    need(isinstance(url, str) and len(url) <= 2048, "Invalid feed URL")
    raw = url.strip().rstrip("/")
    if raw.startswith("hf://"):
        body = raw[len("hf://") :].strip("/")
        is_ds = False
        if body.startswith("datasets/"):
            is_ds = True
            body = body[len("datasets/") :]
        parts = body.split("/")
        need(len(parts) >= 2, "Expected hf://<owner>/<repo>[@revision][/subpath]")
        owner = parts[0]
        repo_rev = parts[1]
        sub_parts = parts[2:]
        repo, rev = repo_rev.split("@", 1) if "@" in repo_rev else (repo_rev, "main")
        for seg in (owner, repo, rev, *sub_parts):
            need(bool(_SLUG_SEG_RE.match(seg)) and seg not in (".", ".."), f"Invalid hf:// segment {seg!r}")
        prefix = "https://huggingface.co/datasets" if is_ds else "https://huggingface.co"
        base = f"{prefix}/{owner}/{repo}/resolve/{rev}"
        return f"{base}/{'/'.join(sub_parts)}" if sub_parts else base

    if raw.startswith("gh://"):
        body = raw[len("gh://") :].strip("/")
        parts = body.split("/")
        need(len(parts) == 2, "Expected gh://<owner>/<repo>[@tag]")
        owner, repo_tag = parts[0], parts[1]
        if "@" in repo_tag:
            repo, tag = repo_tag.split("@", 1)
            for seg in (owner, repo, tag):
                need(bool(_SLUG_SEG_RE.match(seg)) and seg not in (".", ".."), f"Invalid gh:// segment {seg!r}")
            return f"https://github.com/{owner}/{repo}/releases/download/{tag}"
        for seg in (owner, repo_tag):
            need(bool(_SLUG_SEG_RE.match(seg)) and seg not in (".", ".."), f"Invalid gh:// segment {seg!r}")
        return f"https://github.com/{owner}/{repo_tag}/releases/latest/download"

    return raw


def validate_feed_url(url: str) -> str:
    expanded = expand_feed_url(url)
    need(isinstance(expanded, str) and len(expanded) <= 2048, "Invalid feed URL")
    parsed = urllib.parse.urlparse(expanded)
    need(parsed.scheme in ("https", "http") and bool(parsed.hostname),
         "Feed URL must use https://, hf://, gh:// (or loopback http:// for local testing)")
    if parsed.scheme == "http":
        need(parsed.hostname.lower() in _LOOPBACK_HOSTS,
             "Plain HTTP is only permitted for loopback testing; use https://, hf://, or gh:// for remote feeds")
    need(not parsed.username and not parsed.password and not parsed.fragment and not parsed.query,
         "Feed base URL must not contain credentials, queries, or fragments")
    return expanded.rstrip("/")


def fetch_remote_bytes(url: str, limit: int, *, timeout: float = DEFAULT_HTTP_TIMEOUT) -> bytes:
    parsed = urllib.parse.urlparse(url)
    need(parsed.scheme in ("https", "http") and bool(parsed.hostname), "Invalid download URL")
    if parsed.scheme == "http":
        need(parsed.hostname.lower() in _LOOPBACK_HOSTS, "Refusing non-loopback plain HTTP download")
    ctx = ssl.create_default_context() if parsed.scheme == "https" else None
    req = urllib.request.Request(url, headers={"User-Agent": "osc-skillpm/0.2"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        final_parsed = urllib.parse.urlparse(resp.geturl())
        if final_parsed.scheme == "http":
            need((final_parsed.hostname or "").lower() in _LOOPBACK_HOSTS,
                 "Refusing redirect downgrade from HTTPS to non-loopback HTTP")
        else:
            need(final_parsed.scheme == "https", "Unsupported redirect scheme")
        chunks = []
        total = 0
        while True:
            chunk = resp.read(min(65536, limit + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            need(total <= limit, "Remote payload exceeds size limit")
            chunks.append(chunk)
        return b"".join(chunks)


def download_remote_file(url: str, dest: Path, limit: int, *, timeout: float = DEFAULT_HTTP_TIMEOUT) -> int:
    parsed = urllib.parse.urlparse(url)
    need(parsed.scheme in ("https", "http") and bool(parsed.hostname), "Invalid download URL")
    if parsed.scheme == "http":
        need(parsed.hostname.lower() in _LOOPBACK_HOSTS, "Refusing non-loopback plain HTTP download")
    ctx = ssl.create_default_context() if parsed.scheme == "https" else None
    req = urllib.request.Request(url, headers={"User-Agent": "osc-skillpm/0.2"})
    total = 0
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp, dest.open("xb") as out:
        final_parsed = urllib.parse.urlparse(resp.geturl())
        if final_parsed.scheme == "http":
            need((final_parsed.hostname or "").lower() in _LOOPBACK_HOSTS,
                 "Refusing redirect downgrade from HTTPS to non-loopback HTTP")
        else:
            need(final_parsed.scheme == "https", "Unsupported redirect scheme")
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            need(total <= limit, "Remote archive exceeds expected size")
            out.write(chunk)
    return total


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    need(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value), "Expected lowercase SHA-256")
    return value


def encoded(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                       allow_nan=False) + "\n").encode("ascii")


def decode(data):
    def pairs(items):
        out = dict(items)
        need(len(out) == len(items), "Repeated JSON field")
        return out
    def reject(_):
        raise ValueError("Nonfinite JSON number")
    result = json.loads(data.decode("utf8"), object_pairs_hook=pairs, parse_constant=reject)
    need(type(result) is dict, "Expected JSON object")
    return result


def plain(path):
    s = path.lstat()
    need(not stat.S_ISLNK(s.st_mode) and not getattr(s,"st_file_attributes",0) &
         stat.FILE_ATTRIBUTE_REPARSE_POINT, f"Links or reparse points are unsupported at {path}")


def readfile(path, limit):
    plain(path)
    need(path.is_file() and path.stat().st_size <= limit, f"Missing or oversized file {path}")
    with path.open("rb") as f:
        data = f.read(limit+1)
    need(len(data) <= limit, "Input exceeds size limit")
    return data


def new_file(path, data):
    with path.open("xb") as f:
        f.write(data)


def publisher(m):
    if m["spec_version"]=="0.1":
        return "legacy"
    pub = formats.slug(m["publisher"])
    need(pub!="legacy","Publisher 'legacy' reserved by the reference client")
    return pub


def identity(m):
    return publisher(m)+"/"+formats.slug(m["name"])


def parse_ref(text, full=False):
    """NAME, PUBLISHER/NAME, and either followed by @X.Y.Z."""
    label, at, ver = text.partition("@")
    parts = label.split("/")
    need(len(parts)==2 or (len(parts)==1 and not full), "Expected publisher/name")
    for part in parts:
        formats.slug(part)
    if at:
        formats.version(ver)
    return label, ver or None


@contextmanager
def unpacked(source):
    with tempfile.TemporaryDirectory(prefix="osc-") as td:
        folder = Path(td)/"staging"
        m = formats.unpack(source, folder)
        yield m, folder


def valid_index(index):
    need(set(index)=={"format","publisher","sequence","packages"} and
         index["format"]=="osc-index-1", "Unsupported index format")
    pub = formats.slug(index["publisher"])
    need(pub!="legacy", "Legacy packages are local imports only")
    n = index["sequence"]
    need(type(n) is int and 1<=n<=2**53-1, "Sequence must be a positive safe integer")
    records = index["packages"]
    need(type(records) is list and 1<=len(records)<=2048,"Expected 1 to 2048 releases")
    seen = set()
    for r in records:
        need(type(r) is dict and set(r)=={"name","version","archive","bytes","sha256","manifest_sha256"},
             "Bad catalog entry")
        name = formats.slug(r["name"])
        ver = r["version"]
        formats.version(ver)
        target = f"{name}-{ver}.cartridge.zip"
        need(r["archive"]==target and target not in seen, "Duplicate or invalid archive filename")
        seen.add(target)
        need(type(r["bytes"]) is int and 0<r["bytes"]<=formats.MAX_ARCHIVE,"Invalid archive size")
        digest(r["sha256"])
        digest(r["manifest_sha256"])
    return index


def build_index(folder, sequence):
    """Build a single publisher's local index. Require an explicit new directory per revision."""
    folder = Path(folder)
    plain(folder)
    records = []
    pubs = set()
    for archive in sorted(folder.glob("*.cartridge.zip")):
        plain(archive)
        need(archive.is_file(), "Expected a ZIP file")
        with unpacked(archive) as (m, root):
            pubs.add(publisher(m))
            records.append(dict(name=m["name"],version=m["version"],archive=archive.name,
                                bytes=archive.stat().st_size,sha256=formats.sha(archive),
                                manifest_sha256=formats.sha(root/"manifest.json")))
    need(len(pubs)==1,"Expected one publisher and at least one archive")
    idx=valid_index(dict(format="osc-index-1",publisher=pubs.pop(),sequence=sequence,
                         packages=sorted(records,key=lambda r:(r["name"],formats.version(r["version"])))))
    f=folder/"index.json"
    new_file(f,encoded(idx))
    return dict(index=str(f),publisher=idx["publisher"],sequence=sequence,packages=len(records),
                sha256=formats.sha(f))


def approve(folder, pin=None, public=None, fingerprint=None, *, previous=None):
    """Pin exact index bytes or check an independently pinned Ed25519 key (local dir or static HTTPS feed)."""
    remote = is_remote_url(folder)
    if remote:
        base_url = validate_feed_url(folder)
        data = fetch_remote_bytes(f"{base_url}/index.json", 2 * 1024**2)
        loc = base_url
    else:
        folder = Path(folder).absolute()
        plain(folder)
        data = readfile(folder / "index.json", 2 * 1024**2)
        loc = str(folder)
    import hashlib
    h = hashlib.sha256(data).hexdigest()
    if previous:
        need(not public and not fingerprint, "Changing an approved key is unsupported")
        if previous["trust"] == "ed25519":
            need(not pin, "A signed source cannot switch to digest mode")
            public = Path(previous["public"])
            fingerprint = previous["fingerprint"]
        else:
            need(pin, "Pin the new index with --sha256")
    if pin is not None:
        need(public is None and fingerprint is None and digest(pin) == h, "Use one correct catalog pin")
        record = dict(trust="sha256")
    else:
        need(public is not None and fingerprint, "Provide --sha256 or --public with --fingerprint")
        from . import signing
        public = Path(public).absolute()
        sig = (
            fetch_remote_bytes(f"{loc}/index.json.sig", 64)
            if remote
            else readfile(folder / "index.json.sig", 64)
        )
        plain(public)
        need(signing.verify(data, sig, public) == digest(fingerprint), "Publisher key differs from pin")
        record = dict(trust="ed25519", public=str(public), fingerprint=fingerprint,
                      signature=base64.b64encode(sig).decode("ascii"))
    idx = valid_index(decode(data))
    need(data == encoded(idx), "Use the canonical compact index encoding")
    if previous:
        need(previous["index"]["publisher"] == idx["publisher"], "Publisher changed")
        need(idx["sequence"] > previous["index"]["sequence"], "Catalog sequence must advance")
    history = dict(previous["history"]) if previous else {}
    for r in idx["packages"]:
        key = r["name"] + "@" + r["version"]
        need(history.setdefault(key, r["manifest_sha256"]) == r["manifest_sha256"],
             f"Release contents changed for {key}. Issue a new version.")
    return dict(**record, dir=loc, sha256=h, index=idx, history=history)


def check_source(pub, rec):
    import hashlib
    idx=valid_index(rec["index"])
    need(pub==idx["publisher"] and hashlib.sha256(encoded(idx)).hexdigest()==digest(rec["sha256"]),
         "Stored index binding changed")
    if rec["trust"]=="ed25519":
        from . import signing
        need(signing.verify(encoded(idx),base64.b64decode(rec["signature"],validate=True),
                            Path(rec["public"]))==digest(rec["fingerprint"]), "Stored signature mismatch")
    else:
        need(rec["trust"]=="sha256","Unknown source type")
    return idx
