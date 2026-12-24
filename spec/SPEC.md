# Open Skill Cartridge

**Draft 0.3 (0.2 backward-compatible) · Local & static HTTPS distribution profile · Reference client 0.3.0**

A software publisher can ship versioned knowledge about an SDK, a set of optional learned adapters and a declaration of which outputs each adapter supports. A user can upgrade the application, change models, or roll the knowledge package back independently. Personal memories and project data stay with the host.

## The contract between publishers and hosts

| Role | Responsibility | On failure |
|---|---|---|
| Publisher | Build a closed release with an identity, target SDK, license, cards and optional reflex descriptors | Issue a new release for changed content |
| Local registry | Distribute the exact archives named by an independently approved catalog | Reject unapproved or inconsistent bytes |
| Package manager | Verify and cache the release, record provenance and switch active versions atomically | Preserve the prior active set |
| Host | Determine relevance and permissions, confirm SDK compatibility, select the contract before inference, verify a candidate response | Skip incompatible resources, retry under explicit policy or decline |
| Application evaluator | Check the attempted operation and resulting state on real tasks | Record semantic failures independently of syntax |

**Cards** are portable records such as API rules, examples and migration notes. **Reflexes** are optional model-specific weight deltas. A **contract** names the shape of response the host needs. A **release** is identified by publisher, package name, version and the SHA-256 of the exact manifest. Model revision and application version remain independent of package version.

## Conformance profiles

1. [File format](spec/FORMAT.md) defines the core producer and consumer profile. A cards-only implementation can conform. It must still verify the inventory of every payload it accepts. Registered payload suffixes are transport labels. This draft does not standardize the BMIND codec or require a particular inference framework.
2. [Local catalogs and locks](spec/CATALOG.md) define an optional distribution profile. A publisher can make an index on a local disk. Implementations can compare exact index digests or support [detached Ed25519 signatures](spec/SIGNING.md). Publisher identity is local to a user's approval, with no central directory or global ownership claim.
3. [Host integration](spec/RUNTIME.md) describes the reference selection, retrieval and retry policy. A host can implement another policy. It must never treat a capability, card, prompt, claimed benchmark, signature or successful install as permission to load weights, call tools or run code. Explicit local approval and compatibility checks precede activation. A contract validator checks format. Semantic grading is separate.

Draft 0.3 implementations accept `spec_version` `"0.3"`, `"0.2"`, and the documented `"0.1"` local-import subset, rejecting unknown spec versions. Draft 0.3 adds optional inert declarative `probes/probe_spec.json` and `probes/falsification_receipt.json` payloads (validated against [probe_spec.schema.json](probe_spec.schema.json)) so recipients can re-run a cartridge's experiment locally against their own installed software using only allowlisted local runners (never executing code from an archive), track `depends_on` invalidation on prior drift, and record explicit `known_blind_spots`. A consumer can ignore inert extension data beginning with `x_`. It must reject unrecognized fields outside that extension rule in closed records.

### A vendor example

A vendor publishes `demo/blender@1.0.0` with cards for Blender 4.5.2. Its next package release `1.1.0` adds a script-writing adapter for one pinned Qwen checkpoint. Either release may supply cards to a different compatible model. An array request still uses cards alone in the reference client. A script request on the pinned checkpoint with explicit opt-in can select the adapter. A project lock can restore exactly the release used during a build, given a matching retained object.

### Keep claims auditable

Report installation integrity, format compliance, task success, reversibility and cost independently. For a behavioral claim, include the package digest, model and revision, SDK and evaluator versions, prompt format, contract, baseline, sample counts, individual paired wins and losses, and the outcome receipt digest. Recommend comparing bare, cards-only and exact-match adapter runs on held-out inputs. If the reference adapter solves one extra task beyond cards, a compressed version retaining that one task is a 1/1 observation. No broad retention guarantee follows.

Publishers may include a summary as inert metadata. Reviewers should archive behavioral evidence separately. New releases do not inherit old results by name. Keep private traces, user preferences, team lessons, API tokens and generated project files outside the distribution.

## Implementation material

- [Vendor example](examples/vendor/blender/cartridge.json) and [built catalog](examples/release/index.json)
- [Manifest](spec/manifest.schema.json), [card](spec/card.schema.json), [catalog](spec/index.schema.json) and [lock](spec/lock.schema.json) JSON Schemas
- [Conformance checks](tests/) and [public signature vector](spec/signatures/vector.json)
- [Reference CLI and publisher quickstart](README.md)

This is an independent draft for discussion and testing. The new specification and reference implementation use the [Apache License 2.0](LICENSE) as a proposed default. See [NOTICE.md](NOTICE.md) for the demonstration materials.
