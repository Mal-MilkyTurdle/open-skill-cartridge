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
5. **Active Prober Isolation (`src/skillpm/probers/`):**
   - Probers only target explicit, user-supplied local executables in `--factory-startup --disable-autoexec` disposable temp workspaces, and quarantine any rule with `>= 1` verification error or repeated-state drift. Never point a prober at untrusted binaries or live production scenes.

## Non-Goals
- `skillpm` verifies **cryptographic integrity and format conformance**, not semantic truth of third-party prose (`behavior: "untested"`). Hosts and users should only trust publishers they independently approve and evaluate behavioral gains on domain-specific test suites.
