# Active Software Probers (`probers/`)

Optional, strictly isolated discovery tools that let local software participate in creating its own verified **Open Skill Cartridge (OSC v0.2)** — **zero LLM, zero internet, and zero human-authored manual required**.

## Safety & Quarantine Model

1. **Disposable workspaces only:** Probers run against factory-startup, disposable fixtures (e.g. `blender --background --factory-startup --disable-autoexec`) — never against live user projects or untrusted plugins.
2. **Dynamic schema inspection:** Operators are queried for their live RNA/API parameter lists (automatically detecting additions such as Blender `4.5.2`'s `deselect_joined` boolean flag).
3. **Quarantine on any discrepancy:** Every discovered rule must clear an independent exhaustive verification pass with **`0` errors** and **`0` repeated-state drift** before a `.cartridge.zip` can be emitted.
4. **Never auto-installed:** Probers output a candidate archive + JSON receipt; explicit user approval via `skillpm install --file ... --sha256 ...` or an approved catalog is always required.
