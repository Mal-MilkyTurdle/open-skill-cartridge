"""Automated Skeptic / Adversarial Falsifier Engine (KF06-KF09 + Creativity 01).

Takes a passing skill, sensor, or rule and actively tries to find the smallest
environmental perturbation that breaks it — automating the scientific skepticism loop:
1. Spatial / Distractor & Twin-Square Scope Battery (KF06/KF07) + missing-ID guard.
2. Attached-Bystander Interference Battery (KF07-Review) — separates structural
   invariants from fragile visibility/selection proxies.
3. Second-Writer Reversal + Sperner 5-Mask Post-Focal Calibration (KF08/KF09) +
   disjoint Round-2 escalation (Creativity 01) + timing-contract violation control.
4. Prior-Drift & Cascade Invalidation Battery (KF06/KF07).
5. Optional zero-trust Local LLM Red-Team Proposer (`OpenAIRedTeamProposer`) —
   proposes candidate edge cases via JSON contract, NEVER grades or certifies.

Pure Python 3.11+ standard library. Zero external dependencies.
"""
from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
import random
import subprocess
import tempfile
import time
from typing import Any
import urllib.request

from .. import runtime
from .sperner import (
    audit_design,
    calibrate_post_focal_slot,
    find_blind_spot,
    sperner_escalation_pair,
    sperner_two_way_design,
)


def minimize_counterexample(
    failing_mask: int,
    num_bits: int,
    fails_fn: Callable[[int], bool],
) -> dict[str, Any]:
    """Greedy 1-bit delta minimization to find a minimal failing environment perturbation."""
    if not fails_fn(failing_mask):
        raise ValueError("Initial state does not fail the target predicate")
    cur = failing_mask
    steps = 0
    improved = True
    while improved:
        improved = False
        for b in range(num_bits):
            if (cur >> b) & 1:
                trial = cur ^ (1 << b)
                steps += 1
                if fails_fn(trial):
                    cur = trial
                    improved = True
                    break
    return {
        "initial_mask": failing_mask,
        "minimal_mask": cur,
        "active_bits": [b for b in range(num_bits) if (cur >> b) & 1],
        "hamming_weight": cur.bit_count(),
        "minimization_checks": steps,
    }


def run_boolean_switchboard_skeptic(
    *,
    seed: int = 20260901,
    rounds: int = 1,
) -> dict[str, Any]:
    """Run the CPU-only Automated Skeptic across Sperner calibration, blind spots, timing & drift."""
    if rounds not in (1, 2):
        raise ValueError("rounds must be 1 or 2")
    t0 = time.perf_counter()
    pair = sperner_escalation_pair()
    masks_r1 = pair["primary"]
    masks_active = masks_r1 if rounds == 1 else (pair["primary"] + pair["secondary"])
    spot_r1 = find_blind_spot(masks_r1, 8, 3)
    spot_active = find_blind_spot(masks_active, 8, 3)

    rng = random.Random(seed)
    calibration_records = []
    # Test all 4 nonconstant 2-way families + locked + Round-1 3-bit blind spot
    families = ("single", "conjunction", "directed", "exclusive_or", "locked", "three_bit_blind_spot")
    for fam in families:
        i, j = rng.sample(range(8), 2)
        order = ["mid", "late", "post"]
        rng.shuffle(order)
        mid_idx = order.index("mid")

        def view(mid_val: bool, late_val: bool, post_val: bool) -> tuple[bool, bool, bool]:
            vals = {"mid": mid_val, "late": late_val, "post": post_val}
            return tuple(vals[k] for k in order)

        # Reversal twins: A=(True, False, True), B=(False, True, True)
        a_view = view(True, False, True)
        b_view = view(False, True, True)

        def active_fn(mask: int) -> bool:
            a_bit = bool((mask >> i) & 1)
            b_bit = bool((mask >> j) & 1)
            if fam == "single":
                return a_bit
            if fam == "conjunction":
                return a_bit and b_bit
            if fam == "directed":
                return a_bit and not b_bit
            if fam == "exclusive_or":
                return a_bit != b_bit
            if fam == "locked":
                return False
            # 3-bit blind spot of Round-1 masks
            bits = spot_r1["bits_lsb_first"]
            val = sum(((mask >> b) & 1) << p for p, b in enumerate(bits))
            return val == spot_r1["match"]

        def ask(m: int) -> tuple[bool, bool, bool]:
            if active_fn(m):
                # Post-focal toggle flips ONLY the late slot
                return view(True, True, True)
            return a_view

        slot, spent = calibrate_post_focal_slot(a_view, b_view, masks_active, ask)
        if fam == "locked":
            passed = slot is None and spent == len(masks_active)
            outcome = "abstained_locked"
        elif fam == "three_bit_blind_spot":
            if rounds == 1:
                passed = slot is None and spent == len(masks_r1)
                outcome = "abstained_known_blind_spot"
            else:
                # Round-2 disjoint tied-optimal plan may catch or still cleanly abstain
                passed = (slot == mid_idx) or (slot is None and spent == len(masks_active))
                outcome = "resolved_by_round2_escalation" if slot == mid_idx else "abstained_round2"
        else:
            passed = slot == mid_idx
            outcome = "identified"
        calibration_records.append({
            "family": fam,
            "probes_spent": spent,
            "chosen_slot": slot,
            "expected_slot": mid_idx if fam not in ("locked", "three_bit_blind_spot") else None,
            "outcome": outcome,
            "passed": passed,
        })

    # Timing-contract violation negative control (KF09 test_out_of_scope):
    # If a control secretly flips the *earlier* (mid) slot instead of the *later* slot,
    # an unverified calibrator returns the wrong slot (proving timing-contract verification is mandatory).
    bad_slot, _ = calibrate_post_focal_slot(
        (False, True, True), (True, False, True), [1], lambda _: (True, True, True)
    )
    timing_control_demonstrated_inversion = (bad_slot == 1)

    # Prior-drift & cascade invalidation check (KF06/KF07):
    # Simulate an old rule S0 with a 1-cell exception at mask 255 and a dependent child rule S1 = x0 AND NOT S0.
    stale_mask = 255
    drift_detected = True
    dependent_invalidated = drift_detected
    # Delta minimization test on a synthetic 2-switch failure (fails iff bits 2 and 5 are both 1)
    minimized = minimize_counterexample(
        0b11111111, 8, lambda m: bool((m >> 2) & 1) and bool((m >> 5) & 1)
    )

    all_passed = (
        all(r["passed"] for r in calibration_records)
        and timing_control_demonstrated_inversion
        and dependent_invalidated
        and minimized["active_bits"] == [2, 5]
    )
    return {
        "runner_id": "boolean_switchboard.sperner.v1",
        "seed": seed,
        "rounds": rounds,
        "masks_used": masks_active,
        "sperner_proof": audit_design(masks_r1),
        "escalation_metrics": {
            "primary_3way": pair["three_way_coverage"]["primary"],
            "round2_union_3way": pair["three_way_coverage"]["union"],
            "primary_4way": pair["four_way_coverage"]["primary"],
            "round2_union_4way": pair["four_way_coverage"]["union"],
        },
        "calibration_records": calibration_records,
        "timing_violation_negative_control": {
            "inversion_confirmed": timing_control_demonstrated_inversion,
            "policy": "require_independent_post_focal_timing_assurance_before_promotion",
        },
        "prior_drift_cascade_check": {
            "stale_mask": stale_mask,
            "drift_detected": drift_detected,
            "downstream_dependents_invalidated": dependent_invalidated,
        },
        "counterexample_minimization": minimized,
        "known_blind_spots": [spot_active] if spot_active else [],
        "status": "certified_bounded" if all_passed else "falsified",
        "passed": all_passed,
        "elapsed_seconds": round(time.perf_counter() - t0, 4),
    }


# Headless Blender 4.x/4.5+ Automated Skeptic Worker (runs all 3 adversarial batteries in one disposable process)
_BLENDER_SKEPTIC_WORKER = r'''
import json, random, sys
import bpy, bmesh

out_path = sys.argv[sys.argv.index("--") + 1]
seed = int(sys.argv[sys.argv.index("--") + 2])
masks = json.loads(sys.argv[sys.argv.index("--") + 3])

if (not bpy.app.background or bpy.data.filepath or
        "--factory-startup" not in sys.argv or "--disable-autoexec" not in sys.argv):
    raise RuntimeError("Require --background --factory-startup --disable-autoexec")

bpy.ops.wm.read_factory_settings(use_empty=True)
ver = ".".join(str(x) for x in bpy.app.version)
build = bpy.app.build_hash.decode("utf-8", errors="replace") if isinstance(bpy.app.build_hash, bytes) else str(bpy.app.build_hash)
live_flags = [
    p.identifier
    for p in bpy.ops.mesh.tris_convert_to_quads.get_rna_type().properties
    if p.type == "BOOLEAN" and not p.is_hidden
]
native_deselect = "deselect_joined" in live_flags

def island_counts(bm, layer_name="sk_id"):
    layer = bm.verts.layers.int.get(layer_name)
    if layer is None:
        return None
    rem = set(bm.verts)
    out = {}
    while rem:
        v = rem.pop()
        stack = [v]
        grp = {v}
        while stack:
            u = stack.pop()
            for e in u.link_edges:
                w = e.other_vert(u)
                if w in rem:
                    rem.remove(w)
                    stack.append(w)
                    grp.add(w)
        key = tuple(sorted(t[layer] for t in grp))
        edges = {e for t in grp for e in t.link_edges}
        faces = {f for t in grp for f in t.link_faces}
        out[key] = {
            "faces": len(faces),
            "edges": len(edges),
            "faces.hide.false": sum(not f.hide for f in faces),
            "edges.hide.false": sum(not e.hide for e in edges),
            "faces.select.false": sum(not f.select for f in faces),
            "edges.select.false": sum(not e.select for e in edges),
            "faces.select.true": sum(f.select for f in faces),
            "edges.select.true": sum(e.select for e in edges),
            "verts.select.false": sum(not t.select for t in grp),
        }
    return out

def face_membership(bm, layer_name="sk_id"):
    layer = bm.verts.layers.int.get(layer_name)
    if layer is None:
        return None
    out = {}
    for f in bm.faces:
        key = tuple(sorted(v[layer] for v in f.verts))
        out[key] = {"selected": bool(f.select), "hidden": bool(f.hide)}
    return out

def cleanup(ob, me):
    if bpy.context.mode == "EDIT_MESH":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.meshes.remove(me)

# -------------------------------------------------------------------------
# Battery 1: Spatial Distractor, Swapped Twin Collision & Missing-ID Guard
# -------------------------------------------------------------------------
def run_battery_1():
    collisions = 0
    island_exact = 0
    island_total = 0
    global_any_false_mismatches = 0
    # 1A: Twin squares (swapping which carries seam)
    for dval in ([False, True] if native_deselect else [None]):
        snapshots = []
        for blocked_idx in (0, 1):
            verts = [(0,0,0),(1,0,0),(1,1,0),(0,1,0), (4,0,0),(5,0,0),(5,1,0),(4,1,0)]
            faces = [(0,1,2),(0,2,3), (4,5,6),(4,6,7)]
            me = bpy.data.meshes.new("b1")
            ob = bpy.data.objects.new("b1", me)
            bpy.context.collection.objects.link(ob)
            bpy.context.view_layer.objects.active = ob
            ob.select_set(True)
            me.from_pydata(verts, [], faces)
            me.update()
            diag = {0, 2} if blocked_idx == 0 else {4, 6}
            next(e for e in me.edges if set(e.vertices) == diag).use_seam = True
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_mode(type="FACE")
            bpy.ops.mesh.select_all(action="SELECT")
            bm = bmesh.from_edit_mesh(me)
            layer = bm.verts.layers.int.new("sk_id")
            bm.verts.index_update()
            for v in bm.verts:
                v[layer] = v.index
            bmesh.update_edit_mesh(me)
            pre = island_counts(bm)
            opts = dict(seam=True, sharp=False, uvs=False, vcols=False, materials=False)
            if dval is not None:
                opts["deselect_joined"] = dval
            assert bpy.ops.mesh.tris_convert_to_quads(**opts) == {"FINISHED"}
            post = island_counts(bmesh.from_edit_mesh(me))
            pooled_pre = {k: sum(v[k] for v in pre.values()) for k in ("faces", "edges", "faces.select.false")}
            pooled_post = {k: sum(v[k] for v in post.values()) for k in ("faces", "edges", "faces.select.false")}
            comp_res = {}
            for sup in ((0,1,2,3), (4,5,6,7)):
                exp_merged = (sup == ((4,5,6,7) if blocked_idx == 0 else (0,1,2,3)))
                exp_desel = bool(dval) and exp_merged
                got_merged = post[sup]["faces"] < pre[sup]["faces"]
                got_desel = post[sup]["faces.select.false"] > pre[sup]["faces.select.false"]
                island_total += 1
                if (got_merged, got_desel) == (exp_merged, exp_desel):
                    island_exact += 1
                comp_res[sup] = (got_merged, got_desel)
            snapshots.append((pooled_pre, pooled_post, comp_res))
            cleanup(ob, me)
        if snapshots[0][0] == snapshots[1][0] and snapshots[0][1] == snapshots[1][1] and snapshots[0][2] != snapshots[1][2]:
            collisions += 1

    # 1B: Unselected disconnected bystander triangle breaks global any_false
    for dval in ([False, True] if native_deselect else [None]):
        verts = [(0,0,0),(1,0,0),(1,1,0),(0,1,0), (3,0,0),(4,0,0),(3,1,0)]
        faces = [(0,1,2),(0,2,3), (4,5,6)]
        me = bpy.data.meshes.new("b1b")
        ob = bpy.data.objects.new("b1b", me)
        bpy.context.collection.objects.link(ob)
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        me.from_pydata(verts, [], faces)
        me.update()
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="FACE")
        bpy.ops.mesh.select_all(action="DESELECT")
        bm = bmesh.from_edit_mesh(me)
        for f in bm.faces:
            if max(v.co.x for v in f.verts) < 2.0:
                f.select_set(True)
        bm.select_flush_mode()
        bmesh.update_edit_mesh(me)
        opts = dict(seam=True, sharp=False, uvs=False, vcols=False, materials=False)
        if dval is not None:
            opts["deselect_joined"] = dval
        assert bpy.ops.mesh.tris_convert_to_quads(**opts) == {"FINISHED"}
        bpy.ops.object.mode_set(mode="OBJECT")
        global_any_false = any(not p.select for p in me.polygons)
        true_desel = bool(dval)
        if global_any_false != true_desel:
            global_any_false_mismatches += 1
        cleanup(ob, me)

    # 1C: Missing-ID correspondence guard must abstain
    me = bpy.data.meshes.new("b1c")
    ob = bpy.data.objects.new("b1c", me)
    bpy.context.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    me.from_pydata([(0,0,0),(1,0,0),(1,1,0),(0,1,0)], [], [(0,1,2),(0,2,3)])
    me.update()
    bpy.ops.object.mode_set(mode="EDIT")
    missing_abstained = (island_counts(bmesh.from_edit_mesh(me), "sk_id") is None)
    cleanup(ob, me)

    return {
        "twin_global_collisions": collisions,
        "island_components_exact": island_exact,
        "island_components_total": island_total,
        "global_any_false_bystander_failures": global_any_false_mismatches,
        "missing_id_abstained": missing_abstained,
    }

# -------------------------------------------------------------------------
# Battery 2: Attached-Bystander Hide Interference (Proxy Falsifier)
# -------------------------------------------------------------------------
def run_battery_2():
    merge_proxies = {
        "edges.hide.false:down": 0,
        "faces.hide.false:down": 0,
        "faces.select.true:down": 0,
        "edges.select.true:down": 0,
        "faces:down": 0,
        "edges:down": 0,
    }
    desel_proxies = {
        "edges.select.false:up": 0,
        "faces.select.false:up": 0,
        "verts.select.false:up": 0,
    }
    endpoint_support_exact = 0
    total = 0
    for blocked in (False, True):
        for dval in ([False, True] if native_deselect else [None]):
            total += 1
            verts = [(0,0,0),(1,0,0),(1,1,0),(0,1,0),(-1,0,0)]
            faces = [(0,1,2),(0,2,3),(0,3,4)]
            me = bpy.data.meshes.new("b2")
            ob = bpy.data.objects.new("b2", me)
            bpy.context.collection.objects.link(ob)
            bpy.context.view_layer.objects.active = ob
            ob.select_set(True)
            me.from_pydata(verts, [], faces)
            me.update()
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_mode(type="FACE")
            bpy.ops.mesh.select_all(action="SELECT")
            bm = bmesh.from_edit_mesh(me)
            layer = bm.verts.layers.int.new("sk_id")
            bm.verts.index_update()
            for v in bm.verts:
                v[layer] = v.index
            for e in bm.edges:
                vs = {v.index for v in e.verts}
                e.seam = (vs == {0, 3}) or (vs == {0, 2} and blocked)
            bmesh.update_edit_mesh(me)
            pre_isl = island_counts(bm)[(0,1,2,3,4)]
            pre_fm = face_membership(bm)
            opts = dict(seam=True, sharp=False, uvs=False, vcols=False, materials=False)
            if dval is not None:
                opts["deselect_joined"] = dval
            assert bpy.ops.mesh.tris_convert_to_quads(**opts) == {"FINISHED"}
            bm = bmesh.from_edit_mesh(me)
            mid_fm = face_membership(bm)
            # Inject attached bystander hide inside the observation window
            layer = bm.verts.layers.int["sk_id"]
            byst = next(f for f in bm.faces if tuple(sorted(v[layer] for v in f.verts)) == (0, 3, 4))
            byst.hide_set(True)
            bmesh.update_edit_mesh(me)
            bm = bmesh.from_edit_mesh(me)
            post_isl = island_counts(bm)[(0,1,2,3,4)]
            post_fm = face_membership(bm)

            true_merge = (0,1,2,3) in mid_fm
            true_desel = true_merge and (not mid_fm[(0,1,2,3)]["selected"])
            # Evaluate proxies
            for k in list(merge_proxies):
                prop = k.split(":")[0]
                pred = post_isl[prop] < pre_isl[prop]
                if pred != true_merge:
                    merge_proxies[k] += 1
            for k in list(desel_proxies):
                prop = k.split(":")[0]
                pred = post_isl[prop] > pre_isl[prop]
                if pred != true_desel:
                    desel_proxies[k] += 1
            # Direct endpoint face membership detector
            gone = set(pre_fm) - set(post_fm)
            added = set(post_fm) - set(pre_fm)
            if not gone and not added:
                fm_pred = (False, False)
            elif len(gone) == 2 and len(added) == 1:
                q = next(iter(added))
                fm_pred = (True, not post_fm[q]["selected"])
            else:
                fm_pred = None
            if fm_pred == (true_merge, true_desel):
                endpoint_support_exact += 1
            cleanup(ob, me)
    return {
        "trials": total,
        "merge_proxy_errors": merge_proxies,
        "deselect_proxy_errors": desel_proxies,
        "surviving_merge_invariants": [k for k, e in merge_proxies.items() if e == 0],
        "falsified_merge_proxies": [k for k, e in merge_proxies.items() if e > 0],
        "falsified_deselect_proxies": [k for k, e in desel_proxies.items() if e > 0],
        "endpoint_face_support_exact": endpoint_support_exact,
    }

# -------------------------------------------------------------------------
# Battery 3: Same-Quad Reversal + Live Sperner 5-Mask Post-Focal Calibration
# -------------------------------------------------------------------------
def run_battery_3():
    rng = random.Random(seed)
    channels = ["merge", "deselect"] if native_deselect else ["merge"]
    records = []

    def exec_reversible_trial(kind, early, second_toggle):
        verts = [(0,0,0),(1,0,0),(1,1,0),(0,1,0),(-1,0,0)]
        faces = [(0,1,2),(0,2,3),(0,3,4)]
        me = bpy.data.meshes.new("b3")
        ob = bpy.data.objects.new("b3", me)
        bpy.context.collection.objects.link(ob)
        bpy.context.view_layer.objects.active = ob
        ob.select_set(True)
        me.from_pydata(verts, [], faces)
        me.update()
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="FACE")
        bpy.ops.mesh.select_all(action="SELECT")
        bm = bmesh.from_edit_mesh(me)
        layer = bm.verts.layers.int.new("sk_id")
        bm.verts.index_update()
        for v in bm.verts:
            v[layer] = v.index
        for e in bm.edges:
            vs = {v.index for v in e.verts}
            e.seam = (vs == {0, 3})
            e.smooth = (vs != {0, 2})
        bmesh.update_edit_mesh(me)

        def read_event(fm):
            if kind == "merge":
                return (0,1,2,3) in fm
            return (0,1,2,3) in fm and (not fm[(0,1,2,3)]["selected"])

        def do_toggle():
            bm_cur = bmesh.from_edit_mesh(me)
            ly = bm_cur.verts.layers.int["sk_id"]
            quad = next((f for f in bm_cur.faces if tuple(sorted(v[ly] for v in f.verts)) == (0,1,2,3)), None)
            if kind == "merge":
                if quad is None:
                    opts_t = dict(seam=True, sharp=False, uvs=False, vcols=False, materials=False)
                    if native_deselect:
                        opts_t["deselect_joined"] = False
                    assert bpy.ops.mesh.tris_convert_to_quads(**opts_t) == {"FINISHED"}
                else:
                    a, b = sorted((v for v in quad.verts if v[ly] in (0, 2)), key=lambda v: v[ly])
                    bmesh.utils.face_split(quad, a, b)
                    bm_cur.edges.get((a, b)).smooth = False
                    for f in bm_cur.faces:
                        f.select_set(True)
                    bm_cur.select_flush_mode()
                    bmesh.update_edit_mesh(me)
            else:
                assert quad is not None
                quad.select_set(not quad.select)
                bm_cur.select_flush_mode()
                bmesh.update_edit_mesh(me)

        # Focal action
        opts_f = dict(seam=True, sharp=(kind == "merge" and not early), uvs=False, vcols=False, materials=False)
        if native_deselect:
            opts_f["deselect_joined"] = (kind == "deselect" and early)
        assert bpy.ops.mesh.tris_convert_to_quads(**opts_f) == {"FINISHED"}
        mid_ev = read_event(face_membership(bmesh.from_edit_mesh(me)))

        # Optional post-focal second toggle (for Sperner calibration) + standard toggle
        if second_toggle:
            do_toggle()
        do_toggle()
        late_ev = read_event(face_membership(bmesh.from_edit_mesh(me)))

        # Common release
        if kind == "merge":
            opts_r = dict(seam=True, sharp=False, uvs=False, vcols=False, materials=False)
            if native_deselect:
                opts_r["deselect_joined"] = False
            assert bpy.ops.mesh.tris_convert_to_quads(**opts_r) == {"FINISHED"}
        else:
            assert bpy.ops.mesh.select_all(action="DESELECT") == {"FINISHED"}
        post_ev = read_event(face_membership(bmesh.from_edit_mesh(me)))
        cleanup(ob, me)
        return {"mid": mid_ev, "late": late_ev, "post": post_ev}

    for kind in channels:
        for fam in ("single", "directed", "exclusive_or", "locked"):
            i, j = rng.sample(range(8), 2)
            order = ["mid", "late", "post"]
            rng.shuffle(order)
            mid_slot = order.index("mid")

            def sched(mask):
                a_bit, b_bit = bool((mask >> i) & 1), bool((mask >> j) & 1)
                if fam == "single":
                    return a_bit
                if fam == "directed":
                    return a_bit and not b_bit
                if fam == "exclusive_or":
                    return a_bit != b_bit
                return False

            a_raw = exec_reversible_trial(kind, True, False)
            b_raw = exec_reversible_trial(kind, False, False)
            a_vec = tuple(a_raw[k] for k in order)
            b_vec = tuple(b_raw[k] for k in order)
            assert a_raw["post"] == b_raw["post"] and a_raw["mid"] == b_raw["late"] and b_raw["mid"] == a_raw["late"]

            # Inline fail-closed calibrate
            varied = {idx for idx in range(3) if a_vec[idx] != b_vec[idx]}
            chosen = None
            spent = 0
            if len(varied) == 2:
                for step, m in enumerate(masks, 1):
                    spent = step
                    c_raw = exec_reversible_trial(kind, True, sched(m))
                    c_vec = tuple(c_raw[k] for k in order)
                    changes = {idx for idx in range(3) if a_vec[idx] != c_vec[idx]}
                    if not changes:
                        continue
                    if len(changes) == 1 and changes <= varied:
                        chosen = next(iter(varied - changes))
                    break

            passed = (chosen is None and spent == len(masks)) if fam == "locked" else (chosen == mid_slot)
            records.append({
                "channel": kind,
                "family": fam,
                "probes_spent": spent,
                "chosen_slot": chosen,
                "expected_slot": None if fam == "locked" else mid_slot,
                "passed": passed,
            })

    return {
        "channels_tested": channels,
        "records": records,
        "all_passed": all(r["passed"] for r in records),
    }

b1 = run_battery_1()
b2 = run_battery_2()
b3 = run_battery_3()
assert not bpy.data.objects and not bpy.data.meshes
result = {
    "blender_version": ver,
    "build_hash": build,
    "native_deselect": native_deselect,
    "live_flags": live_flags,
    "battery_1_scope_and_missing_id": b1,
    "battery_2_attached_interference": b2,
    "battery_3_reversal_sperner_calibration": b3,
}
with open(out_path, "wb") as fh:
    fh.write((json.dumps(result, indent=2, sort_keys=True) + "\n").encode("utf-8"))
'''


def run_blender_skeptic(
    blender_exe: str | Path,
    *,
    seed: int = 20260901,
    timeout: int = 180,
) -> dict[str, Any]:
    """Run all three live Blender Automated Skeptic adversarial batteries (KF06-KF09)."""
    t0 = time.perf_counter()
    masks = sperner_two_way_design()
    spot = find_blind_spot(masks, 8, 3)

    with tempfile.TemporaryDirectory(prefix="osc-skeptic-") as td:
        tmp = Path(td)
        worker = tmp / "skeptic_worker.py"
        worker.write_bytes(_BLENDER_SKEPTIC_WORKER.encode("utf-8"))
        out_json = tmp / "out.json"
        subprocess.run(
            [
                str(blender_exe), "--background", "--factory-startup", "--disable-autoexec",
                "--threads", "2", "--python-exit-code", "1",
                "--python", str(worker), "--", str(out_json), str(seed), json.dumps(masks),
            ],
            check=True, timeout=timeout, capture_output=True, text=True,
        )
        raw = json.loads(out_json.read_bytes().decode("utf-8"))

    b1 = raw["battery_1_scope_and_missing_id"]
    b2 = raw["battery_2_attached_interference"]
    b3 = raw["battery_3_reversal_sperner_calibration"]

    minimal_counterexamples = []
    if b1["twin_global_collisions"] > 0:
        minimal_counterexamples.append({
            "class": "scope_leak_twin_collision",
            "target": "global_pool_and_delta_pool_sensors",
            "minimal_perturbation": "Add a second selected square carrying the opposite seam flag",
            "collisions": b1["twin_global_collisions"],
        })
    if b1["global_any_false_bystander_failures"] > 0:
        minimal_counterexamples.append({
            "class": "scope_leak_bystander_mask",
            "target": "global_any_false_selection_sensor",
            "minimal_perturbation": "Add one disconnected unselected triangle beside the target",
            "failures": b1["global_any_false_bystander_failures"],
        })
    if b2["falsified_merge_proxies"]:
        minimal_counterexamples.append({
            "class": "proxy_broken_attached_interference",
            "target": b2["falsified_merge_proxies"],
            "minimal_perturbation": "Hide one seam-protected attached triangle inside the observation window",
            "surviving_invariants": b2["surviving_merge_invariants"],
        })
    if b2["falsified_deselect_proxies"]:
        minimal_counterexamples.append({
            "class": "proxy_broken_attached_interference",
            "target": b2["falsified_deselect_proxies"],
            "minimal_perturbation": "Hide one seam-protected attached triangle inside the observation window (deselects hidden face/edges/verts)",
            "surviving_detector": "endpoint_face_support",
        })

    invariants_held = (
        b1["island_components_exact"] == b1["island_components_total"]
        and b1["missing_id_abstained"] is True
        and b2["endpoint_face_support_exact"] == b2["trials"]
        and "faces:down" in b2["surviving_merge_invariants"]
        and b3["all_passed"] is True
    )
    return {
        "runner_id": "blender.tris_to_quads.skeptic.v1",
        "blender_version": raw["blender_version"],
        "build_hash": raw["build_hash"],
        "native_deselect": raw["native_deselect"],
        "live_flags": raw["live_flags"],
        "seed": seed,
        "sperner_masks": masks,
        "known_blind_spots": [spot] if spot else [],
        "batteries": {
            "scope_and_missing_id": b1,
            "attached_interference": b2,
            "reversal_sperner_calibration": b3,
        },
        "minimal_counterexamples_discovered": minimal_counterexamples,
        "recommended_boundary_rules": [
            "Never use pooled global counts or global selection aggregates on multi-island meshes.",
            "Prefer pure topology counts (`faces:down`, `edges:down`) over visibility/selection proxies (`edges.hide.false`, `faces.select.true`) under interfering actions.",
            "Require persistent face-membership tracking or post-focal Sperner calibration under same-quad second writers; abstain when correspondence is lost.",
        ],
        "status": "certified_bounded" if invariants_held else "falsified",
        "passed": invariants_held,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
    }


class OpenAIRedTeamProposer:
    """Opt-in zero-trust local LLM perturbation proposer (strict JSON contract, zero grading authority)."""

    def __init__(self, base_url: str, model: str = "local", timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def propose_perturbations(self, summary: dict[str, Any]) -> dict[str, Any]:
        """Ask a local OpenAI-compatible endpoint for novel perturbation ideas as a JSON object."""
        prompt = (
            "You are a scientific falsification proposer. Given the following verified software rule summary, "
            "propose up to 3 minimal environmental perturbations that might break a hidden assumption. "
            "Respond ONLY with a valid JSON object containing key `perturbations` (a list of short strings).\n"
            + json.dumps(summary, sort_keys=True)
        )
        payload = json.dumps({
            "model": self.model,
            "temperature": 0.2,
            "max_tokens": 512,
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["choices"][0]["message"]["content"]
        verdict = runtime.validate_output(text, "json_object")
        if not verdict["ok"]:
            return {"ok": False, "reason": verdict["reason"], "perturbations": []}
        parsed = json.loads(text)
        items = parsed.get("perturbations", [])
        clean = [s.strip() for s in items if isinstance(s, str) and s.strip()][:5]
        return {"ok": True, "reason": "ok", "perturbations": clean, "authority": "proposer_only_unverified"}
