# Security & Threat Model

`osc-skillpm` is designed around **fail-closed integrity, zero implicit execution, and local sovereignty**.

## Core Security Guarantees

1. **All Cartridge Members Are Inert Data:**
   - Installing, unpacking, validating, searching, or serving a cartridge via `skillpm mcp` or `skillpm.Runtime` **never executes bundled Python/shell scripts** and **never loads weight tensors**.
2. **Closed-Inventory Verification (`formats.py`):**
   - Rejects undeclared files, symlinks/reparse points, path traversal (`..`, backslashes, NUL bytes), Windows reserved device names (`CON`, `NUL`, etc.), case-insensitive ZIP collisions, ZIP64/prefixed/encrypted archives, duplicate JSON keys, and non-finite floats.
   - Verifies both per-card canonical SHA-256 digests and archive-wide `cards_sha256` + `manifest.json` SHA-256 before activation.
3. **Pinned & Signed Distribution (`catalog.py` & `manager.py`):**
   - Remote feeds require **`https://`** (plain HTTP is rejected for any non-loopback host, including redirect downgrades).
   - Every feed requires either an explicit SHA-256 index pin or a pinned Ed25519 public key + fingerprint.
   - Catalog sequence numbers must strictly advance; mutating bytes of an existing `name@version` fails closed (`"Release contents changed. Issue a new version."`).
   - Multi-package updates stage and verify every archive before activating any of them atomically under an exclusive store lock.
4. **Reflex Isolation (`runtime.py`):**
   - Optional model-specific reflexes (`reflex/*.bmind` or `.safetensors`) stay disabled by default unless the host explicitly passes `allow_reflex=True` **and** exact `(base_model_id, base_revision, output_contract)` match.
5. **Inert Declarative Probes & Active Prober Isolation (OSC v0.3, `reprobe.py` & `src/skillpm/probers/`):**
   - OSC v0.3 `probes/probe_spec.json` and `probes/falsification_receipt.json` are **strictly validated inert JSON** — archives containing `.py` scripts or executables inside `probes/` are rejected fail-closed at unpack/verify time.
   - `skillpm reprobe` dispatches **only** to locally audited, allowlisted `runner_id` implementations (`TRUSTED_RUNNERS`); unknown runner IDs fail closed (`behavior: "abstained"`).
   - If a local reprobe detects prior drift (`behavior: "drifted"`) or the Automated Skeptic falsifies a claim (`behavior: "falsified"`), `skillpm plan` automatically disables attached reflexes (`reason: "prior_drifted_or_falsified"`) and surfaces `stale_dependents` rather than propagating stale priors.
   - Local probers only target explicit, user-supplied local executables in `--factory-startup --disable-autoexec` disposable temp workspaces, and quarantine any rule with `>= 1` verification error or repeated-state drift. Never point a prober at untrusted binaries or live production scenes.

## Non-Goals
- `skillpm verify` verifies **cryptographic integrity and format conformance** (`behavior: "untested"` by default); behavioral certification on your exact local binary requires running `skillpm reprobe` or `skillpm falsify`, which explicitly records any `known_blind_spots` alongside `behavior: "verified_local"`.
