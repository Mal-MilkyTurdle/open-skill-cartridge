"""Symbol-aware, CPU-only API Memory Card Auto-Compiler for Open Skill Cartridge (OSC v0.2).

Converts any local codebase or SDK directory into an OSC v0.2 vendor source
(`cartridge.json` + `cards/api_cards.jsonl`) ready for `skillpm build`:
  - Python (`.py`): AST-based extraction of classes, method/function signatures,
    `argparse` CLI flags + defaults, module docstrings, and top-level constants.
  - C# (`.cs`): Brace- and attribute-aware extraction of classes/structs/interfaces,
    `[Signal]` delegates, `[Export]` fields/properties, method signatures, and Godot 4 APIs.
  - Markdown (`.md`): Heading-scoped section cards that keep Markdown tables and
    fenced code blocks 100% intact (never slicing mid-table or mid-code-block).
"""
from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
from typing import Any

from . import formats

DEFAULT_SKIP_DIRS: frozenset[str] = frozenset({
    ".git", ".hg", ".svn", ".venv", "venv", "env", "node_modules",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "bin", "obj", "build", "dist", "target", ".godot", ".import",
    "runs", "outputs", "cache", ".idea", ".vscode",
})


def _slug(text: str, max_len: int = 48) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return (s[:max_len].rstrip("_") or "item")


def _unique_id(base: str, used: set[str]) -> str:
    cand = base
    n = 2
    while cand in used:
        cand = f"{base}_{n}"
        n += 1
    used.add(cand)
    return cand


def _dedupe_keep_order(items: list[str], limit: int = 32) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        s = it.strip()
        if not s:
            continue
        k = s.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(s)
        if len(out) >= limit:
            break
    return out


def _safe_unparse(node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _first_doc_line(doc: str | None, max_chars: int = 220) -> str:
    if not doc:
        return ""
    lines = [ln.strip() for ln in doc.strip().splitlines() if ln.strip()]
    if not lines:
        return ""
    text = " ".join(lines[:3])
    return text[:max_chars] + ("..." if len(text) > max_chars else "")


def _card(
    *,
    cid: str,
    domain: str,
    kind: str,
    title: str,
    content: str,
    symbols: list[str],
    source_file: str,
    line_start: int,
    line_end: int,
    tags: list[str],
) -> dict[str, Any]:
    start = max(1, int(line_start))
    end = max(start, int(line_end))
    return {
        "id": cid,
        "domain": domain,
        "kind": kind,
        "title": title,
        "content": content,
        "symbols": symbols,
        "source_file": source_file.replace("\\", "/"),
        "line_start": start,
        "line_end": end,
        "tags": tags,
    }


def _format_py_args(args: ast.arguments) -> str:
    parts: list[str] = []
    pos_args = list(args.posonlyargs) + list(args.args)
    defaults = [None] * (len(pos_args) - len(args.defaults)) + list(args.defaults)
    for a, d in zip(pos_args, defaults):
        s = a.arg
        if a.annotation is not None:
            s += f": {_safe_unparse(a.annotation)}"
        if d is not None:
            dv = _safe_unparse(d)
            if len(dv) > 40:
                dv = dv[:37] + "..."
            s += f" = {dv}"
        parts.append(s)
    if args.vararg is not None:
        va = f"*{args.vararg.arg}"
        if args.vararg.annotation is not None:
            va += f": {_safe_unparse(args.vararg.annotation)}"
        parts.append(va)
    elif args.kwonlyargs:
        parts.append("*")
    for a, d in zip(args.kwonlyargs, args.kw_defaults):
        s = a.arg
        if a.annotation is not None:
            s += f": {_safe_unparse(a.annotation)}"
        if d is not None:
            dv = _safe_unparse(d)
            if len(dv) > 40:
                dv = dv[:37] + "..."
            s += f" = {dv}"
        parts.append(s)
    if args.kwarg is not None:
        ka = f"**{args.kwarg.arg}"
        if args.kwarg.annotation is not None:
            ka += f": {_safe_unparse(args.kwarg.annotation)}"
        parts.append(ka)
    return ", ".join(parts)


def _format_py_sig(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    sig = f"{prefix}{node.name}({_format_py_args(node.args)})"
    if node.returns is not None:
        sig += f" -> {_safe_unparse(node.returns)}"
    return sig


def _extract_argparse_flags(tree: ast.AST) -> tuple[list[dict[str, Any]], int, int]:
    flags: list[dict[str, Any]] = []
    min_ln = 10**9
    max_ln = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
            names = [
                a.value
                for a in node.args
                if isinstance(a, ast.Constant) and isinstance(a.value, str)
            ]
            if not names:
                continue
            kw_map: dict[str, str] = {}
            for kw in node.keywords:
                if kw.arg in ("default", "type", "choices", "help", "action", "required"):
                    if isinstance(kw.value, ast.Constant):
                        kw_map[kw.arg] = repr(kw.value.value)
                    else:
                        kw_map[kw.arg] = _safe_unparse(kw.value)
            ln_s = int(getattr(node, "lineno", 1))
            ln_e = int(getattr(node, "end_lineno", ln_s))
            min_ln = min(min_ln, ln_s)
            max_ln = max(max_ln, ln_e)
            flags.append({"names": names, "lineno": ln_s, **kw_map})
    flags.sort(key=lambda f: f["lineno"])
    return flags, (min_ln if flags else 1), (max_ln if flags else 1)


def compile_python_file(path: Path, rel_path: str, domain: str, used_ids: set[str]) -> list[dict[str, Any]]:
    """AST-based extraction of Python module constants, CLI argparse flags, classes, and functions."""
    src = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(src, filename=rel_path)
    except SyntaxError:
        return []

    cards: list[dict[str, Any]] = []
    stem = _slug(path.stem, 28)
    rel_norm = rel_path.replace("\\", "/")
    fname = path.name

    cli_flags, cli_start, cli_end = _extract_argparse_flags(tree)
    if cli_flags:
        lines = [f"CLI flags for `{rel_norm}` ({fname}):"]
        example_parts = [f"python {rel_norm}"]
        syms = [fname, rel_norm]
        for fl in cli_flags:
            flag_str = ", ".join(fl["names"])
            primary = fl["names"][-1]
            meta = []
            if "default" in fl:
                meta.append(f"default={fl['default']}")
                raw_def = fl["default"].strip("'\"")
                if primary.startswith("--") and raw_def not in ("None", "False", "True"):
                    example_parts.append(f"{primary} {raw_def}")
                    syms.append(f"{primary} {raw_def}")
            for k in ("type", "choices", "action", "help"):
                if k in fl:
                    meta.append(f"{k}={fl[k]}")
            lines.append(f"- `{flag_str}` ({', '.join(meta)})" if meta else f"- `{flag_str}`")
            syms.extend(fl["names"])
        lines.append(f"Default invocation: `{' '.join(example_parts)}`")
        cards.append(_card(
            cid=_unique_id(f"py_cli_{stem}", used_ids),
            domain=domain,
            kind="cli_flags",
            title=f"CLI Flags & Defaults: {fname}",
            content="\n".join(lines),
            symbols=_dedupe_keep_order(syms, limit=40),
            source_file=rel_norm,
            line_start=cli_start,
            line_end=cli_end,
            tags=["python", "cli", "argparse"],
        ))

    mod_doc = _first_doc_line(ast.get_docstring(tree), max_chars=320)
    constants: list[tuple[str, str, int]] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id.isupper() and not tgt.id.startswith("_"):
                    val = _safe_unparse(node.value)
                    if len(val) > 120:
                        val = val[:117] + "..."
                    constants.append((tgt.id, val, int(node.lineno)))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            nm = node.target.id
            if nm.isupper() and not nm.startswith("_"):
                val = _safe_unparse(node.value) if node.value is not None else _safe_unparse(node.annotation)
                if len(val) > 120:
                    val = val[:117] + "..."
                constants.append((nm, val, int(node.lineno)))

    if mod_doc or constants:
        mlines = [f"Module `{rel_norm}`"]
        if mod_doc:
            mlines.append(f"Summary: {mod_doc}")
        if constants:
            mlines.append("Constants:")
            for k, v, _ in constants[:20]:
                mlines.append(f"- `{k}` = `{v}`")
        cards.append(_card(
            cid=_unique_id(f"py_mod_{stem}", used_ids),
            domain=domain,
            kind="python_module",
            title=f"Python Module: {rel_norm}",
            content="\n".join(mlines),
            symbols=_dedupe_keep_order([fname, path.stem] + [k for k, _, _ in constants], limit=32),
            source_file=rel_norm,
            line_start=1,
            line_end=max([1] + [ln for _, _, ln in constants]),
            tags=["python", "module"],
        ))

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bases = [_safe_unparse(b) for b in node.bases]
            hdr = f"class {node.name}({', '.join(bases)})" if bases else f"class {node.name}"
            cdoc = _first_doc_line(ast.get_docstring(node), max_chars=240)
            clines = [f"`{hdr}` in `{rel_norm}`"]
            if cdoc:
                clines.append(f"Doc: {cdoc}")
            syms = [node.name, f"{path.stem}.{node.name}", fname]
            methods: list[str] = []
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if item.name.startswith("__") and item.name not in ("__init__", "__call__"):
                        continue
                    sig = _format_py_sig(item)
                    mdoc = _first_doc_line(ast.get_docstring(item), max_chars=120)
                    methods.append(f"- `{sig}`" + (f" — {mdoc}" if mdoc else ""))
                    if not item.name.startswith("_") or item.name == "__init__":
                        syms.append(f"{node.name}.{item.name}")
                        syms.append(item.name)
            if methods:
                clines.append("Methods:")
                clines.extend(methods[:24])
            cards.append(_card(
                cid=_unique_id(f"py_cls_{stem}_{_slug(node.name, 24)}", used_ids),
                domain=domain,
                kind="python_class",
                title=f"Python Class: {node.name} ({fname})",
                content="\n".join(clines),
                symbols=_dedupe_keep_order(syms, limit=36),
                source_file=rel_norm,
                line_start=int(node.lineno),
                line_end=int(getattr(node, "end_lineno", node.lineno)),
                tags=["python", "class"],
            ))

    top_funcs = [
        n
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("_")
    ]
    if top_funcs:
        flines = [f"Public functions in `{rel_norm}`:"]
        syms = [fname, path.stem]
        for fn in top_funcs[:30]:
            sig = _format_py_sig(fn)
            fdoc = _first_doc_line(ast.get_docstring(fn), max_chars=160)
            flines.append(f"- `{sig}`" + (f" — {fdoc}" if fdoc else ""))
            syms.append(fn.name)
        cards.append(_card(
            cid=_unique_id(f"py_fn_{stem}", used_ids),
            domain=domain,
            kind="python_function",
            title=f"Python Functions: {fname}",
            content="\n".join(flines),
            symbols=_dedupe_keep_order(syms, limit=40),
            source_file=rel_norm,
            line_start=int(top_funcs[0].lineno),
            line_end=int(getattr(top_funcs[-1], "end_lineno", top_funcs[-1].lineno)),
            tags=["python", "functions"],
        ))

    return cards


def _strip_cs_comments_keep_lines(src: str) -> str:
    out: list[str] = []
    i = 0
    n = len(src)
    in_str = in_verbatim = in_char = False
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if in_verbatim:
            out.append(ch)
            if ch == '"' and nxt == '"':
                out.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_verbatim = False
            i += 1
            continue
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if in_char:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == "'":
                in_char = False
            i += 1
            continue
        if ch == "/" and nxt == "/":
            while i < n and src[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n:
                if src[i] == "*" and (i + 1 < n and src[i + 1] == "/"):
                    out.append("  ")
                    i += 2
                    break
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            continue
        if ch == "@" and nxt == '"':
            in_verbatim = True
            out.append('@"')
            i += 2
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "'":
            in_char = True
            out.append(ch)
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


_CS_NS_RE = re.compile(r"^\s*namespace\s+([A-Za-z0-9_.]+)", re.MULTILINE)
_CS_TYPE_RE = re.compile(
    r"^\s*((?:public|internal|protected|private)\s+(?:(?:partial|sealed|static|abstract)\s+)*"
    r"(class|struct|interface|record)\s+([A-Za-z_][A-Za-z0-9_<>]*)(?:\s*:\s*([^\{\n]+))?)",
    re.MULTILINE,
)
_CS_SIGNAL_RE = re.compile(
    r"\[Signal[^\]]*\]\s*(?:public|internal|protected|private)?\s*delegate\s+([^;\n]+);",
    re.MULTILINE,
)
_CS_EXPORT_RE = re.compile(
    r"\[Export[^\]]*\]\s*(?:public|internal|protected|private)\s+([^;\n\{]+(?:=[^;\n]+)?)(?:;|\{)",
    re.MULTILINE,
)
_CS_METHOD_RE = re.compile(
    r"^\s*(public|protected)\s+((?:(?:static|virtual|override|async|sealed|new)\s+)*"
    r"[A-Za-z_][A-Za-z0-9_<>,.\[\]?]*\s+([A-Za-z_][A-Za-z0-9_]*)\s*\([^;\n\)]*\))",
    re.MULTILINE,
)
_CS_GODOT_CUES_RE = re.compile(
    r"\b(Node3D|Node2D|CharacterBody3D|RigidBody3D|Area3D|RayCast3D|MultiMeshInstance3D|"
    r"Control|CanvasLayer|MoveAndSlide|Transform3D|Vector3|Basis|Quaternion|EmitSignal|"
    r"GD\.Print|Callable\.From|Godot\.Collections|EditorScenePostImport|CSGCombiner3D)\b"
)


def _find_matching_brace(text: str, open_idx: int) -> int:
    depth = 0
    in_str = False
    for i in range(open_idx, len(text)):
        ch = text[i]
        if ch == '"' and (i == 0 or text[i - 1] != "\\"):
            in_str = not in_str
        if in_str:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(text) - 1


def compile_csharp_file(path: Path, rel_path: str, domain: str, used_ids: set[str]) -> list[dict[str, Any]]:
    """Brace- and attribute-aware C# extractor for classes, [Signal], [Export], methods, and Godot 4 APIs."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    clean = _strip_cs_comments_keep_lines(raw)
    rel_norm = rel_path.replace("\\", "/")
    fname = path.name
    stem = _slug(path.stem, 24)
    is_godot = "using Godot;" in clean

    ns_m = _CS_NS_RE.search(clean)
    namespace = ns_m.group(1) if ns_m else ""

    matches = list(_CS_TYPE_RE.finditer(clean))
    spans: list[tuple[int, int, re.Match[str]]] = []
    for m in matches:
        if any(s < m.start() < e for s, e, _ in spans):
            continue
        brace_open = clean.find("{", m.end())
        if brace_open == -1:
            continue
        brace_close = _find_matching_brace(clean, brace_open)
        spans.append((m.start(), brace_close, m))

    cards: list[dict[str, Any]] = []
    for start, end, m in spans:
        decl = " ".join(m.group(1).split())
        kind_kw = m.group(2)
        type_name = m.group(3)
        bases = (m.group(4) or "").strip()
        body = clean[m.end() : end + 1]
        line_start = clean.count("\n", 0, start) + 1
        line_end = clean.count("\n", 0, end) + 1

        signals = [" ".join(sm.group(1).split()) for sm in _CS_SIGNAL_RE.finditer(body)]
        exports = [" ".join(em.group(1).split()) for em in _CS_EXPORT_RE.finditer(body)]
        methods: list[tuple[str, str]] = []
        for mm in _CS_METHOD_RE.finditer(body):
            sig = " ".join(mm.group(2).split())
            mname = mm.group(3)
            if mname in ("if", "for", "foreach", "while", "switch", "catch", "lock", "using"):
                continue
            methods.append((mname, f"{mm.group(1)} {sig}"))
        godot_apis = _dedupe_keep_order(_CS_GODOT_CUES_RE.findall(body), limit=16)

        lines = [f"C# `{decl}` in `{rel_norm}`" + (f" (namespace `{namespace}`)" if namespace else "")]
        if signals:
            lines.append("Signals (`[Signal]`):")
            for s in signals[:16]:
                lines.append(f"- `[Signal] delegate {s};`")
        if exports:
            lines.append("Exports (`[Export]`):")
            for e in exports[:20]:
                lines.append(f"- `[Export] {e}`")
        if methods:
            lines.append("Methods:")
            for _, sig in methods[:24]:
                lines.append(f"- `{sig}`")
        if godot_apis:
            lines.append("Godot 4 APIs used: " + ", ".join(f"`{g}`" for g in godot_apis))

        syms = [type_name, fname]
        if namespace:
            syms.append(f"{namespace}.{type_name}")
        if bases:
            syms.extend(b.strip() for b in bases.split(",") if b.strip())
        for s in signals:
            sm_name = re.search(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", s)
            if sm_name:
                syms.append(sm_name.group(1))
        for e in exports:
            em_name = re.search(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*(?:=|\{|$)", e)
            if em_name:
                syms.append(em_name.group(1))
        syms.extend(mn for mn, _ in methods[:20])
        syms.extend(godot_apis)

        tags = ["csharp", kind_kw]
        if is_godot:
            tags.append("godot4")
        if signals:
            tags.append("signals")
        if exports:
            tags.append("exports")

        cards.append(_card(
            cid=_unique_id(f"cs_{stem}_{_slug(type_name, 24)}", used_ids),
            domain=domain,
            kind="csharp_class",
            title=f"C# {kind_kw.title()}: {type_name} ({fname})",
            content="\n".join(lines),
            symbols=_dedupe_keep_order(syms, limit=40),
            source_file=rel_norm,
            line_start=line_start,
            line_end=line_end,
            tags=tags,
        ))

    return cards


_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
_MD_CODE_TOKEN_RE = re.compile(r"(?<!`)`([^`\n|]{2,80})`(?!`)")
_MD_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def compile_markdown_file(path: Path, rel_path: str, domain: str, used_ids: set[str]) -> list[dict[str, Any]]:
    """Heading-scoped Markdown section compiler preserving tables and fenced code blocks 100% intact."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    rel_norm = rel_path.replace("\\", "/")
    fname = path.name
    stem = _slug(path.stem, 24)

    sections: list[dict[str, Any]] = []
    heading_stack: list[tuple[int, str]] = []
    cur_title = path.stem
    cur_breadcrumb = path.stem
    cur_start = 1
    cur_lines: list[str] = []
    in_fence = False

    def _flush(end_line: int) -> None:
        body = "\n".join(cur_lines).strip()
        meaningful = [
            ln
            for ln in body.splitlines()
            if ln.strip()
            and not re.match(r"^[-=*_]{3,}$", ln.strip())
            and not _MD_HEADING_RE.match(ln.strip())
        ]
        if not meaningful:
            return
        sections.append({
            "title": cur_title,
            "breadcrumb": cur_breadcrumb,
            "start": cur_start,
            "end": max(cur_start, end_line),
            "body": body,
        })

    for idx, line in enumerate(lines, start=1):
        if _MD_FENCE_RE.match(line):
            in_fence = not in_fence
            cur_lines.append(line)
            continue
        if not in_fence:
            hm = _MD_HEADING_RE.match(line)
            if hm:
                _flush(idx - 1)
                level = len(hm.group(1))
                htitle = hm.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, htitle))
                cur_title = htitle
                cur_breadcrumb = " > ".join(t for _, t in heading_stack)
                cur_start = idx
                cur_lines = [line]
                continue
        cur_lines.append(line)
    _flush(len(lines))

    cards: list[dict[str, Any]] = []
    for sec in sections:
        body = sec["body"]
        has_table = any(ln.lstrip().startswith("|") and ln.count("|") >= 2 for ln in body.splitlines())
        has_code = "```" in body or "~~~" in body
        code_tokens = _MD_CODE_TOKEN_RE.findall(body)
        syms = _dedupe_keep_order([fname, sec["title"]] + code_tokens, limit=40)
        tags = ["markdown", "docs"]
        if has_table:
            tags.append("table_intact")
        if has_code:
            tags.append("code_block")
        cards.append(_card(
            cid=_unique_id(f"md_{stem}_{_slug(sec['title'], 28)}", used_ids),
            domain=domain,
            kind="markdown_section",
            title=f"{sec['breadcrumb']} ({fname})",
            content=body,
            symbols=syms,
            source_file=rel_norm,
            line_start=sec["start"],
            line_end=sec["end"],
            tags=tags,
        ))

    return cards


def compile_source_tree(
    source_dir: Path,
    domain: str,
    *,
    include_tests: bool = False,
    max_file_bytes: int = 200_000,
    skip_dirs: frozenset[str] = DEFAULT_SKIP_DIRS,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Walk `source_dir` (read-only) and compile `.py`, `.cs`, and `.md` files into OSC v0.2 card dicts."""
    root = Path(source_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Source directory not found: {root}")

    cards: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    files_scanned = {"py": 0, "cs": 0, "md": 0}
    skipped_large: list[str] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in skip_dirs and not d.startswith(".") and (include_tests or d.lower() not in ("tests", "test"))
        )
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            ext = fpath.suffix.lower()
            if ext not in (".py", ".cs", ".md"):
                continue
            if not include_tests and fname.lower().startswith("test_") and ext == ".py":
                continue
            rel = fpath.relative_to(root).as_posix()
            if fpath.stat().st_size > max_file_bytes:
                skipped_large.append(f"{rel} ({fpath.stat().st_size} bytes)")
                continue
            if ext == ".py":
                files_scanned["py"] += 1
                cards.extend(compile_python_file(fpath, rel, domain, used_ids))
            elif ext == ".cs":
                files_scanned["cs"] += 1
                cards.extend(compile_csharp_file(fpath, rel, domain, used_ids))
            elif ext == ".md":
                files_scanned["md"] += 1
                cards.extend(compile_markdown_file(fpath, rel, domain, used_ids))

    kind_counts: dict[str, int] = {}
    for c in cards:
        k = c["kind"]
        kind_counts[k] = kind_counts.get(k, 0) + 1

    stats = {
        "files_scanned": files_scanned,
        "cards_compiled": len(cards),
        "kind_counts": kind_counts,
        "skipped_large_files": skipped_large,
    }
    return cards, stats


def _write_lf_json(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))


def _write_lf_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = b"".join(
        (json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
        for r in rows
    )
    path.write_bytes(payload)


def init_cartridge_source(
    out_dir: Path,
    *,
    publisher: str,
    name: str,
    version: str = "1.0.0",
    sdk_target: str | None = None,
    domain: str | None = None,
    license_name: str = "Apache-2.0",
) -> dict[str, Any]:
    """Scaffold a clean OSC v0.2 vendor source directory ready for editing and `skillpm build`."""
    pub = formats.slug(publisher)
    if pub == "legacy":
        raise ValueError("Publisher 'legacy' is reserved")
    pkg = formats.slug(name)
    formats.version(version)
    dom = (domain or pkg).strip().lower().replace("-", "_").replace(" ", "_")
    target = sdk_target or f"{pkg} {version}"

    dest = Path(out_dir)
    if dest.exists() and any(dest.iterdir()):
        raise ValueError(f"Output directory is not empty: {dest}")
    (dest / "cards").mkdir(parents=True, exist_ok=True)

    header = {
        "spec_version": "0.2",
        "publisher": pub,
        "name": pkg,
        "version": version,
        "sdk_target": target,
        "domain": dom,
        "license": license_name,
        "capabilities": ["api_reference"],
        "router_prototypes": [f"Use {target} ({dom}) APIs accurately."],
    }
    starter_card = {
        "id": f"{dom}_quickstart",
        "domain": dom,
        "kind": "api_rule",
        "title": f"{target} Quickstart Rule",
        "content": f"Replace this starter card with verified API rules, breaking changes, and exact signatures for {target}.",
        "symbols": [dom],
        "source_file": "",
        "tags": ["quickstart"],
    }
    _write_lf_json(dest / "cartridge.json", header)
    _write_lf_jsonl(dest / "cards" / "api_cards.jsonl", [starter_card])
    return {
        "ok": True,
        "source_dir": str(dest),
        "id": f"{pub}/{pkg}",
        "version": version,
        "cards": 1,
    }


def compile_to_osc_source(
    source_dir: Path,
    out_dir: Path,
    *,
    publisher: str,
    name: str,
    version: str = "1.0.0",
    sdk_target: str | None = None,
    domain: str | None = None,
    license_name: str = "Apache-2.0",
    include_tests: bool = False,
    max_file_bytes: int = 200_000,
    build_zip: Path | None = None,
) -> dict[str, Any]:
    """Compile a local repository/SDK into an OSC v0.2 source dir (and optional built `.cartridge.zip`)."""
    pub = formats.slug(publisher)
    if pub == "legacy":
        raise ValueError("Publisher 'legacy' is reserved")
    pkg = formats.slug(name)
    formats.version(version)
    dom = (domain or pkg).strip().lower().replace("-", "_").replace(" ", "_")
    target = sdk_target or f"{pkg} {version}"

    cards, stats = compile_source_tree(
        source_dir,
        domain=dom,
        include_tests=include_tests,
        max_file_bytes=max_file_bytes,
    )
    if not cards:
        raise ValueError(f"No compilable .py, .cs, or .md files found under {source_dir}")

    dest = Path(out_dir)
    if dest.exists() and any(dest.iterdir()):
        raise ValueError(f"Output directory is not empty: {dest}")
    (dest / "cards").mkdir(parents=True, exist_ok=True)

    prototypes = [
        f"{c['title']}: {' '.join(c['symbols'][:6])}".strip(": ")
        for c in cards[:6]
    ]
    header = {
        "spec_version": "0.2",
        "publisher": pub,
        "name": pkg,
        "version": version,
        "sdk_target": target,
        "domain": dom,
        "license": license_name,
        "capabilities": sorted(stats["kind_counts"].keys()),
        "router_prototypes": prototypes,
    }
    _write_lf_json(dest / "cartridge.json", header)
    _write_lf_jsonl(dest / "cards" / "api_cards.jsonl", cards)

    result: dict[str, Any] = {
        "ok": True,
        "id": f"{pub}/{pkg}",
        "version": version,
        "source_dir": str(dest),
        "compile_stats": stats,
    }
    if build_zip is not None:
        zip_sha = formats.build(dest, Path(build_zip))
        result["archive"] = str(build_zip)
        result["sha256"] = zip_sha
    return result
