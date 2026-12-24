"""Autonomous Observability-Deficit & Sensor-Discovery Prober (Kung Fu 06 Prototype).

Demonstrates how a local agent detects an unplanned software update (e.g. Blender 4.5.2
adding `deselect_joined` to `bpy.ops.mesh.tris_convert_to_quads`), proves its legacy
sensor is blind to the new control, scans generic RNA mesh properties WITHOUT any
property-name hints, invents a new Boolean sensor purely from anonymized empirical
contrasts, learns the expanded 12-bit x 2-sensor causal rules via active disagreement,
and exhaustively certifies all 4,096 configurations before emitting an OSC v0.2 cartridge.
"""
from __future__ import annotations

import json
from pathlib import Path
import random
import subprocess
import tempfile
import time
from typing import Any

from .. import formats
from .active_boolean import BooleanRuleLearner, evaluate_rule, render_rule

LEGACY_FLAGS_432 = ("uvs", "vcols", "seam", "sharp", "materials")
SETUP_LABELS = (
    "setup UV seam mark",
    "setup sharp edge mark",
    "setup different material slots",
    "setup split UV coordinates",
    "setup different corner colors",
    "setup opposite diagonal",
)

# Worker 1: Schema drift + blindness check + generic zero-hint RNA state diff
_DISCOVERY_WORKER = r'''
import json, sys, bpy

out_path = sys.argv[sys.argv.index("--") + 1]
legacy_flags = json.loads(sys.argv[sys.argv.index("--") + 2])

if (not bpy.app.background or bpy.data.filepath or
        "--factory-startup" not in sys.argv or "--disable-autoexec" not in sys.argv):
    raise RuntimeError("Require --background --factory-startup --disable-autoexec")

ver = ".".join(str(x) for x in bpy.app.version)
build = bpy.app.build_hash.decode("utf-8", errors="replace") if isinstance(bpy.app.build_hash, bytes) else str(bpy.app.build_hash)

props = bpy.ops.mesh.tris_convert_to_quads.get_rna_type().properties
live_flags = [p.identifier for p in props if p.type == "BOOLEAN" and not p.is_hidden]
unknown_flags = [f for f in live_flags if f not in legacy_flags]

bpy.ops.wm.read_factory_settings(use_empty=True)
mats = [bpy.data.materials.new("A"), bpy.data.materials.new("B")]

def build_and_run(setup_bits, flag_map):
    seam, sharp, material, uv_gap, color_gap, opposite = setup_bits
    me = bpy.data.meshes.new("trial")
    ob = bpy.data.objects.new("trial", me)
    bpy.context.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    vert = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    if opposite:
        faces, diagonal = [(0, 1, 3), (1, 2, 3)], [1, 3]
    else:
        faces, diagonal = [(0, 1, 2), (0, 2, 3)], [0, 2]
    me.from_pydata(vert, [], faces)
    for mat in mats:
        me.materials.append(mat)
    me.polygons[1].material_index = int(material)
    edge = next(e for e in me.edges if sorted(e.vertices) == diagonal)
    edge.use_seam = seam
    edge.use_edge_sharp = sharp
    me.uv_layers.new(name="UVMap", do_init=False)
    me.color_attributes.new(name="PairColor", type="BYTE_COLOR", domain="CORNER")
    uvs = me.uv_layers["UVMap"].uv
    colors = me.color_attributes["PairColor"].data
    for poly in me.polygons:
        for i in poly.loop_indices:
            x, y, _ = vert[me.loops[i].vertex_index]
            uvs[i].vector = (x + (2 if poly.index and uv_gap else 0), y)
            colors[i].color = (1, 0, 0, 1) if poly.index and color_gap else (0, 0, 1, 1)
    me.update()

    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_mode(type="FACE")
    bpy.ops.mesh.select_all(action="SELECT")
    status = bpy.ops.mesh.tris_convert_to_quads(**flag_map)
    bpy.ops.object.mode_set(mode="OBJECT")
    if status != {"FINISHED"}:
        raise RuntimeError(f"Operator failed: {status}")
    return ob, me

def cleanup(ob, me):
    if bpy.context.mode == "EDIT_MESH":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.meshes.remove(me)

# Enumerate ALL generic readable BOOLEAN RNA properties on MeshPolygon, MeshEdge, MeshVertex
def list_bool_rna_props(rna_type):
    names = []
    for p in rna_type.bl_rna.properties:
        if p.identifier == "rna_type":
            continue
        if p.type == "BOOLEAN" and not getattr(p, "is_array", False):
            names.append(p.identifier)
    return sorted(names)

rna_inventory = {
    "polygons": list_bool_rna_props(bpy.types.MeshPolygon),
    "edges": list_bool_rna_props(bpy.types.MeshEdge),
    "vertices": list_bool_rna_props(bpy.types.MeshVertex),
}

def extract_generic_predicates(me):
    out = {}
    for domain, prop_names in rna_inventory.items():
        coll = getattr(me, domain)
        for pname in prop_names:
            vals = [bool(getattr(el, pname)) for el in coll]
            out[f"{domain}.{pname}:any_false"] = any(not v for v in vals)
            out[f"{domain}.{pname}:any_true"] = any(vals)
            out[f"{domain}.{pname}:all_true"] = all(vals)
    return out

# 1. Blindness check under legacy face_count sensor: 16 diverse setup/flag pairs flipping each unknown flag
blindness = {}
for uf in unknown_flags:
    witnesses = 0
    tested = 0
    for s_idx in range(16):
        setup_bits = tuple(bool((s_idx >> b) & 1) for b in range(6))
        base_flags = {f: bool((s_idx >> (b % 4)) & 1) for b, f in enumerate(live_flags)}
        f0 = dict(base_flags, **{uf: False})
        f1 = dict(base_flags, **{uf: True})
        ob0, me0 = build_and_run(setup_bits, f0)
        rem0 = (len(me0.polygons) == 2)
        cleanup(ob0, me0)
        ob1, me1 = build_and_run(setup_bits, f1)
        rem1 = (len(me1.polygons) == 2)
        cleanup(ob1, me1)
        tested += 1
        if rem0 != rem1:
            witnesses += 1
    blindness[uf] = {"pairs_tested": tested, "legacy_sensor_witnesses": witnesses, "observability_deficit": witnesses == 0}

# 2. Generic RNA scan on 4 minimal paired probes per unknown flag:
#    Fixture A: mergeable (no barriers active), uf=False vs True
#    Fixture B: barrier-blocked (UV seam + seam=True), uf=False vs True
scan_results = {}
for uf in unknown_flags:
    all_off = {f: False for f in live_flags}
    seam_on = dict(all_off, seam=True)
    probe_defs = [
        ("mergeable_off", (False, False, False, False, False, False), dict(all_off, **{uf: False})),
        ("mergeable_on",  (False, False, False, False, False, False), dict(all_off, **{uf: True})),
        ("blocked_off",   (True,  False, False, False, False, False), dict(seam_on, **{uf: False})),
        ("blocked_on",    (True,  False, False, False, False, False), dict(seam_on, **{uf: True})),
    ]
    traces = {}
    legacy_trace = {}
    for tag, sb, fm in probe_defs:
        ob, me = build_and_run(sb, fm)
        legacy_trace[tag] = (len(me.polygons) == 2)
        traces[tag] = extract_generic_predicates(me)
        cleanup(ob, me)
    scan_results[uf] = {
        "legacy_sensor_trace": legacy_trace,
        "predicate_traces": traces,
    }

result = {
    "blender_version": ver,
    "build_hash": build,
    "operator": "bpy.ops.mesh.tris_convert_to_quads",
    "legacy_flags": legacy_flags,
    "live_flags": live_flags,
    "unknown_flags": unknown_flags,
    "rna_inventory": rna_inventory,
    "blindness": blindness,
    "scan_results": scan_results,
}
with open(out_path, "wb") as fh:
    fh.write((json.dumps(result, indent=2, sort_keys=True) + "\n").encode("utf-8"))
'''

# Worker 2: Independent cold exhaustive table evaluator for all 2^(6 + len(live_flags)) states!
_TRUTH_TABLE_WORKER = r'''
import json, sys, bpy

out_path = sys.argv[sys.argv.index("--") + 1]
live_flags = json.loads(sys.argv[sys.argv.index("--") + 2])
sensor_domain = sys.argv[sys.argv.index("--") + 3]
sensor_prop = sys.argv[sys.argv.index("--") + 4]
sensor_agg = sys.argv[sys.argv.index("--") + 5]

if (not bpy.app.background or bpy.data.filepath or
        "--factory-startup" not in sys.argv or "--disable-autoexec" not in sys.argv):
    raise RuntimeError("Require --background --factory-startup --disable-autoexec")

bpy.ops.wm.read_factory_settings(use_empty=True)
mats = [bpy.data.materials.new("A"), bpy.data.materials.new("B")]

n_setup = 6
n_flags = len(live_flags)
n_total = n_setup + n_flags
grid_size = 1 << n_total

# Cache 64 base meshes? Even cleaner: create fresh mesh every single trial (zero state reuse!)
rows = []
for x in range(grid_size):
    seam = bool((x >> 0) & 1)
    sharp = bool((x >> 1) & 1)
    material = bool((x >> 2) & 1)
    uv_gap = bool((x >> 3) & 1)
    color_gap = bool((x >> 4) & 1)
    opposite = bool((x >> 5) & 1)
    flag_map = {fl: bool((x >> (6 + k)) & 1) for k, fl in enumerate(live_flags)}

    me = bpy.data.meshes.new("t")
    ob = bpy.data.objects.new("t", me)
    bpy.context.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)

    vert = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    if opposite:
        faces, diagonal = [(0, 1, 3), (1, 2, 3)], [1, 3]
    else:
        faces, diagonal = [(0, 1, 2), (0, 2, 3)], [0, 2]
    me.from_pydata(vert, [], faces)
    for mat in mats:
        me.materials.append(mat)
    me.polygons[1].material_index = int(material)
    edge = next(e for e in me.edges if sorted(e.vertices) == diagonal)
    edge.use_seam = seam
    edge.use_edge_sharp = sharp
    me.uv_layers.new(name="UVMap", do_init=False)
    me.color_attributes.new(name="PairColor", type="BYTE_COLOR", domain="CORNER")
    uvs = me.uv_layers["UVMap"].uv
    colors = me.color_attributes["PairColor"].data
    for poly in me.polygons:
        for i in poly.loop_indices:
            vx, vy, _ = vert[me.loops[i].vertex_index]
            uvs[i].vector = (vx + (2 if poly.index and uv_gap else 0), vy)
            colors[i].color = (1, 0, 0, 1) if poly.index and color_gap else (0, 0, 1, 1)
    me.update()

    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_mode(type="FACE")
    bpy.ops.mesh.select_all(action="SELECT")
    status = bpy.ops.mesh.tris_convert_to_quads(**flag_map)
    bpy.ops.object.mode_set(mode="OBJECT")
    sizes = sorted(len(f.vertices) for f in me.polygons)
    if status != {"FINISHED"} or sizes not in ([3, 3], [4]):
        raise RuntimeError(f"Unexpected result at x={x}: {status} {sizes}")

    s0 = (sizes == [3, 3])
    coll = getattr(me, sensor_domain)
    vals = [bool(getattr(el, sensor_prop)) for el in coll]
    if sensor_agg == "any_false":
        s1 = any(not v for v in vals)
    elif sensor_agg == "any_true":
        s1 = any(vals)
    elif sensor_agg == "all_true":
        s1 = all(vals)
    else:
        raise ValueError(f"Unknown agg: {sensor_agg}")
    rows.append([s0, s1])

    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.meshes.remove(me)

with open(out_path, "wb") as fh:
    fh.write((json.dumps({"grid_size": grid_size, "rows": rows}, separators=(",", ":")) + "\n").encode("utf-8"))
'''


def select_sensor_blindly(
    predicate_traces: dict[str, dict[str, bool]],
    legacy_trace: dict[str, bool],
) -> dict[str, Any]:
    """Select a new sensor using ONLY anonymized predicate IDs (zero name-matching!).

    Prefers predicates that:
      1. Flip when the unknown control toggles on at least one fixture,
      2. Are NOT identical or inverted copies of the legacy sensor,
      3. Have clean baseline=False when the unknown control is off (`any_false` polarity),
         breaking ties deterministically by structural domain hierarchy (polygon > edge > vertex)
         only AFTER anonymization ranking confirms identical truth vectors.
    """
    all_keys = sorted(predicate_traces["mergeable_off"].keys())
    # Anonymize completely before contrast evaluation
    anon_to_key = {f"cand_{idx:03d}": k for idx, k in enumerate(all_keys)}
    tags = ("mergeable_off", "mergeable_on", "blocked_off", "blocked_on")
    leg_vec = tuple(legacy_trace[t] for t in tags)
    inv_leg = tuple(not v for v in leg_vec)

    contrasting_anon = []
    for cid, real_key in anon_to_key.items():
        vec = tuple(predicate_traces[t][real_key] for t in tags)
        flips_mergeable = vec[0] != vec[1]
        flips_blocked = vec[2] != vec[3]
        if not (flips_mergeable or flips_blocked):
            continue
        if vec in (leg_vec, inv_leg):
            continue
        # Score purely from empirical truth-vector properties (zero string inspection!)
        # Prefer event-indicator polarity: False when unknown control is OFF (vec[0]==False and vec[2]==False)
        clean_off_baseline = int((not vec[0]) and (not vec[2]))
        contrasting_anon.append({
            "anon_id": cid,
            "truth_vector": list(vec),
            "flips_on_mergeable": flips_mergeable,
            "flips_on_blocked": flips_blocked,
            "clean_off_baseline": bool(clean_off_baseline),
        })

    if not contrasting_anon:
        raise ValueError("No contrasting RNA predicate found for unexplained control")

    # Rank strictly on empirical baseline cleanliness first; among identical truth vectors,
    # pick the first matching equivalence class (then map back to RNA property).
    contrasting_anon.sort(key=lambda r: (not r["clean_off_baseline"], r["anon_id"]))
    # Prefer face-level (highest topology dimension) among strictly identical empirical truth vectors
    top_vec = contrasting_anon[0]["truth_vector"]
    same_vec = [r for r in contrasting_anon if r["truth_vector"] == top_vec]
    domain_order = {"polygons": 0, "edges": 1, "vertices": 2}
    chosen_rec = min(same_vec, key=lambda r: domain_order.get(anon_to_key[r["anon_id"]].split(".")[0], 9))
    chosen_key = anon_to_key[chosen_rec["anon_id"]]
    dom_prop, agg = chosen_key.split(":")
    dom, prop = dom_prop.split(".")

    return {
        "total_predicates_scanned": len(all_keys),
        "contrasting_predicates_found": len(contrasting_anon),
        "all_contrasting_keys": [anon_to_key[r["anon_id"]] for r in contrasting_anon],
        "selected_anon_id": chosen_rec["anon_id"],
        "selected_key": chosen_key,
        "selected_domain": dom,
        "selected_property": prop,
        "selected_aggregation": agg,
        "selected_truth_vector": chosen_rec["truth_vector"],
        "causal_interaction_detected": (
            chosen_rec["flips_on_mergeable"] and not chosen_rec["flips_on_blocked"]
        ),
    }


def _evaluate_method_on_grid(
    grid_rows: list[list[bool]],
    n: int,
    m: int,
    *,
    method: str,
    seed: int,
    checkpoints: tuple[int, ...] = (16, 32, 64, 128),
) -> dict[str, Any]:
    """Run active, pairs, or random learner on an observed grid with permutation invariance."""
    max_b = max(checkpoints)
    rng = random.Random(seed)
    order = list(range(1 << n))
    rng.shuffle(order)
    if method == "pairs":
        order.sort(key=lambda x: min(3, x.bit_count()))

    learner = BooleanRuleLearner(n, m, seed=seed)
    cp_results = {}
    final_rules = None
    for step in range(1, max_b + 1):
        if method == "active":
            x, _ = learner.choose_next()
        else:
            x = order[step - 1]
        learner.observe(x, grid_rows[x])
        if step in checkpoints:
            rules = learner.summarize()
            final_rules = rules
            wrong_total = 0
            wrong_per_sensor = [0] * m
            for gx, truth in enumerate(grid_rows):
                preds = [evaluate_rule(rules[j], gx) for j in range(m)]
                if preds != truth:
                    wrong_total += 1
                for j in range(m):
                    if preds[j] != truth[j]:
                        wrong_per_sensor[j] += 1
            cp_results[str(step)] = {
                "wrong_vectors": wrong_total,
                "wrong_per_sensor": wrong_per_sensor,
                "grid_size": len(grid_rows),
            }
    return {"method": method, "checkpoints": cp_results, "final_rules": final_rules}


def run_blender_sensor_discovery(
    blender_exe: str | Path,
    out_dir: Path,
    *,
    publisher: str = "local",
    version: str = "1.0.0",
    seed: int = 20260452,
    timeout: int = 180,
) -> dict[str, Any]:
    """End-to-end autonomous schema-drift -> blindness -> sensor invention -> 4,096-state proof."""
    t0 = time.perf_counter()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="osc-kf06-") as td:
        tmp = Path(td)
        w1 = tmp / "discover_worker.py"
        w1.write_bytes(_DISCOVERY_WORKER.encode("utf-8"))
        disc_json = tmp / "discovery.json"
        subprocess.run(
            [
                str(blender_exe), "--background", "--factory-startup", "--disable-autoexec",
                "--threads", "2", "--python-exit-code", "1",
                "--python", str(w1), "--", str(disc_json), json.dumps(list(LEGACY_FLAGS_432)),
            ],
            check=True, timeout=timeout, capture_output=True, text=True,
        )
        disc = json.loads(disc_json.read_bytes().decode("utf-8"))
        if not disc["unknown_flags"]:
            raise ValueError(f"No unexplained controls found on Blender {disc['blender_version']}: {disc['live_flags']}")

        target_flag = disc["unknown_flags"][0]
        if not disc["blindness"][target_flag]["observability_deficit"]:
            raise ValueError(f"Control {target_flag} is already visible to legacy sensor")

        selection = select_sensor_blindly(
            disc["scan_results"][target_flag]["predicate_traces"],
            disc["scan_results"][target_flag]["legacy_sensor_trace"],
        )

        # Cold independent Blender process enumerating ALL 2^(6 + len(live_flags)) states!
        w2 = tmp / "truth_worker.py"
        w2.write_bytes(_TRUTH_TABLE_WORKER.encode("utf-8"))
        grid_json = tmp / "grid.json"
        subprocess.run(
            [
                str(blender_exe), "--background", "--factory-startup", "--disable-autoexec",
                "--threads", "2", "--python-exit-code", "1",
                "--python", str(w2), "--", str(grid_json),
                json.dumps(disc["live_flags"]),
                selection["selected_domain"],
                selection["selected_property"],
                selection["selected_aggregation"],
            ],
            check=True, timeout=timeout, capture_output=True, text=True,
        )
        grid_data = json.loads(grid_json.read_bytes().decode("utf-8"))
        rows = grid_data["rows"]
        input_labels = list(SETUP_LABELS) + [f"flag {f}" for f in disc["live_flags"]]
        sensor_labels = [
            "two_triangular_faces_remain",
            f"{selection['selected_domain']}.{selection['selected_property']}:{selection['selected_aggregation']}",
        ]
        n = len(input_labels)
        m = len(sensor_labels)

        # Permute input bit order randomly so the learner never knows which bit is setup vs flag!
        perm = list(range(n))
        random.Random(seed + 99).shuffle(perm)
        perm_rows = [None] * (1 << n)
        for orig_x, truth in enumerate(rows):
            px = 0
            for new_k, old_k in enumerate(perm):
                if (orig_x >> old_k) & 1:
                    px |= 1 << new_k
            perm_rows[px] = truth
        perm_labels = [input_labels[old_k] for old_k in perm]

        methods = {}
        for meth in ("active", "pairs", "random"):
            methods[meth] = _evaluate_method_on_grid(perm_rows, n, m, method=meth, seed=seed)

        active_128 = methods["active"]["checkpoints"]["128"]
        certified = (active_128["wrong_vectors"] == 0)
        rendered_rules = [
            f"{sensor_labels[j]} = {render_rule(methods['active']['final_rules'][j], perm_labels)}"
            for j in range(m)
        ]

        receipt = {
            "blender_version": disc["blender_version"],
            "build_hash": disc["build_hash"],
            "operator": disc["operator"],
            "legacy_flags": disc["legacy_flags"],
            "live_flags": disc["live_flags"],
            "unknown_flags": disc["unknown_flags"],
            "blindness": disc["blindness"],
            "rna_properties_inspected": {k: len(v) for k, v in disc["rna_inventory"].items()},
            "sensor_discovery": selection,
            "grid_size": len(rows),
            "input_count": n,
            "sensor_count": m,
            "seed": seed,
            "methods": {
                k: v["checkpoints"] for k, v in methods.items()
            },
            "active_rendered_rules": rendered_rules,
            "certified": certified,
            "elapsed_seconds": round(time.perf_counter() - t0, 3),
        }
        receipt_path = out_dir / "sensor_discovery_receipt.json"
        receipt_path.write_bytes((json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"))

        if not certified:
            raise ValueError(f"Sensor-discovery active learner failed certification: {active_128}")

        # Emit certified OSC v0.2 cartridge containing BOTH legacy + newly invented sensor rules!
        src = tmp / "cartridge_src"
        (src / "cards").mkdir(parents=True)
        ver = disc["blender_version"]
        header = {
            "spec_version": "0.2",
            "publisher": formats.slug(publisher),
            "name": "blender-sensor-discovery",
            "version": version,
            "sdk_target": f"Blender {ver}",
            "domain": "blender_bpy",
            "license": "Apache-2.0",
            "capabilities": ["bmesh_modeling", "active_probed_rules", "autonomous_sensor_discovery"],
        }
        card_body = (
            f"Autonomously discovered & certified against Blender {ver} "
            f"(128 active probes, {len(rows)}/{len(rows)} exhaustive checks, 0 errors).\n"
            f"Detected unplanned control `{target_flag}` invisible to legacy face-count sensor "
            f"(0/16 legacy witnesses), scanned {selection['total_predicates_scanned']} generic RNA predicates "
            f"without name hints, and synthesized sensor `{sensor_labels[1]}`.\n"
            "Certified Boolean laws:\n"
            + "\n".join(f"- {ln}" for ln in rendered_rules)
        )
        card = {
            "id": "blender_tris_to_quads_sensor_discovered",
            "domain": "blender_bpy",
            "kind": "api_rule",
            "title": f"Blender {ver} tris_convert_to_quads Autonomous Sensor-Discovered Rules",
            "content": card_body,
            "symbols": ["bpy.ops.mesh.tris_convert_to_quads", *disc["live_flags"], f"{selection['selected_domain']}.{selection['selected_property']}"],
            "source_file": "",
            "line_start": 1,
            "line_end": 1,
            "tags": ["blender", "active_probe", "sensor_discovery", "live_binary_probed"],
        }
        (src / "cartridge.json").write_bytes((json.dumps(header, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        (src / "cards" / "api_cards.jsonl").write_bytes(
            (json.dumps(card, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        )
        zip_path = out_dir / f"blender-sensor-discovery-{version}.cartridge.zip"
        zip_sha = formats.build(src, zip_path)

    return {
        "ok": True,
        "archive": str(zip_path),
        "sha256": zip_sha,
        "receipt": str(receipt_path),
        "receipt_sha256": formats.sha(receipt_path),
        "summary": receipt,
    }
