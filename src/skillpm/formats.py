"""Offline Open Skill Cartridge 0.2/0.3 builder and 0.1/0.2/0.3 verifier.

Adapted from Kung-Fu-01/kit/store.py. All cartridge members are inert data.
OSC v0.3 adds optional inert declarative `probes/probe_spec.json` and
`probes/falsification_receipt.json` payloads (zero executable code inside archives).
"""
from __future__ import annotations

import hashlib
import json
import ntpath
import re
import shutil
import stat
import struct
import tempfile
import zipfile
import zlib
from functools import wraps
from pathlib import Path, PureWindowsPath


CONTRACTS = ("any", "script_block", "json_array", "json_object", "boxed_math", "freeform")
CARDS = "cards/api_cards.jsonl"
PROBE_SPEC = "probes/probe_spec.json"
FALSIFICATION_RECEIPT = "probes/falsification_receipt.json"
TIMING_CONTRACTS = ("post_focal_verified", "static_snapshot_only", "unverified")
FALSIFICATION_STATUSES = ("certified_bounded", "falsified", "abstained")
MAX_FILES = 256
MAX_BYTES = 512 << 20
MAX_ARCHIVE = MAX_BYTES + (4 << 20)
MAX_JSON = 1 << 20
MAX_CARDS = 100_000
FORMAT_SUFFIX = {"bmind_158": ".bmind", "safetensors": ".safetensors"}

_HEADER = {"spec_version", "publisher", "name", "version", "sdk_target", "domain", "license"}
_OPTIONAL = {
    "capabilities", "router_prototypes", "reflex_entries", "created_at",
    "dependencies", "probe_spec_path", "probe_spec_sha256",
    "falsification_receipt_path", "falsification_receipt_sha256",
}
_COMPUTED = {"cards_path", "cards_count", "cards_sha256", "mode", "needs_reflex"}
_REFLEX = {"name", "base_model_id", "base_revision", "output_contract", "format", "path",
           "default_lora_scale", "rank", "gain_mode"}
_CARD = {"id", "domain", "kind", "title", "content"}
_META = {"symbols", "source_file", "line_start", "line_end", "tags"}
_PROBE_REQ = {"schema", "runner_id", "target_binary", "tested_sdk_target", "expected_invariants"}
_PROBE_OPT = {"timing_contract", "parameters", "depends_on", "known_blind_spots", "notes"}
_FALSIF_REQ = {"schema", "runner_id", "status", "tested_sdk_target"}
_FALSIF_OPT = {"build_hash", "os", "sperner_masks", "known_blind_spots",
               "minimal_counterexamples", "recommended_boundary_rules", "elapsed_seconds"}


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _errors(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error,
                EOFError, RecursionError, RuntimeError, OverflowError) as exc:
            raise ValueError(f"{fn.__name__} failed: {exc}") from exc
    return call


def _reserved(s):
    return ntpath.isreserved(s) if hasattr(ntpath, "isreserved") else PureWindowsPath(s).is_reserved()


def slug(s: str) -> str:
    _require(isinstance(s, str) and re.fullmatch("[a-z][a-z0-9_-]{0,47}", s)
             and not _reserved(s), f"Invalid or reserved slug: {s!r}")
    return s


def version(s: str) -> tuple[int, int, int]:
    part = "(?:0|[1-9][0-9]{0,8})"
    _require(isinstance(s, str) and re.fullmatch(rf"{part}\.{part}\.{part}", s),
             f"Invalid version: {s!r}")
    return tuple(map(int, s.split(".")))


@_errors
def sha(path: Path) -> str:
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _json(data):
    def unique(items):
        obj = dict(items)
        _require(len(items) == len(obj), "Duplicate JSON key")
        return obj
    _require(len(data) <= MAX_JSON, "Oversized JSON object")
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    _require(isinstance(obj, dict), "Expected a JSON object")
    _canon(obj)  # Reject non-finite floats and lone UTF-16 surrogates, including in extensions.
    return obj


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"), sort_keys=True).encode("utf-8")


def _text(s):
    return isinstance(s, str) and bool(s.strip())


def _strings(items):
    return isinstance(items, list) and all(_text(s) for s in items)


def _fields(obj, required, options):
    _require(isinstance(obj, dict), "Expected object")
    missing = required - obj.keys()
    unknown = [k for k in obj.keys() - required - options
               if not re.fullmatch(r"x_[a-zA-Z0-9_.-]+", k)]
    _require(not missing and not unknown,
             f"Missing fields {sorted(missing)} or unsupported fields {sorted(unknown)}")


def _path(value):
    _require(isinstance(value, str) and len(value) <= 240, "Missing or invalid path")
    for part in value.split("/"):
        _require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", part)
                 and not part.endswith(".") and not _reserved(part),
                 f"Invalid path component in {value!r}")
    return value


def _plain(path):
    meta = path.lstat()
    _require((stat.S_ISREG(meta.st_mode) or stat.S_ISDIR(meta.st_mode)) and
             not getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
             f"Expected a regular file or directory, no links: {path}")
    return meta


def _inventory(root):
    _plain(root)
    _require(root.is_dir(), "Expected a cartridge directory")
    names, files, total = set(), set(), 0

    def walk(folder):
        nonlocal total
        for p in folder.iterdir():
            meta = _plain(p)
            rel = _path(p.relative_to(root).as_posix())
            _require(rel.lower() not in names and len(names) < MAX_FILES,
                     f"Case collision or too many members: {rel}")
            names.add(rel.lower())
            if stat.S_ISDIR(meta.st_mode):
                _require(rel in {"cards", "reflex", "probes"}, f"Undeclared directory: {rel}")
                walk(p)
            else:
                files.add(rel)
                total += meta.st_size
                _require(total <= MAX_BYTES, "Cartridge exceeds size limit")
    walk(root)
    return files


def _read(root, name, files):
    _require(name in files, f"Missing root {name}")
    files.remove(name)
    with (root / name).open("rb") as stream:
        return _json(stream.read(MAX_JSON + 1))


def _cards(path, m, output=None):
    legacy = m["spec_version"] == "0.1"
    seen = set()
    with path.open("rb") as stream:
        while line := stream.readline(MAX_JSON + 1):
            _require(len(line) <= MAX_JSON, "Oversized JSONL row")
            if legacy and not line.strip():
                continue
            row = _json(line)
            if output is not None:
                row.setdefault("domain", m["domain"])
                row.setdefault("tags", [])
                row.setdefault("symbols", [])
                row.setdefault("source_file", "")
            if not legacy:
                _fields(row, _CARD if output is not None else _CARD | {"sha256"}, _META)
            _require(all(_text(row.get(k)) for k in _CARD), "Malformed card")
            fields = {k: row[k] if k == "content" else row[k].strip() for k in _CARD}
            cid = fields["id"]
            _require(cid not in seen and row["domain"] == m["domain"],
                     f"Duplicate card or mismatched domain: {cid}")
            seen.add(cid)
            _require(len(seen) <= MAX_CARDS, "Too many cards")
            symbols, source = row.get("symbols", []), row.get("source_file", "")
            _require(isinstance(source, str) and _strings(symbols) and
                     _strings(row.get("tags", [])), "Invalid card metadata")
            start = row.get("line_start", 1)
            end = row.get("line_end", start)
            _require(type(start) is type(end) is int and 1 <= start <= end, "Invalid line range")
            fields.update(symbols=[s.strip() for s in symbols], source_file=source.replace("\\", "/"))
            digest = hashlib.sha256(_canon(fields)).hexdigest()
            if output is not None:
                row.update(fields, sha256=digest)
                output.write(_canon(row) + b"\n")
                _require(output.tell() <= MAX_BYTES, "Cards exceed size limit")
            else:
                _require(digest == row.get("sha256"), f"Card hash mismatch: {cid}")
    _require(seen, "Empty card set")
    return len(seen)


def _validate_probe_spec(obj: dict) -> dict:
    _fields(obj, _PROBE_REQ, _PROBE_OPT)
    _require(obj.get("schema") == "osc-probe-1", "Expected probe_spec schema 'osc-probe-1'")
    rid = obj.get("runner_id")
    _require(isinstance(rid, str) and re.fullmatch(r"[a-z][a-z0-9_.-]{1,95}", rid),
             f"Invalid probe runner_id: {rid!r}")
    _require(_text(obj.get("target_binary")) and _text(obj.get("tested_sdk_target")),
             "Missing target_binary or tested_sdk_target in probe_spec")
    invs = obj.get("expected_invariants")
    _require(isinstance(invs, list) and len(invs) >= 1, "expected_invariants must be a non-empty list")
    for inv in invs:
        _require(isinstance(inv, dict) and _text(inv.get("id")) and _text(inv.get("rule")),
                 "Each expected_invariant requires non-empty id and rule")
    if "timing_contract" in obj:
        _require(obj["timing_contract"] in TIMING_CONTRACTS, "Invalid timing_contract")
    if "parameters" in obj:
        _require(isinstance(obj["parameters"], dict), "probe_spec parameters must be a JSON object")
    if "depends_on" in obj:
        deps = obj["depends_on"]
        _require(isinstance(deps, list), "depends_on must be a list")
        for dep in deps:
            _require(isinstance(dep, dict) and (_text(dep.get("card_id")) or _text(dep.get("package_id"))),
                     "Each depends_on entry requires card_id or package_id")
    if "known_blind_spots" in obj:
        bs = obj["known_blind_spots"]
        _require(isinstance(bs, list) and all(isinstance(x, dict) for x in bs),
                 "known_blind_spots must be a list of JSON objects")
    if "notes" in obj:
        _require(isinstance(obj["notes"], str), "notes must be a string")
    return obj


def _validate_falsification_receipt(obj: dict) -> dict:
    _fields(obj, _FALSIF_REQ, _FALSIF_OPT)
    _require(obj.get("schema") == "osc-falsification-1",
             "Expected falsification_receipt schema 'osc-falsification-1'")
    rid = obj.get("runner_id")
    _require(isinstance(rid, str) and re.fullmatch(r"[a-z][a-z0-9_.-]{1,95}", rid),
             f"Invalid falsification runner_id: {rid!r}")
    _require(obj.get("status") in FALSIFICATION_STATUSES, "Invalid falsification status")
    _require(_text(obj.get("tested_sdk_target")), "Missing tested_sdk_target")
    return obj


def _metadata(m, source=False):
    spec_ver = m.get("spec_version")
    legacy = spec_ver == "0.1"
    is_v03 = spec_ver == "0.3"
    _require(spec_ver in ("0.2", "0.3") or (legacy and not source),
             "Expected spec_version 0.2, 0.3, or packaged 0.1")
    if not legacy:
        _fields(m, _HEADER if source else _HEADER | _COMPUTED | {"reflex_entries"}, _OPTIONAL)
        _require(slug(m["publisher"]) != "legacy", "Reserved publisher: legacy")
        _require(_text(m["license"]), "License required")
        if not is_v03:
            for k in ("probe_spec_path", "probe_spec_sha256",
                      "falsification_receipt_path", "falsification_receipt_sha256", "dependencies"):
                _require(k not in m, f"Field {k} requires spec_version 0.3")
        elif source:
            for k in ("probe_spec_path", "probe_spec_sha256",
                      "falsification_receipt_path", "falsification_receipt_sha256"):
                _require(k not in m, f"Computed field {k} must not appear in source cartridge.json")
        if "dependencies" in m:
            deps = m["dependencies"]
            _require(isinstance(deps, list) and all(isinstance(d, dict) and _text(d.get("id")) for d in deps),
                     "Invalid dependencies list")
    slug(m.get("name"))
    version(m.get("version"))
    _require(_text(m.get("sdk_target")) and "/" not in _path(m.get("domain")),
             "Missing SDK target or invalid domain")
    for key in ("router_prototypes", "capabilities"):
        _require(_strings(m.get(key, [])), f"Invalid {key}")
    if "created_at" in m:
        _require(_text(m["created_at"]), "Invalid created_at")
    entries = m.get("reflex_entries", [])
    _require(isinstance(entries, list), "Expected a reflex_entries list")
    if not source:
        _require(m.get("mode") == ("cards_plus_reflex" if entries else "cards_only")
                 and m.get("needs_reflex", bool(entries)) is bool(entries),
                 "Mode or needs_reflex disagrees with entries")
        _require(m.get("cards_path") == CARDS, "Unexpected cards_path")
    names = set()
    for r in entries:
        _require(isinstance(r, dict), "Invalid reflex")
        if not legacy:
            _fields(r, _REFLEX if source else _REFLEX | {"size_bytes", "sha256"}, {"gate_summary"})
            for key in ("base_revision", "base_model_id"):
                value = r[key]
                _require(_text(value) and value.strip() == value and "*" not in value
                         and value.lower() not in ("unknown", "any", "?"), f"Exact {key} required")
        name = _path(r.get("name"))
        _require("/" not in name and name.lower() not in names, "Invalid or duplicate reflex name")
        names.add(name.lower())
        _require(_text(r.get("base_model_id")) and r.get("output_contract", "any") in CONTRACTS,
                 "Invalid model or output contract")
        rel = _path(r.get("path"))
        fmt = r.get("format")
        _require(isinstance(fmt, str) and fmt in FORMAT_SUFFIX and rel.startswith("reflex/")
                 and rel.count("/") == 1 and rel.endswith(FORMAT_SUFFIX[fmt]),
                 f"Unknown reflex format or path: {rel}")
        rank, scale = r.get("rank"), r.get("default_lora_scale")
        _require(type(rank) is int and 1 <= rank <= 4096 and _text(r.get("gain_mode"))
                 and type(scale) in (float, int) and 0 <= scale <= 4
                 and isinstance(r.get("gate_summary", {}), dict), "Bad rank, gain, scale or summary")
    return entries


@_errors
def verify(root: Path) -> dict:
    """Check a closed, fully hashed bundle before consuming cards or reflex metadata."""
    root = Path(root)
    files = _inventory(root)
    m = _read(root, "manifest.json", files)
    entries = _metadata(m)

    def checked(rel, expected):
        _require(_path(rel) in files, f"Missing or reused payload: {rel}")
        files.remove(rel)
        p = root / rel
        _require(sha(p) == expected, f"Payload hash mismatch: {rel}")
        return p

    cards = checked(CARDS, m.get("cards_sha256"))
    _require(type(m.get("cards_count")) is int and _cards(cards, m) == m["cards_count"],
             "Card count mismatch")
    if m["spec_version"] == "0.1":
        _require(m.get("verifier_entrypoint") == "gate.py", "Unexpected legacy verifier path")
        checked("gate.py", m.get("verifier_sha256"))
    for r in entries:
        p = checked(r["path"], r.get("sha256"))
        _require(type(r.get("size_bytes")) is int and 0 < p.stat().st_size == r["size_bytes"],
                 "Reflex size mismatch")
    if m.get("spec_version") == "0.3":
        if "probe_spec_path" in m or "probe_spec_sha256" in m:
            _require(m.get("probe_spec_path") == PROBE_SPEC, "Unexpected probe_spec_path")
            p_probe = checked(PROBE_SPEC, m.get("probe_spec_sha256"))
            _validate_probe_spec(_json(p_probe.read_bytes()))
        if "falsification_receipt_path" in m or "falsification_receipt_sha256" in m:
            _require(m.get("falsification_receipt_path") == FALSIFICATION_RECEIPT,
                     "Unexpected falsification_receipt_path")
            p_rec = checked(FALSIFICATION_RECEIPT, m.get("falsification_receipt_sha256"))
            _validate_falsification_receipt(_json(p_rec.read_bytes()))
    _require(not files, f"Undeclared payloads: {sorted(files)}")
    return m


def _zip_bounds(src):
    # ZipFile materializes metadata for all members before infolist() is available.
    # Bound that allocation using the standard end-of-central-directory record.
    size = src.stat().st_size
    _require(size <= MAX_ARCHIVE, "Archive exceeds input size limit")
    with src.open("rb") as f:
        f.seek(max(0, size - 65557))
        tail = f.read()
    idx = tail.rfind(b"PK\x05\x06")
    _require(idx >= 0 and idx + 22 <= len(tail), "Missing ZIP directory record")
    disk, start, local, count, length, offset, comment = struct.unpack_from("<4H2IH", tail, idx + 4)
    _require(disk == start == 0 and local == count <= MAX_FILES and length <= 1 << 20
             and idx + 22 + comment == len(tail) and offset + length + 22 + comment == size,
             "Unsupported multipart, prefixed, oversized or ZIP64 archive")


def _unzip(src, dest):
    _zip_bounds(src)
    with zipfile.ZipFile(src) as z:
        entries = z.infolist()
        _require(len(entries) <= MAX_FILES and sum(e.file_size for e in entries) <= MAX_BYTES,
                 "Archive exceeds size limits")
        seen, spellings = set(), {}
        for e in entries:
            # ZipInfo.filename normalizes raw backslashes on Windows and truncates at NUL.
            rel = _path(e.orig_filename.removesuffix("/") if e.is_dir() else e.orig_filename)
            _require(rel.lower() not in seen, f"Duplicate ZIP entry: {rel}")
            seen.add(rel.lower())
            for prefix in (rel, rel.partition("/")[0]):
                _require(spellings.setdefault(prefix.lower(), prefix) == prefix, "ZIP case collision")
            kind = stat.S_IFMT(e.external_attr >> 16)
            _require(kind in (0, stat.S_IFDIR if e.is_dir() else stat.S_IFREG)
                     and not e.flag_bits & 1 and not e.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT
                     and e.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                     "Unsupported ZIP member type, encryption or compression")
            p = dest / rel
            if e.is_dir():
                _require(e.file_size == 0 and rel in ("cards", "reflex", "probes"), "Invalid directory")
                with z.open(e) as directory:
                    _require(not directory.read(1), "Directory entry contains data")
                p.mkdir(exist_ok=True)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            with z.open(e) as reader, p.open("xb") as writer:
                shutil.copyfileobj(reader, writer)
                _require(writer.tell() == e.file_size, "Truncated ZIP member")


def _outside(source, dest):
    _require(not dest.resolve().is_relative_to(source.resolve()), "Destination inside source")


@_errors
def unpack(source: Path, dest: Path) -> dict:
    """Validate and extract into a new or empty directory, keeping failed reads private."""
    source, dest = Path(source), Path(dest)
    _plain(source)
    _outside(source, dest)
    if dest.exists() or dest.is_symlink():
        _plain(dest)
        _require(dest.is_dir() and not any(dest.iterdir()), "Destination must be empty")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        root = Path(temp)
        if source.is_dir():
            for rel in _inventory(source):
                (root / rel).parent.mkdir(exist_ok=True)
                shutil.copyfile(source / rel, root / rel)
        else:
            _unzip(source, root)
        manifest = verify(root)
        dest.mkdir(exist_ok=True)
        for file in root.iterdir():
            file.rename(dest / file.name)
        return manifest


@_errors
def pack(source: Path, dest: Path) -> str:
    """Produce a byte-stable, stored ZIP of a previously built directory."""
    source, dest = Path(source), Path(dest)
    _outside(source, dest)
    verify(source)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as raw:
        try:
            with zipfile.ZipFile(raw, "w") as archive:
                for name in sorted(_inventory(source)):
                    info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                    info.create_system = 3
                    info.external_attr = (stat.S_IFREG | 0o644) << 16
                    with (source / name).open("rb") as data, archive.open(info, "w") as sink:
                        shutil.copyfileobj(data, sink)
        except BaseException:
            raw.close()
            dest.unlink(missing_ok=True)
            raise
    return sha(dest)


@_errors
def build(source: Path, dest: Path) -> str:
    """Compile vendor inputs into a deterministic 0.2 release ZIP."""
    source, dest = Path(source), Path(dest)
    _outside(source, dest)
    files = _inventory(source)
    m = _read(source, "cartridge.json", files)
    entries = _metadata(m, source=True)
    _require(CARDS in files, f"Missing {CARDS}")
    files.remove(CARDS)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "cards").mkdir()
        with (root / CARDS).open("xb") as out:
            count = _cards(source / CARDS, m, output=out)
        for entry in entries:
            rel = entry["path"]
            _require(rel in files, f"Missing or reused payload: {rel}")
            files.remove(rel)
            (root / "reflex").mkdir(exist_ok=True)
            shutil.copyfile(source / rel, root / rel)
            entry.update(sha256=sha(root / rel), size_bytes=(root / rel).stat().st_size)
        if m["spec_version"] == "0.3":
            if PROBE_SPEC in files:
                files.remove(PROBE_SPEC)
                probe_obj = _validate_probe_spec(_json((source / PROBE_SPEC).read_bytes()))
                (root / "probes").mkdir(exist_ok=True)
                (root / PROBE_SPEC).write_bytes(_canon(probe_obj) + b"\n")
                m.update(probe_spec_path=PROBE_SPEC, probe_spec_sha256=sha(root / PROBE_SPEC))
            if FALSIFICATION_RECEIPT in files:
                files.remove(FALSIFICATION_RECEIPT)
                rec_obj = _validate_falsification_receipt(_json((source / FALSIFICATION_RECEIPT).read_bytes()))
                (root / "probes").mkdir(exist_ok=True)
                (root / FALSIFICATION_RECEIPT).write_bytes(_canon(rec_obj) + b"\n")
                m.update(falsification_receipt_path=FALSIFICATION_RECEIPT,
                         falsification_receipt_sha256=sha(root / FALSIFICATION_RECEIPT))
        _require(not files, f"Undeclared payloads: {sorted(files)}")
        m.update(cards_path=CARDS, cards_count=count, cards_sha256=sha(root / CARDS),
                 mode="cards_plus_reflex" if entries else "cards_only",
                 needs_reflex=bool(entries), reflex_entries=entries)
        (root / "manifest.json").write_bytes(_canon(m) + b"\n")
        return pack(root, dest)
