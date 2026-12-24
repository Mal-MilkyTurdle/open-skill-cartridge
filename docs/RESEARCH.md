# Empirical Research Foundation

Open Skill Cartridge (`osc-skillpm`) was designed directly around empirical findings from a multi-month local-AI experimentation series (`Kung Fu 01–05`, `Blender-Barrier-Probe`, and `Blender-Barrier-Transfer`), executed on consumer hardware (RTX 5080 `16 GB` + `64 GB` RAM, Blender `4.5.2 LTS`) with strict separation between integrity checks and behavioral evaluation.

---

## 1. Cross-Architecture Card Transfer (`Blender-Barrier-Transfer`, 216 Calls × 3 Architectures)

Using the identical, cryptographically pinned OSC v0.2 cartridges (`manual v1.1.0` and `machine-probed 4.5.2`), three completely different model architectures were evaluated at `temperature = 0` (`max_tokens = 1,536`, `llama.cpp b13656`, zero fine-tuning):

| Model | Architecture | Arm `A` (No Barrier Card) | Arm `B` (Handwritten) | Arm `C` (**Machine-Probed**) | `C vs A` (W/L) | `C vs B` (W/L) | Opaque Twins `X & Y` (`/36`) | Stale `X` on `Y` |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **Inkling 2 Mini** | Looped MoE (`26.4B / 3.4B`) | `10 / 48` | `47 / 48` | **`45 / 48`** | **`+35 / 0`** | `+1 / −3` | **`35 / 36` (`97.2%`)** | `0 / 36` |
| **`Qwen4-35B-A3B`** | Hybrid MoE + PLE (`35B / 3.8B`, `effort=low`) | `24 / 48` | `43 / 48` | **`40 / 48`** | **`+19 / −3`** | `+2 / −5` | **`27 / 36` (`75.0%`)** | `0 / 36` |
| **`Qwen3.5-4B`** | Dense Multimodal (`4B`, `2.71 GiB`) | `8 / 48` | `31 / 48` | **`41 / 48`** | **`+33 / 0`** | **`+11 / −1`** | **`10 / 36`** (`31/31` completed!) | `0 / 36` |

### Key Takeaways
1. **Cards are genuinely cross-architecture and accelerate reasoning models:** Mounting the machine-probed `4.5.2` card cut median generated tokens by `−463` on Inkling (`10/10` joint solves lower), `−84.6%` mean tokens (`384 → 59`) on `Qwen4-35B-A3B`, and `−44.9%` (`635 → 350`) on `Qwen3.5-4B`.
2. **Concise machine-probed cards can outperform human-authored prose on small models:** On `Qwen3.5-4B`, the compact probed card (`C`) beat the longer handwritten card (`B`) by `+11 / −1` (`41/48` vs `31/48`) and eliminated all `8` cap truncations (`8 → 0`).
3. **Counterfactual opaque twins prove dynamic card reading:** When switches were renamed to `dax`, `kiv`, `zup` and cyclically permuted between `X` and `Y` (making stale memorization score `0 / 36`), Inkling solved **`35 / 36`** pairs on both sides, `Qwen4-35B-A3B` solved **`27 / 36`** (`33/36` on `Y`), and `Qwen3.5-4B` achieved **`100%` conditional accuracy** (`17/17` on `X`, `14/14` on `Y`) whenever it finished within the token cap.

---

## 2. Why `output_contract` Gating Exists (Negative Results Preserved!)

- **Small-model reflex bleed (`Kung Fu 01`):** Mounting a `script_block`-trained LoRA reflex onto strict bare `json_array` tasks increased schema errors `6×` (`3 → 18`) via double-bracket wrapping (`[["a", "b"]]`), whereas cards alone won (`13/48` vs `8–10/48`) at nearly half the latency. Gating optional reflexes by exact `(base_model_id, base_revision, output_contract)` eliminates format bleed while preserving **`276 / 276` bit-exact reversibility** on mount/unmount.
- **Small-model card distraction (`Cards → Base`):** On compact dense 4B models (`Qwen3-4B`), verbose cards occasionally distracted strict JSON output; retrying once without cards (`Subtract-Before-Add`) recovered format compliance with zero extra training. Across larger reasoning models (`Inkling 2 Mini`, `Mistral 5 Nano`), card distraction dropped to near-zero (`0–1 / 48`).
- **Schema drift happens in real minor releases (`Kung Fu 05` catch):** Between Blender `4.3.2` and `4.5.2 LTS`, `bpy.ops.mesh.tris_convert_to_quads` gained a 6th non-hidden boolean property (`deselect_joined`). Hardcoding `len(flags) == 5` tripped on `4.5.2`, demonstrating why `skillpm.probers` inspects live operator schemas dynamically and pins explicit `sdk_target` versions.

---

## 3. Autonomous Software Probing (`Blender-Barrier-Probe` & `Kung Fu 05`)

- **Blender `4.5.2 LTS` self-probing:** `4` discovery calls + `12` independent validation calls (`96 / 96` exact geometry checks; best wrong permutation `80 / 96`), producing byte-identical OSC v0.2 cartridges across independent clean rebuilds with zero LLM involvement.
- **Active curiosity vs. fixed checklists (`Kung Fu 05`):** On a hidden 10-bit mechanical theatre with a four-way mechanical jam interaction, disagreement-driven active experimentation achieved **`0` errors across `3,072` states** (`128` probes/op), compared with `52` errors for fixed pairwise checklists and `74` errors for random exploration using the identical rule learner.

---

## 4. Autonomous Observability Deficit & Sensor Discovery (`Kung Fu 06` Prototype on Live Blender `4.5.2 LTS`)

When Blender `4.5.2 LTS` introduced `deselect_joined` as a 6th visible boolean flag on `bpy.ops.mesh.tris_convert_to_quads`, `skillpm probe sensor-discovery` demonstrated end-to-end autonomous adaptation (`6.84 s`, byte-identical rebuild):

1. **Schema Drift + Blindness Proof:** Detected unknown flag `deselect_joined` and measured **`0 / 16` contrast witnesses** under the legacy `face_count` sensor (`observability_deficit = True`).
2. **Zero-Hint Generic RNA Scan:** Inspected all `36` generic boolean RNA predicates across `MeshPolygon`, `MeshEdge`, and `MeshVertex` using strictly anonymized IDs (`cand_000..cand_035`), isolating `9` contrasting predicates (all `select`) and synthesizing **`polygons.select:any_false`** (`[False, True, False, False]` across mergeable/blocked pairs).
3. **Active Learning Over All `4,096` (`2^12`) States:** Evaluated against an independent cold Blender `4.5.2` truth table (`12` shuffled inputs × `2` sensors):

| Method | `@16` Errors | `@32` Errors | **`@64` Errors** | `@128` Errors |
|---|---:|---:|---:|---:|
| **Active Curiosity** | `1,532` (`1068` / `890`) | `1,083` (`1020` / `396`) | **`0 / 4,096` (`[0, 0]`)** | **`0 / 4,096` (`[0, 0]`)** |
| Fixed Pairwise (`pairs`) | `3,124` | `3,124` | `1,724` (`324` / `1562`) | `0 / 4,096` |
| Random (`random`) | `2,010` | `840` | `504` (`0` / `504`) | `0 / 4,096` |

At just **`64` active probes (`1.56%` of the state space)**, active curiosity certified both the original 5-barrier merge law AND the exact cross-sensor causal law (`polygons.select:any_false = flag deselect_joined AND merged`) with **`0 / 4,096` errors**.

---

## 5. Scope Localization, Causal Attribution & Optimal Falsification (`Kung Fu 07–09` + `Creativity 01`)

Across `Kung Fu 07–09` on live Blender `4.5.2 LTS` (CPU-only, fresh cryptographic seeds, byte-identical repeat captures), we systematically exposed and engineered around four distinct failure modes where naive accuracy or consensus misleads:

1. **Knowledge Reuse & Prior-Drift Invalidation (`KF07`):**
   - Reusing an exact prior rule (`S0`) cut acquisition on live Blender `select_linked` (`256` states) down to `4–7` probes (`0/256` validation errors vs. `30`–`84` errors for independent child fitting on identical masks), and lowered paired coupled switchboard costs by median `−4.0` (`new_gate`) and `−6.0` (`reused_gate`).
   - Negative controls (`unary`, `one_exception`, `parent_changed`, single-entry `parent_exception`) achieved **`100%` fail-closed blocking** (`0` false reuse credit, `24/24` stale priors invalidated) — preventing imperfect priors from silently corrupting dependent child rules (as caught in KF06 where reusing an imperfect 32-probe prior introduced `177` new child errors while masking them inside joint error).
2. **Spatial Scope vs. Proxy Breakage (`KF07` & `KF07-Review`):**
   - On swapped twin-square meshes (`24/24` global aggregate collisions, `204` held-out components), per-island persistent-ID diffing scored **`204/204` (`0` errors)** and abstained **`8/8`** on erased IDs, whereas `static_pool` failed `72/204` and `delta_pool` failed `102/204`.
   - Injecting an attached-bystander `hide_set(True)` inside the observation window broke all `4` visibility/selection merge proxies (`c001, c053, c057, c148`) and all `4` island deselection proxies (`1/4` exact), while pure topology counts (`faces:down`, `edges:down`) and persistent face membership held **`4/4`**.
3. **Second-Writer Reversals & Sperner-Optimal Calibration (`KF08`, `KF08-Review`, `KF09`):**
   - Adding a reversible second writer on the *same* quad (`101` vs. `011` crossover) dropped the unordered bag-of-frames ceiling from `16/16` to **`8/16`** (`48/96` across 6 slot relabelings), while calibrated slot tracking held **`96/96` (`16/16`)**.
   - Without any clean demonstrations (`KF09`), Sperner's theorem ($\binom{4}{2} = 6 < 8$) proves `5` post-focal masks are the worst-case minimum across all `148` normalized nonconstant up-to-2-input behaviors (`[63, 230, 248, 75, 149]`, `297` total probes, mean `2.01`), achieving **`16/16` correct, `0` wrong, `4` unknown** on live Blender `4.5.2 LTS` and **`3,552/3,552`** replay identifications per channel while cleanly disclosing the exact 3-bit blind spot (`32` witnesses).
4. **Disjoint Escalation Beats Process-Only Diversity (`Creativity 01`):**
   - Enumerating all `5,400` KF09 designs (`120` tied optimal cost-`297` schedules) proved that permuting the same 5 masks for maximum timing difference adds **`0` new 3-way/4-way coverage**, whereas adding a **strictly disjoint tied-optimal Round-2 schedule** (`[252, 87, 227, 45, 154]`) expands 3-way coverage **`252 → 350 / 392`** (`+98`) and 4-way coverage **`345 → 588 / 1,050`** (`+243`). Both are built directly into `skillpm.probers.sperner` and `skillpm falsify`.
