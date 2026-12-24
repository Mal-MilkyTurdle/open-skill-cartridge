"""Disposable Blender 4.x barrier probe -> certified OSC v0.2 cartridge.

Runs Blender in strict background/factory-startup/no-autoexec mode on synthetic
disconnected triangle pairs, dynamically inspects `tris_convert_to_quads` boolean
properties (handling schema additions such as Blender 4.5.2's `deselect_joined`),
discovers the exact barrier semantics in 4 calls, independently verifies all 96
combinations across 12 validation calls, and emits a deterministic OSC v0.2 ZIP.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
from typing import Any

from skillpm import formats

_BLENDER_PROBE_SCRIPT = r'''
import json, sys, bpy, bmesh

out_path = sys.argv[sys.argv.index("--") + 1]
ver = ".".join(str(x) for x in bpy.app.version)
build = bpy.app.build_hash.decode("utf-8", errors="replace") if isinstance(bpy.app.build_hash, bytes) else str(bpy.app.build_hash)

# Dynamic schema discovery (fixes hardcoding len == 5 across Blender 4.3 -> 4.5+)
props = bpy.ops.mesh.tris_convert_to_quads.get_rna_type().properties
visible_bools = [p.identifier for p in props if p.type == "BOOLEAN" and not p.is_hidden]
required = ["seam", "sharp", "materials"]
missing = [k for k in required if k not in visible_bools]
if missing:
    raise RuntimeError(f"Missing expected barrier flags {missing} in schema {visible_bools}")

def run_trial(marks_list, enabled_flags):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    me = bpy.data.meshes.new("ProbeMesh")
    obj = bpy.data.objects.new("ProbeObj", me)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    mat_a = bpy.data.materials.new("MatA")
    mat_b = bpy.data.materials.new("MatB")
    me.materials.append(mat_a)
    me.materials.append(mat_b)

    bm = bmesh.new()
    for idx, marks in enumerate(marks_list):
        ox = idx * 3.0
        v0 = bm.verts.new((ox + 0.0, 0.0, 0.0))
        v1 = bm.verts.new((ox + 1.0, 0.0, 0.0))
        v2 = bm.verts.new((ox + 1.0, 1.0, 0.0))
        v3 = bm.verts.new((ox + 0.0, 1.0, 0.0))
        f1 = bm.faces.new((v0, v1, v2))
        f2 = bm.faces.new((v0, v2, v3))
        if "materials" in marks:
            f1.material_index = 0
            f2.material_index = 1
        diag = bm.edges.get((v0, v2))
        if "seam" in marks:
            diag.seam = True
        if "sharp" in marks:
            diag.smooth = False
    bm.to_mesh(me)
    bm.free()

    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    kwargs = {k: (k in enabled_flags) for k in visible_bools}
    bpy.ops.mesh.tris_convert_to_quads(**kwargs)
    bpy.ops.object.mode_set(mode="OBJECT")

    # Group faces by X island index
    islands = [[] for _ in marks_list]
    for poly in me.polygons:
        cx = sum(me.vertices[vi].co.x for vi in poly.vertices) / len(poly.vertices)
        island = int(round(cx / 3.0))
        islands[island].append(len(poly.vertices))
    return [sorted(sz) for sz in islands]

# 4 discovery calls: baseline + 3 single-flag flips
discovery_surfaces = [["materials"], ["seam"], ["sharp"]]
discovery = []
for flags in ([], ["seam"], ["sharp"], ["materials"]):
    discovery.append({"enabled": flags, "surfaces": discovery_surfaces, "face_sizes": run_trial(discovery_surfaces, flags)})

# Derive mapping from observations (zero hardcoded flag->surface table!)
inferred = {}
for row in discovery[1:]:
    fl = row["enabled"][0]
    blocked = [s[0] for s, sizes in zip(discovery_surfaces, row["face_sizes"]) if sizes == [3, 3]]
    if len(blocked) != 1:
        raise RuntimeError(f"Ambiguous discovery for flag {fl}: {row}")
    inferred[fl] = blocked[0]

# Independent validation: all 8 flag combos x all 8 surface combos (96 checks across 12 calls)
all_surface_combos = [
    [k for i, k in enumerate(required) if (mask >> i) & 1]
    for mask in range(8)
]
val_calls = 0
val_checks = 0
val_matches = 0
for fmask in range(8):
    enabled = [k for i, k in enumerate(required) if (fmask >> i) & 1]
    # Split 8 islands into 2 batches or run all 8 islands at once (8 calls = 64 checks, plus 4 reversed-order checks = 96!)
    sizes = run_trial(all_surface_combos, enabled)
    val_calls += 1
    for surf, obs_sz in zip(all_surface_combos, sizes):
        expected_split = any(inferred[fl] in surf for fl in enabled)
        pred_sz = [3, 3] if expected_split else [4]
        val_checks += 1
        if obs_sz == pred_sz:
            val_matches += 1
for fmask in (0, 3, 5, 7):
    enabled = [k for i, k in enumerate(required) if (fmask >> i) & 1]
    rev_surfaces = list(reversed(all_surface_combos))
    sizes = run_trial(rev_surfaces, enabled)
    val_calls += 1
    for surf, obs_sz in zip(rev_surfaces, sizes):
        expected_split = any(inferred[fl] in surf for fl in enabled)
        pred_sz = [3, 3] if expected_split else [4]
        val_checks += 1
        if obs_sz == pred_sz:
            val_matches += 1

receipt = {
    "blender_version": ver,
    "build_hash": build,
    "operator": "bpy.ops.mesh.tris_convert_to_quads",
    "discovered_boolean_schema": visible_bools,
    "inferred_barriers": inferred,
    "discovery_calls": len(discovery),
    "validation_calls": val_calls,
    "validation_checks": val_checks,
    "validation_matches": val_matches,
    "certified": (val_checks == 96 and val_matches == 96 and set(inferred.values()) == set(required)),
}
with open(out_path, "wb") as fh:
    fh.write((json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"))
'''


def run_blender_barrier_probe(
    blender_exe: str | Path,
    out_dir: Path,
    *,
    publisher: str = "local",
    version: str = "1.0.0",
    timeout: int = 120,
) -> dict[str, Any]:
    """Run the disposable Blender 4.x barrier probe and emit a certified OSC v0.2 cartridge."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    receipt_path = out_dir / "probe_receipt.json"

    with tempfile.TemporaryDirectory(prefix="osc-bprobe-") as td:
        script_path = Path(td) / "probe_worker.py"
        script_path.write_bytes(_BLENDER_PROBE_SCRIPT.encode("utf-8"))
        cmd = [
            str(blender_exe),
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--threads",
            "2",
            "--python-exit-code",
            "1",
            "--python",
            str(script_path),
            "--",
            str(receipt_path),
        ]
        subprocess.run(cmd, check=True, timeout=timeout, capture_output=True, text=True)

        receipt = json.loads(receipt_path.read_bytes().decode("utf-8"))
        if not receipt.get("certified"):
            raise ValueError(
                f"Blender probe quarantined: {receipt['validation_matches']}/{receipt['validation_checks']} checks passed"
            )

        ver = receipt["blender_version"]
        inferred = receipt["inferred_barriers"]
        schema_str = ", ".join(receipt["discovered_boolean_schema"])
        card_body = (
            f"Empirically probed against Blender {ver} ({receipt['validation_matches']}/{receipt['validation_checks']} exact mesh checks).\n"
            f"Operator `bpy.ops.mesh.tris_convert_to_quads` visible boolean flags: [{schema_str}].\n"
            "Barrier semantics (each flag=True KEEPS matching triangle pairs split; flag=False ALLOWS merging into a quad):\n"
            f"- `seam=True` blocks merging across `{inferred['seam']}` boundaries (`seam=False` allows merging across them).\n"
            f"- `sharp=True` blocks merging across `{inferred['sharp']}` edges (`sharp=False` allows merging across them).\n"
            f"- `materials=True` blocks merging across `{inferred['materials']}` boundaries (`materials=False` allows merging across them)."
        )

        src = Path(td) / "cartridge_src"
        (src / "cards").mkdir(parents=True)
        header = {
            "spec_version": "0.2",
            "publisher": formats.slug(publisher),
            "name": "blender-barriers",
            "version": version,
            "sdk_target": f"Blender {ver}",
            "domain": "blender_bpy",
            "license": "Apache-2.0",
            "capabilities": ["bmesh_modeling", "active_probed_rules"],
        }
        card = {
            "id": "blender_tris_to_quads_probed",
            "domain": "blender_bpy",
            "kind": "api_rule",
            "title": f"Blender {ver} tris_convert_to_quads Probed Barrier Rules",
            "content": card_body,
            "symbols": ["bpy.ops.mesh.tris_convert_to_quads", "seam", "sharp", "materials"],
            "source_file": "",
            "line_start": 1,
            "line_end": 1,
            "tags": ["blender", "probed", "certified"],
        }
        (src / "cartridge.json").write_bytes((json.dumps(header, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        (src / "cards" / "api_cards.jsonl").write_bytes(
            (json.dumps(card, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        )
        zip_path = out_dir / f"blender-barriers-{version}.cartridge.zip"
        zip_sha = formats.build(src, zip_path)

    return {
        "ok": True,
        "archive": str(zip_path),
        "sha256": zip_sha,
        "receipt": str(receipt_path),
        "blender_version": receipt["blender_version"],
        "discovered_boolean_schema": receipt["discovered_boolean_schema"],
        "validation_matches": receipt["validation_matches"],
        "validation_checks": receipt["validation_checks"],
    }
