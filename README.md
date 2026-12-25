# Open Skill Cartridge (`skillpm`)

> **`pip` for self-verifying AI software skills — portable, cryptographically pinned Memory Cards + inert declarative experiments that convert ephemeral cognitive work into reusable infrastructure across every local or cloud LLM.**
>
> ***Modify the behaviors, don't clog the context.***

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-green.svg)](pyproject.toml)
[![Spec: OSC v0.3](https://img.shields.io/badge/Spec-OSC%20v0.3-orange.svg)](spec/SPEC.md)

---

## Why Open Skill Cartridges?

Every time a software tool ships a breaking API change (Blender 3.x → 4.5, Godot 3 → 4.6, internal SDKs), LLMs hallucinate stale flags and signatures. Fine-tuning bakes facts into one fragile model checkpoint; raw RAG slices tables and code blocks in half; cloud plugins lock your data to someone else's server.

**Open Skill Cartridge (OSC v0.3)** cleanly separates four independently upgradeable layers:

| Layer | Owner | Format | Upgrade Cadence |
|---|---|---|---|
| **Intelligence** | Model developer (you choose) | `Qwen4`, `Qwen3.5`, `Inkling`, `Mistral`, Claude, etc. | Swap models anytime |
| **Software Expertise** | Software vendor / local compiler / active probe | **`.cartridge.zip`** (`cards/api_cards.jsonl`, model-agnostic) | `skillpm update` / `rollback` |
| **Project Reproducibility** | Your team / repository | **`skills.lock.json`** committed to Git | `skillpm restore` |
| **Personal Memory & Identity** | You (stays strictly local) | Private host store (`~/.osc-skills`) | Never leaves your machine |

```mermaid
flowchart LR
    A["Repo / SDK (.py, .cs, .md)"] --> C["skillpm compile"]
    B["Live App Sandbox"] --> P["skillpm probe"]
    C --> Z[".cartridge.zip (OSC v0.3)"]
    P --> Z
    Z --> F["Local or Static HTTPS Feed<br/>(SHA-256 Pin / Ed25519 Sig)"]
    F --> PM["skillpm install / update / rollback<br/>lock & restore"]
    PM --> RT["skillpm.Runtime / OpenAI Adapter / MCP"]
    RT --> M["Any Local or Cloud LLM"]
```

---

## Proven Empirical Gains (Zero Fine-Tuning Required)

On our sealed 216-call **Blender 4.5.2 `tris_convert_to_quads` Transfer & Counterfactual Opaque-Twin Benchmark** (`A` = no barrier card, `B` = handwritten card, `C` = **machine-probed Blender 4.5.2 card**; `X/Y` = renamed opaque switches `dax/kiv/zup` where prior memorization is impossible):

| Model (`llama.cpp b13656`) | Bare (`A`) | Handwritten (`B`) | **Probed Card (`C`)** | `C vs A` Gain | Token Change (`C vs A`) | **Opaque Twins Both-OK (`X & Y`)** | Stale Reuse |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Inkling 2 Mini** (`UD-Q3_K_XL`) | `10 / 48` | `47 / 48` | **`45 / 48`** | **`+35 / 0`** | `−463` med tok (`10/10` lower) | **`35 / 36` (`97.2%`)** | `0 / 36` |
| **`Qwen4-35B-A3B`** (`Q4_K_M`, `effort=low`) | `24 / 48` | `43 / 48` | **`40 / 48`** | **`+19 / −3`** | **`−84.6%`** (`384 → 59` mean) | **`27 / 36` (`75.0%`)** | `0 / 36` |
| **`Qwen3.5-4B`** (`UD-Q4_K_XL`, `2.71 GiB`) | `8 / 48` | `31 / 48` | **`41 / 48`** | **`+33 / 0`** (`+11/−1` vs `B`!) | `−44.9%` (`635 → 350` mean) | **`100%`** (`31/31` completed!) | `0 / 36` |

See [docs/RESEARCH.md](docs/RESEARCH.md) for the full cross-architecture findings, negative results, and verification methodology.

---

## 60-Second Quickstart

### 1. Install `skillpm` (Pure Python 3.11+ Stdlib — Zero Mandatory Dependencies)
```bash
pip install -e .
# Optional Ed25519 publisher signing support:
pip install -e ".[signing]"
```

### 2. Experience It in 60 Seconds — Install, Search & Verify
```bash
# Approve the official SHA-256-pinned Hugging Face Hub feed (or GitHub Release feed below)
skillpm source add osc hf://datasets/ToughItOut/open-skill-cartridges --sha256 3ba64bcecff77b5860c4056cd21213c9f9175de9df6a0bfe40f56a2caaf8da98
# Or from GitHub Releases (identical SHA-256-pinned v0.3.2 catalog):
# skillpm source add osc gh://Mal-MilkyTurdle/open-skill-cartridge@v0.3.2 --sha256 3ba64bcecff77b5860c4056cd21213c9f9175de9df6a0bfe40f56a2caaf8da98

# Install Blender 4.5.2 LTS Memory Cards, search barrier rules, and verify cryptographic digests
skillpm install osc/blender@4.5.2
skillpm search blender "tris_convert_to_quads"
skillpm verify --all

# Preview or upgrade to Blender 5.2 LTS, roll back atomically, and lock exact digests into Git
skillpm update --dry-run
skillpm update blender
skillpm rollback blender
skillpm lock --out skills.lock.json
skillpm restore skills.lock.json
```

### 3. Compile & Publish Your Own Repo or SDK
```bash
# Walks Python (AST + argparse CLI flags), C# ([Signal]/[Export]/methods), and Markdown (tables kept 100% intact)
skillpm compile ./my_sdk --out ./my-sdk-src --publisher acme --name my-sdk --release 1.0.0 --build-zip ./feed/my-sdk-1.0.0.cartridge.zip
skillpm validate ./feed/my-sdk-1.0.0.cartridge.zip
skillpm index ./feed --sequence 1

# Approve your local (or static HTTPS) feed using the index SHA-256 printed above, then install
skillpm source add acme ./feed --sha256 <FEED_INDEX_SHA256>
skillpm install acme/my-sdk@1.0.0
skillpm search my-sdk "export_scene"
```

### 4. Share the Experiment — Local Re-Probing & Automated Skeptic (OSC v0.3)
```bash
# Re-run a cartridge's inert declarative probe_spec.json against YOUR installed software binary
# (dispatches only to locally audited runners — zero executable code from the archive!)
skillpm reprobe osc/blender --binary /path/to/blender
skillpm reprobe osc/godot --xml /path/to/GodotSharp.xml

# Run the Automated Skeptic (Sperner 5-mask schedules + Creativity-01 disjoint Round-2 escalation,
# distractor islands, attached-bystander hide interference, second-writer reversals & blind-spot accounting)
skillpm falsify osc/blender --binary /path/to/blender
skillpm probe sperner-design --escalation
skillpm probe powershell-quoting

# Or probe a local app from scratch to emit a certified cartridge
skillpm probe blender-barriers --blender /path/to/blender --out ./probed-feed
skillpm probe sensor-discovery --blender /path/to/blender --out ./sensor-feed
```

### 5. Mount Verified Cards in Any Local LLM or Agent Runtime
```python
from skillpm import Runtime

rt = Runtime.from_store()
ctx = rt.prepare(
    query="Use bmesh.ops.bevel and Emission Color in Blender 4.5",
    packages=["blender"],
    model_id="Qwen/Qwen4-35B-A3B",
    output_contract="script_block",
)
print(ctx.system_block)  # Inject straight into any OpenAI-compat / llama.cpp / Ollama / Strata call!
```

Or expose installed skills directly to **Claude Desktop, Cursor, VS Code, or Antigravity** as a read-only zero-dependency stdio MCP server:
```bash
skillpm mcp
```

---

## Included Multi-Version Reference Cartridges (Zero Weights, Apache-2.0)

Build all versions into one feed so `skillpm install osc/blender` grabs the latest LTS while `@X.Y.Z` pins any older release (`skillpm update` / `rollback` supported out of the box!):

- **`osc/blender`** ([`cartridges/blender/`](cartridges/blender/)):
  - [`4.5.2`](cartridges/blender/4.5.2/cartridge.json) (`10` cards, `live_binary_probed` on Blender 4.5.2 LTS — includes `bmesh.ops.bevel` `SUPERELLIPSE`/`SHARP`, `inset_individual`, Principled BSDF 4.x `"Emission Color"`, and `deselect_joined`).
  - [`5.0.0`](cartridges/blender/5.0.0/cartridge.json) (`11` cards — adds Blender 5.0 `bpy.props` dict-access removal, `scene.node_tree` removal, `READ_ONLY` flag & Grease Pencil v3 breaking changes, tagged `official_release_docs`).
  - [`5.2.0`](cartridges/blender/5.2.0/cartridge.json) (`12` cards — adds Blender 5.1/5.2 LTS Python 3.13 ABI & stabilization rules, tagged `official_release_docs`).
- **`osc/godot`** ([`cartridges/godot/`](cartridges/godot/)):
  - [`4.4.0`](cartridges/godot/4.4.0/cartridge.json) (`7` cards — core Godot 4 C#, `.NET 8`, Jolt Physics & `Godot.Collections.Dictionary<TKey, TValue>`).
  - [`4.6.0`](cartridges/godot/4.6.0/cartridge.json) (`8` cards — adds `BaseMaterial3D.StencilMode` and `SkeletonModifier3D` IK/SpringBone APIs).
  - [`4.7.2`](cartridges/godot/4.7.2/cartridge.json) (`9` cards, `live_xml_verified` against `GodotSharp.xml` 4.7.2-stable — adds `AreaLight3D`, `Viewport.UseHdr2D` & C# nullability/migration rules).
- [`cartridges/template/`](cartridges/template/) — Clean starter scaffold (also generated by `skillpm init`).

---

## Companion Ecosystem — BrainProject (`2.14 MB` 1.58-Bit `.bmind` Reflexes & Local Studio v2)

Open Skill Cartridges pair directly with [**BrainProject (`latent-thought-branching`)**](https://github.com/Mal-MilkyTurdle/latent-thought-branching) around one guiding principle — **modify the behaviors, don't clog the context**:
- **Surgical, Model-Agnostic Memory Cards (`skillpm` / `.cartridge.zip`)** inject *only* the exact, version-pinned SDK boundary facts (`api_cards.jsonl` + inert declarative `probe_spec.json`) across every base model upgrade instead of dumping whole manuals into the context window.
- **Optional `2.14 MB` 1.58-Bit Ternary `.bmind` Reflexes & Continuous Effort Dial (`bmind` CLI)** shift execution discipline and reasoning effort directly in weight space (`reflex/*.bmind` + `lora_scale α`, `0` prompt tokens spent), mounted automatically by **BrainProject Studio v2** (`brainproject-studio --cartridge ...`) whenever `(base_model_id, output_contract)` match.

---

## Documentation & Specifications
- **Specification:** [spec/SPEC.md](spec/SPEC.md) · [FORMAT.md](spec/FORMAT.md) · [CATALOG.md](spec/CATALOG.md) · [RUNTIME.md](spec/RUNTIME.md) · [SIGNING.md](spec/SIGNING.md)
- **Guides:** [Vendor Publishing Guide](docs/VENDOR_GUIDE.md) · [Security & Threat Model](docs/SECURITY.md) · [Empirical Research Summary](docs/RESEARCH.md) · [Active Probers](src/skillpm/probers/README.md)

## Running Tests
```bash
python -m unittest discover -s tests -v
```

## License
Apache License, Version 2.0 — see [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).
