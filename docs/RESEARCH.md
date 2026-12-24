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
