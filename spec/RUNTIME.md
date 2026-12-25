# Host integration for Open Skill Cartridge 0.2

This optional Python reference policy makes two decisions for a host. Which resources may the model use on this request? Does the response meet the caller's output contract? A cartridge supplies data. The application owns routing, trust, inference, state cleanup and any independent checks on the answer.

## Run a complete offline example

Run `python -B -S examples/vendor_demo.py` from this kit. The [source](../examples/vendor_demo.py) builds a two-card release and looks up an export symbol. Its mock generator returns a nested array first, then a flat array after a bare retry. The validator checks string and boolean types. This is a policy demonstration without live model inference.

## Select a package, then choose the response format

1. Resolve an exact package from the local store and verify it. Check its publisher against local policy, inspect its cards, and confirm its domain and SDK target fit the task. The host selects one domain and package explicitly. Prompt text, router examples and capability labels grant no permissions.
2. Choose the contract and any array recipe before generation. Obtain the actual active model ID and immutable revision from the host. If the revision is unavailable, supply `None`. Never take the model identity from the candidate cartridge.
3. Call `plan(manifest, model=..., revision=..., contract=..., allow_reflex=False)`. Use the verified package data and the requested output format. The result describes this request alone.

| Condition in order | `reason` | Decision |
|---|---|---|
| No reflex entry | `no_reflex` | Cards only |
| No matching model ID | `model_mismatch` | Cards only |
| No model entry with a matching revision | `revision_missing_or_mismatch` | Cards only |
| No matching specific contract | `contract_missing_or_mismatch` | Cards only |
| Multiple entries match | `ambiguous_reflex` | Cards only |
| Exact match, host permission absent | `reflex_disabled` | Cards only |
| Unique exact match and host opts in | `explicit_exact_match` | Cards plus the named reflex |

IDs and revisions are case-sensitive exact strings. `any` grants no automatic activation, even if both sides declare it. Missing contract metadata in a 0.1 entry defaults to `any`. Missing revision metadata leaves the entry unpinned. `needs_rebake` is true if reflexes exist but no matching model and revision pair is available. This flag invites the host to check compatibility. It never triggers training.

`primary_mode` is `cards_only` or `cards_plus_reflex`. For the latter, `use_reflex` is true and `reflex` is a detached copy of a single matching entry. The plan alone never mounts weights. The host must separately support the format, check model and tensor compatibility, apply approved scale limits and refuse an unsafe payload. A matching label cannot establish these properties.

## Look up cards

`search(cards, query, limit=5)` performs opt-in, case-folded lexical ranking within the chosen package. It rewards full-query symbol matches, then symbol hits, title terms and body terms with weights of 100, 10, 3 and 1. Dotted names remain intact. Ties sort by card ID. Each result is a copy with `score` and `matched_symbols` added. No matches yield an empty list. The host can then choose a bare model or ask for clarification.

Inline backtick spans supplement stored symbols at lookup time. The package, card hashes and stored symbol list remain unchanged. The score measures text overlap only. Treat even a top-ranked card as untrusted reference material.

## Validate a fully buffered response

`validate_output(text, contract, recipe=None)` returns `{"ok": true, "reason": "ok"}` for accepted text and otherwise a false flag and reason. Each response must be a nonblank string of at most 1,048,576 characters.

| Contract | Required shape |
|---|---|
| `any`, `freeform` | Nonblank text |
| `json_array` | One bare, flat JSON array of scalars, optionally with exact positional types |
| `json_object` | One bare JSON object, nested values allowed |
| `script_block` | One terminal triple-backtick block containing nonempty code, with optional opening language tag and preceding plan text |
| `boxed_math` | A terminal `\boxed{…}` with nonempty contents and balanced braces |

JSON validation rejects duplicate object keys, non-finite numbers, unpaired surrogate escapes, prose and fences. A host-supplied array recipe contains one character per position. `s` means string, `i` integer, `n` finite number, `b` Boolean, and `?` string or null. Booleans never count as integers. For example, `bbb` accepts `[false,false,true]` and rejects `["False","False","True"]`. No coercion, unwrapping, execution, semantic grading or inspection of gold answers occurs.

## Retry and isolate requests

`execute` accepts the same model, revision, contract and opt-in arguments as `plan`, plus `prompt`, a nonempty selection of same-domain `cards`, optional `recipe` and a trusted host callback `generate(prompt=..., cards=..., reflex=...) -> str`. Pass only cards from the verified package. The callback receives copies of the selected cards and entry. It must return a complete response without streaming candidate output to the caller.

The host validates the first candidate before release. On a format violation the reference policy retries once with the original prompt, an empty card list and no reflex. It never escalates to an incompatible adapter. A second rejection yields `ok=False` and `text=None`. The `attempts` array records each mode, verdict and reason without leaking rejected text. Invalid host configuration and callback exceptions propagate.

The host must reset adapter and cache state between attempts and requests, including on exceptions. Use independent request state or serialize mutations with cleanup in a `finally` block. Clear card-derived context before the bare retry. The reference functions hold no conversation memory and do not load models, invoke cartridge code or launch tools. The tests cover policy and callback arguments. A Studio integration still needs live isolation and unload checks.
