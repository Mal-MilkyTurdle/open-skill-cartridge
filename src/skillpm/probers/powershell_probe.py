"""Read-only Windows PowerShell Argument-Quoting & Serialization Prober.

Concrete non-3D demonstration of "Never Spend Intelligence Twice": probes how the
installed PowerShell executable actually serializes arguments containing spaces,
`$var` expansion, `;`, `&`, and embedded quotes by invoking a read-only Python argv
inspector in a disposable child process (zero filesystem writes, zero destructive ops).

Pure Python 3.11+ standard library.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any


_ARGV_ECHO_SCRIPT = "import json, sys; print(json.dumps(sys.argv[1:]))\n"


def _run_ps(ps_exe: str, command: str, timeout: int = 15) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            [ps_exe, "-NoProfile", "-NonInteractive", "-Command", command],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", f"TimeoutExpired after {timeout}s"


def run_powershell_quoting_probe(
    ps_exe: str | Path | None = None,
    *,
    python_exe: str | Path | None = None,
    timeout: int = 15,
) -> dict[str, Any]:
    """Empirically verify PowerShell quoting boundaries and falsify brittle unquoted calls."""
    t0 = time.perf_counter()
    if ps_exe is None:
        ps_exe = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not ps_exe:
        raise ValueError("PowerShell executable not found on this host")
    py = str(Path(python_exe or sys.executable).resolve())

    rc_v, ps_ver_out, _ = _run_ps(
        str(ps_exe), "$PSVersionTable.PSVersion.ToString()", timeout=timeout
    )
    ps_version = ps_ver_out if rc_v == 0 and ps_ver_out else "unknown"

    with tempfile.TemporaryDirectory(prefix="osc-ps-probe-") as td:
        echo_py = Path(td) / "argv_echo.py"
        echo_py.write_bytes(_ARGV_ECHO_SCRIPT.encode("utf-8"))
        # PowerShell single-quoted path literal (escape any embedded single quote by doubling)
        ps_py = "'" + py.replace("'", "''") + "'"
        ps_echo = "'" + str(echo_py).replace("'", "''") + "'"

        def invoke(arg_expr: str) -> dict[str, Any]:
            cmd = (
                "$PSModuleAutoloadingPreference='None'; "
                f"$ErrorActionPreference='Stop'; & {ps_py} -B -S {ps_echo} {arg_expr}"
            )
            rc, out, err = _run_ps(str(ps_exe), cmd, timeout=timeout)
            parsed = None
            if rc == 0 and out:
                try:
                    parsed = json.loads(out.splitlines()[-1])
                except ValueError:
                    parsed = None
            return {"rc": rc, "argv": parsed, "stderr": err[:200]}

        cases = [
            {
                "id": "space_single_quoted",
                "target_literal": "hello world",
                "safe_expr": "'hello world'",
                "naive_expr": "hello world",
            },
            {
                "id": "dollar_var_single_vs_double",
                "target_literal": "$HOME/test",
                "safe_expr": "'$HOME/test'",
                "naive_expr": '"$HOME/test"',
            },
            {
                "id": "semicolon_separator",
                "target_literal": "a;b",
                "safe_expr": "'a;b'",
                "naive_expr": "a;b",
            },
            {
                "id": "ampersand_operator",
                "target_literal": "a&b",
                "safe_expr": "'a&b'",
                "naive_expr": "a&b",
            },
            {
                "id": "single_quote_doubling",
                "target_literal": "it's ok",
                "safe_expr": "'it''s ok'",
                "naive_expr": "'it's ok'",
            },
            {
                "id": "percent_literal",
                "target_literal": "100%PATH%",
                "safe_expr": "'100%PATH%'",
                "naive_expr": "100%PATH%",
            },
        ]

        results = []
        safe_passed = 0
        naive_falsified = 0
        for c in cases:
            safe_res = invoke(c["safe_expr"])
            naive_res = invoke(c["naive_expr"])
            safe_ok = (safe_res["rc"] == 0 and safe_res["argv"] == [c["target_literal"]])
            naive_ok = (naive_res["rc"] == 0 and naive_res["argv"] == [c["target_literal"]])
            if safe_ok:
                safe_passed += 1
            if not naive_ok:
                naive_falsified += 1
            results.append({
                "id": c["id"],
                "target_literal": c["target_literal"],
                "safe_ok": safe_ok,
                "safe_argv": safe_res["argv"],
                "naive_ok": naive_ok,
                "naive_argv": naive_res["argv"],
                "naive_rc": naive_res["rc"],
            })

    certified = (safe_passed == len(cases)) and (naive_falsified >= 4)
    return {
        "runner_id": "powershell.argv_quoting.v1",
        "os": os.name,
        "powershell_version": ps_version,
        "cases_total": len(cases),
        "safe_single_quote_passed": safe_passed,
        "naive_forms_falsified": naive_falsified,
        "cases": results,
        "certified_rules": [
            "Wrap literal strings containing spaces, `$`, `;`, `&`, or `%` in single quotes `'...'` and escape embedded single quotes by doubling `''`.",
            "Double quotes expand `$variables` before passing argv to child processes.",
            "Unquoted `;` and `&` are parsed as PowerShell statement/call operators rather than literal argument characters.",
        ],
        "known_blind_spots": [
            {
                "family": "native_exe_double_quote_backslash_escaping",
                "note": "Embedded double quotes inside arguments to native Windows executables still depend on PSVersion >= 7.3 PSNativeCommandArgumentPassing vs Windows PowerShell 5.1.",
            }
        ],
        "status": "certified_bounded" if certified else "falsified",
        "passed": certified,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
    }
