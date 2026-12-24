# Catalog and lock profile 1

This chapter defines a local file exchange protocol. The store's internal layout, cache, process locks and command names are implementation choices. Clients must use only their user's approved sources and preserve older active releases on failed updates.

## Package identity

A package name is `publisher/name`. Both components use the [file profile](FORMAT.md) slug rules. A release coordinate adds `@X.Y.Z`. Compare the three components numerically in order. Prereleases, aliases, dependency expressions and implicit ranges are outside profile 1. A shorthand name is valid only when it resolves to a single package in the target set. A fresh install without a version selects the greatest offered version.

## Publisher exchange

A local source has one publisher, an `index.json` and one regular ZIP file beside it for each offered version. A signed source also supplies `index.json.sig`. The reference writer examines immediate files ending in `.cartridge.zip`, checks each archive and writes a new index. A new sequence number requires fresh index bytes. Use separate release directories to preserve older snapshots.

See the [worked index](../examples/release/index.json) and [structural schema](index.schema.json). The only top-level keys are the following.

| Key | Required value |
|---|---|
| `format` | `osc-index-1` |
| `publisher` | One valid publisher other than `legacy` |
| `sequence` | JSON integer from 1 to 9,007,199,254,740,991 inclusive, strictly increasing per publisher |
| `packages` | Array of 1 to 2,048 release entries, with unique name and version pairs |

Every entry has precisely six keys. `name` and `version` identify the release. `archive` is the exact filename `NAME-X.Y.Z.cartridge.zip`. `bytes` is a positive JSON integer up to 541,065,216 (516 MiB). `sha256` binds the full archive bytes. `manifest_sha256` binds the exact raw `manifest.json` bytes. Digests use 64 lowercase hex digits. A client must verify archive size and digest, then the extracted identity, manifest digest and payloads. A known coordinate may be repackaged with a different ZIP digest only when the manifest digest stays the same. Retain historical bindings even after entries disappear.

### Canonical encoding

Use compact ASCII JSON with unique keys sorted in ascending string order at every object level, no extra whitespace or escaped slashes, then one LF. All allowed strings in this profile use only unescaped ASCII letters, digits, hyphen, underscore, slash, period and, for lock identifiers, one separating slash. Encode positive integers in ordinary decimal without leading zeroes. Booleans and floating point values are invalid. An index is at most 2 MiB. The writer sorts the package array by name then numeric version. Consumers accept other entry orderings, preserving the exact order for signature and hash checks. The enclosed demo index SHA-256 is `d0d07a7d0db27912318bb822b75f9189dffe73af96372e79ff75a853e7e26917`.

### Approval

Choose a single publisher and trust method before installing. Pin an independently obtained SHA-256 of the exact index, or pin the fingerprint of a separately authenticated public key and verify its [detached signature](SIGNING.md). The first method needs an explicit new pin for every refresh. The second requires the same pinned key on refresh. Changing publisher, switching methods, reusing a sequence or replacing a historical version with different content must fail. A local snapshot can outlive a missing source directory. An absent release never authorizes automatic deletion.

An explicitly selected file import is a separate trust decision. The reference manager reserves the imported publisher for file imports in that store, including after uninstall. A file import cannot shadow an approved publisher. It may carry a user-supplied ZIP hash or directory manifest hash. An unpinned import gets internal integrity checks and no publisher authentication. Use a separate test home for it.

## Restoration

The [lock schema](lock.schema.json) describes a snapshot of active identities. Write a JSON object with `format` equal to `osc-lock-1` and a `packages` array of unique objects with keys `id` (qualified name), `version` and `manifest_sha256`. Each qualified ID may appear at most once. Empty locks are valid. Writers sort by ID and use the index encoding. Readers may accept ordinary whitespace and key ordering. No local paths, prompts, credentials, private keys or model files occur in a lock.

A restore must reverify every listed release before changing the active set. This implementation uses retained releases and leaves unlisted packages unchanged. It resets the rollback history of restored names. A lock never grants trust or authorizes downloads. Review locks before restoring older versions. An explicit rollback targets the previous local activation or a lower cached version. Uninstall removes an activation and retains verified cached content.

## Limits of this first pass

Keep the store on local storage in a directory controlled by one account. A command holds a process lock and publishes a single flushed state file by atomic replacement. There is no assertion of power-loss durability on every filesystem. Failure can leave unreferenced verified content in the cache. Protect the underlying directory, trusted keys, local state and path ancestors. A concurrent hostile writer or an attacker who can replace the entire local trust store is outside this design. The signature protocol has no expiry, key recovery, automatic revocation or transparency service. The client cannot infer whether the first approved snapshot is current.
