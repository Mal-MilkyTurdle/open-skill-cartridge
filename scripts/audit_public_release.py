#!/usr/bin/env python3
"""Zero-dependency pre-publish hygiene & Markdown link auditor for Open Skill Cartridge."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
SELF_REL = "scripts/audit_public_release.py"
MAX_GITHUB_FILE_MB = 49.0

TEXT_SUFFIXES = {
    ".py", ".md", ".json", ".jsonl", ".ps1", ".sh", ".toml", ".cff", ".yml", ".yaml", ".txt",
}

SENSITIVE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("PRIVATE_KEY_HEADER", re.compile(r"-----BEGIN (?:OPENSSH|RSA|EC|DSA) PRIVATE KEY-----")),
    ("HF_TOKEN", re.compile(r"\bhf_[A-Za-z0-9]{20,}\b")),
    ("OPENAI_KEY", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("GPU_UUID", re.compile(r"GPU-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")),
    ("LOCAL_FILE_URI", re.compile(r"file:///")),
    (
        "HARDCODED_PERSONAL_PATH",
        re.compile(
            r"(?:[FC]:\\\\?Personal(?:%20|\s)Repo|Personal%20Repo|C:\\\\?temp|F:\\\\?AI-Caches|"
            r"[FC]:/Personal(?:%20|\s)Repo|C:/temp|F:/AI-Caches|Users\\\\me|Users/me)",
            re.IGNORECASE,
        ),
    ),
    ("UTF8_MOJIBAKE", re.compile("(?:\u00c2\u00b7|\u00e2\u02c6\u2019|\u00e2\u20ac\u201c|\u00e2\u20ac\u201d)")),
]

MARKDOWN_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def _git_eligible_files() -> list[Path]:
    proc = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    out: list[Path] = []
    for line in proc.stdout.splitlines():
        rel = line.strip()
        if not rel or rel.replace("\\", "/") == SELF_REL:
            continue
        p = REPO_ROOT / rel
        if p.is_file():
            out.append(p)
    return out


def run_audit() -> dict[str, object]:
    files = _git_eligible_files()
    eligible_set = {p.relative_to(REPO_ROOT).as_posix() for p in files}
    eligible_set.add(SELF_REL)
    eligible_dirs: set[str] = set()
    for rel in eligible_set:
        parts = rel.split("/")
        for idx in range(1, len(parts)):
            eligible_dirs.add("/".join(parts[:idx]))

    leaks: list[str] = []
    oversized: list[str] = []
    broken_links: list[str] = []
    scanned = 0
    max_mb = 0.0

    for p in files:
        rel = p.relative_to(REPO_ROOT).as_posix()
        # Exempt public test vectors under spec/
        if rel.startswith("spec/vectors/"):
            continue
        mb = p.stat().st_size / (1024 * 1024)
        if mb > max_mb:
            max_mb = mb
        if mb > MAX_GITHUB_FILE_MB:
            oversized.append(f"{rel} ({mb:.2f} MB > {MAX_GITHUB_FILE_MB:.1f} MB)")

        if p.suffix.lower() not in TEXT_SUFFIXES or p.stat().st_size > 2_500_000:
            continue
        scanned += 1
        txt = p.read_text(encoding="utf-8", errors="replace")

        for label, pat in SENSITIVE_PATTERNS:
            if pat.search(txt):
                leaks.append(f"{label} matched in {rel}")

        if p.suffix.lower() == ".md":
            txt_nc = re.sub(r"```.*?```", "", txt, flags=re.S)
            for m in MARKDOWN_LINK_RE.finditer(txt_nc):
                raw_link = m.group(1).strip().split("#")[0].strip()
                if not raw_link or raw_link.startswith(("http://", "https://", "mailto:")):
                    continue
                targ = (p.parent / raw_link).resolve()
                if not targ.exists():
                    broken_links.append(f"Broken link in {rel} -> {raw_link}")
                else:
                    try:
                        rel_t = targ.relative_to(REPO_ROOT).as_posix()
                    except ValueError:
                        broken_links.append(f"Escaping link in {rel} -> {raw_link}")
                        continue
                    if targ.is_file() and rel_t not in eligible_set:
                        broken_links.append(f"Gitignored link target in {rel} -> {raw_link}")
                    elif targ.is_dir() and rel_t not in eligible_dirs:
                        broken_links.append(f"Gitignored dir target in {rel} -> {raw_link}")

    errors = oversized + leaks + broken_links
    return {
        "ok": len(errors) == 0,
        "git_eligible_files_scanned": scanned,
        "max_git_eligible_file_mb": round(max_mb, 3),
        "oversized_files": len(oversized),
        "broken_or_gitignored_links": len(broken_links),
        "leaks_found": len(leaks),
        "errors": errors,
    }


def main() -> None:
    res = run_audit()
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
