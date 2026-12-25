# Open Skill Cartridge 0.2 • draft file format

A cartridge gives a host reference cards and, optionally, model-specific adapter weights called *reflexes*. The same cards can survive a base-model upgrade. A reflex is eligible only under the matching host policy in [RUNTIME.md](RUNTIME.md). Installation does not grant a cartridge the right to execute code, enable tools, edit user memory, or change the active model.

This document defines the interoperable file profile. **Must** and **must not** indicate conformance requirements. [manifest.schema.json](manifest.schema.json) and [card.schema.json](card.schema.json) are structural checks for packaged 0.2 JSON. Use a file verifier as well for the digest, inventory, cross-field, path, Unicode and integer checks. The reference implementation is [formats.py](../src/skillpm/formats.py).

## 1. Make a cartridge

A vendor authors a directory with `cartridge.json`, `cards/api_cards.jsonl` and, if declared, the exact reflex files. This is the **source** form. The **release** form replaces `cartridge.json` with `manifest.json`, fills the computed metadata, and seals each card. Never place generated archives inside their source.

### Minimal vendor input

**cartridge.json**

```json
{
  "spec_version": "0.2",
  "publisher": "demo",
  "name": "tool_4",
  "version": "1.0.0",
  "sdk_target": "Tool SDK 4.0",
  "domain": "demo_tool",
  "license": "MIT"
}
```

**cards/api_cards.jsonl**

```json
{"id":"scene_reset","kind":"api_rule","title":"Resetting a scene","content":"Save the current scene before resetting it."}
```

With the kit root as your working directory, save those files under `vendor` and run the following smoke example.

```sh
python -B skill.py build vendor --out tool_4-1.0.0.cartridge.zip
python -B skill.py validate tool_4-1.0.0.cartridge.zip
```

The builder computes all content hashes locally. No training process or SDK installation is needed. The sample publisher and API are fictional.

A conforming reference build of the literal inputs above yields these test vectors. The ZIP digest applies to the stored transport described in section 5.

| SHA-256 input | Expected lowercase digest |
|---|---|
| Card projection | `902ce9fb1abd89d4370ef977c1473f9afa88af787f9695f800da5b5fb82a7760` |
| Entire JSONL | `bba3bfe0a92ce713471dbbc6ddb05be70f095fc0c774537c85efb82b283ceda5` |
| Manifest | `3c3cfc097fa56b177854273f449a9ac7c01b1f5153180047df3dc65429472011` |
| ZIP | `4f7de126623a49ac0edcbea5c5764f25055c54485585aadaa33b10d87468001c` |

### Optional reflex descriptor in source

Add this entry to the `reflex_entries` array only when you have the corresponding payload. The model identifier and revision here are illustrative.

```json
{
  "name": "author_script",
  "base_model_id": "demo/Model-4B",
  "base_revision": "rev-42",
  "output_contract": "script_block",
  "format": "bmind_158",
  "path": "reflex/author.bmind",
  "rank": 4,
  "gain_mode": "proj1",
  "default_lora_scale": 1.0
}
```

## 2. Release transport and validation

A release is a directory or ZIP archive. The ZIP exposes the same relative file names at its root, without a containing directory. A local catalog uses `NAME-X.Y.Z.cartridge.zip`. The publisher belongs to the catalog namespace and the manifest.

| Member | Rule |
|---|---|
| `manifest.json` | Exactly one UTF-8 JSON object at the root |
| `cards/api_cards.jsonl` | One to 100,000 card objects in file order, one per line, with unique IDs |
| `reflex/FILENAME.bmind` | Zero or more declared BMIND payloads |
| `reflex/FILENAME.safetensors` | Zero or more declared safetensors payloads |

Each regular file other than the manifest must be referenced and hashed exactly once. Additional files, executable entrypoints, package hooks, undeclared binary formats, nested archives as transport members and remote payload references are outside this format. A reader treats reflex bytes as opaque. Package verification does **not** parse tensors, validate dimensions, or establish model compatibility. A host must validate the actual codec and permissions independently before loading anything. Card content and vendor claims remain untrusted input even after an integrity check.

- Accept at most 256 ZIP entries and at most 256 extracted filesystem entries, including directories. Only `cards` and `reflex` directories are allowed. An empty `reflex` directory is ignorable.
- Reject more than 512 MiB of uncompressed data or ZIPs larger than 516 MiB. Use a single-disk ZIP with no prefix, trailing bytes or ZIP64 records, a central directory at most 1 MiB long, and only stored or deflated members. Reject encrypted entries, symbolic links, local reparse points, special files, duplicate names and case collisions including parent directories. Verify raw ZIP names before platform-specific slash conversion.
- Paths must be relative, at most 240 ASCII characters and use `/` as separator. Each component must fully match `[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}` with no trailing dot or Windows reserved device name such as `CON`, `NUL`, `AUX`, `PRN`, `COM1` or `LPT1`, including extensions. Reject absolute paths, drive prefixes, backslashes, parent traversal and embedded NULs.
- Manifests and individual JSONL rows, counting any line ending, must be at most 1 MiB each. Use UTF-8 without BOM. Accept LF or CRLF and a missing final newline. Reject blank 0.2 rows, duplicate JSON keys at any nesting level, nonfinite numbers, and lone surrogate escapes. Integer fields use JSON integer tokens. Booleans never count as numbers.
- A digest is lowercase SHA-256 encoded as 64 hexadecimal ASCII characters. Byte-level hashes include whitespace and line endings. A release is usable only after verifying every hash, size and invariant. A hash alone cannot establish who published the release. For catalog authentication see [SIGNING.md](SIGNING.md).
- Unknown fields on a manifest, card or reflex must be rejected unless their keys fully match `x_[A-Za-z0-9_.-]+`. These optional extensions are inert JSON data. They must never grant privileges, change required behavior or introduce new files. An incompatible change needs another spec version.

## 3. Manifest fields

Every required **vendor** field must appear unchanged in both forms. A nonblank string contains at least one non-whitespace character.

| Vendor field | Requirement |
|---|---|
| `spec_version` | Literal string `0.2` |
| `publisher`, `name` | Each fully matches `[a-z][a-z0-9_-]{0,47}` and obeys the portable component restrictions. Publisher `legacy` is reserved for local imports. |
| `version` | Exactly three decimal components, each 0 through 999999999 with no leading zeroes unless zero. Compare numerically in order. No build or prerelease labels. |
| `domain` | One portable path component, matched case-sensitively with every card |
| `sdk_target` | Nonblank product and SDK target description. Hosts should independently check applicability. |
| `license` | Nonblank declared license identifier or expression for the distributed material. Prefer an SPDX expression. |
| `reflex_entries` | Optional in source, defaults to an empty array. Required in release. See section 4. |
| `capabilities`, `router_prototypes` | Optional arrays of nonblank strings. These are discovery hints only. |
| `created_at` | Optional nonblank metadata string. Prefer a fixed UTC timestamp for reproducibility. |

Every **computed** field below must appear in the release and must be absent from vendor input.

| Computed field | Value |
|---|---|
| `cards_path` | Literal `cards/api_cards.jsonl` |
| `cards_count` | Integer number of card rows |
| `cards_sha256` | Digest of the complete packaged JSONL byte stream |
| `mode` | `cards_only` if the reflex list is empty, otherwise `cards_plus_reflex` |
| `needs_reflex` | Boolean equal to whether the reflex list is nonempty. This legacy inventory flag does not force activation. |

The release identity is `publisher/name@version`. Publish changed content under a new version. Pin both the ZIP digest and the raw manifest digest where using an index.

## 4. Reflex fields

All descriptors require the vendor fields shown in the example in section 1. The optional `gate_summary` is an inert object of vendor-reported observations. File verification does not reproduce those observations.

- `name` must be one portable component and unique within the manifest ignoring ASCII case.
- `base_model_id` and `base_revision` are exact, opaque, nonblank strings with no surrounding whitespace, no `*` and no `any`, `?` or `unknown` placeholders in any case. Publishers should use immutable revisions. The file verifier cannot resolve or attest revisions.
- `output_contract` is one of `any`, `script_block`, `json_array`, `json_object`, `boxed_math`, `freeform`. The reference runtime treats `any` as unspecified.
- `format` must be `bmind_158` with a `.bmind` suffix or `safetensors` with a `.safetensors` suffix. `path` must name a direct child of `reflex/`. No path may be reused.
- `rank` is an integer from 1 through 4096. `gain_mode` is a nonblank codec-specific string. `default_lora_scale` is a finite JSON number from 0 through 4 inclusive. These declarations are suggestions to a host that already supports the required codec.
- For releases only, add `size_bytes` equal to the positive integer payload size and `sha256` equal to the digest of the exact file bytes.

## 5. Cards and digest algorithm

Each row requires nonblank `id`, `kind`, `title`, `content` and `domain` strings. The builder fills a missing vendor `domain` from the manifest. IDs are unique after trimming, case-sensitive. A kind such as `api_rule` identifies the reference material. Optional `symbols` and `tags` are arrays of nonblank strings defaulting to `[]`. Optional `source_file` is a provenance string defaulting to `""`. Never open that string as a package path. Optional `line_start` and `line_end` are positive integers. When both exist the end must be at least the start.

Every packaged card includes `sha256`, absent in the vendor row. For 0.1 compatibility the card digest uses this exact projection.

1. Keep only `id`, `domain`, `kind`, `title`, `content`, `symbols` and `source_file`. Fill the symbol and source defaults.
2. Apply Python-style string trimming to the first four fields and each symbol. Preserve the exact content, symbol order and source spelling except for converting source backslashes to `/`. Do not normalize Unicode.
3. Encode this object as compact JSON with keys sorted in ascending order, unescaped non-ASCII characters, standard JSON string escapes, and no trailing newline. The reference is `json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")`.
4. Store the SHA-256 digest of those bytes. The whole-file digest separately binds tags, ranges, extensions and the exact row representation.

The builder emits the normalized projection alongside remaining metadata, compact sorted UTF-8 JSON and one LF after every row and the manifest. It preserves source row order. Its deterministic archive stores files in ascending ASCII path order, with no directory entries, comments, compression or timestamps from the source. ZIP timestamps are fixed at 1980-01-01 00:00:00 and Unix file modes at 0100644. An independent producer may use another compliant encoding. Pin the actual distributed bytes.

## 6. Legacy 0.1 import profile

The reference client can load compatible 0.1 cartridges unchanged as directories or ZIPs. It keeps their original manifest and file bytes, binds them locally under `legacy/name@version`, and accepts an optional reflex `output_contract` with default `any`. The common name, version, domain, file limits, card projection, hash and reflex size checks still apply. Legacy cards may have blank separator lines. Legacy metadata can include additional fields. Missing model revisions remain unpinned.

The only extra member in this profile is a required `gate.py` named by `verifier_entrypoint` and bound by `verifier_sha256`. It is hashed as inert bytes. **Readers must never import or execute it.** A 0.2 release must omit both fields and the file. To migrate, create new vendor inputs with a publisher, license, pinned model revisions and explicit output contracts. Preserve provenance, review the cards, and rebuild. Do not simply relabel a legacy manifest.

## 7. Conformance run

From the kit root, run `python -B -m unittest -v tests.test_formats`. The suite includes the real 0.1 examples, deterministic rebuilds, raw ZIP filename checks for Windows, changed card identity, invalid metadata and a verifier that would fail if executed. The optional JSON Schema check skips automatically if `jsonschema` is unavailable.
