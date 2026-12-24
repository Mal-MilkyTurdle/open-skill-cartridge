# Vendor Publishing Guide

Ship verified AI reference cards right alongside your software or SDK release — **zero cloud dependency, zero telemetry, zero vendor lock-in**.

## 1. Initialize or Auto-Compile Your Cartridge Source

Start from scratch with `skillpm init`:
```bash
skillpm init ./my-sdk-src --publisher acme --name my-sdk --release 1.0.0 --sdk-target "AcmeSDK 1.0"
```

Or auto-compile your existing Python, C#, and Markdown docs directly into intact symbol & table cards:
```bash
skillpm compile ./path/to/repo --out ./my-sdk-src --publisher acme --name my-sdk --release 1.0.0 --sdk-target "AcmeSDK 1.0"
```

Edit `my-sdk-src/cards/api_cards.jsonl` to highlight version-specific breaking changes, exact enum spellings, and common pitfalls.

## 2. Build & Validate a Deterministic `.cartridge.zip`

```bash
skillpm build ./my-sdk-src --out ./feed-v1/my-sdk-1.0.0.cartridge.zip
skillpm validate ./feed-v1/my-sdk-1.0.0.cartridge.zip
skillpm index ./feed-v1 --sequence 1
```

Every build produces a **byte-identical** ZIP archive across Windows, Linux, and macOS (canonical UTF-8 LF JSON, fixed ZIP timestamps, sorted entries).

## 3. Optional: Sign Your Feed With Ed25519

```bash
pip install "osc-skillpm[signing]"
skillpm keygen --private ./keys/acme.key --public ./keys/acme.pem
skillpm fingerprint ./keys/acme.pem
skillpm sign ./feed-v1/index.json --private ./keys/acme.key --out ./feed-v1/index.json.sig
```

Host `feed-v1/` on any static web host (GitHub Releases, GitHub Pages, S3, or an internal air-gapped file share). Distribute either the `index.json` SHA-256 digest OR `acme.pem` + its fingerprint through an independent trusted channel.

## 4. Shipping Release `1.1.0`

1. Put the new `my-sdk-1.1.0.cartridge.zip` (plus any retained prior releases you wish to serve) into a fresh directory `feed-v2/`.
2. Run `skillpm index ./feed-v2 --sequence 2` (always strictly increment `--sequence`!).
3. Sign `feed-v2/index.json` if using Ed25519.
4. Users run `skillpm source refresh acme --from <new-url-or-dir>` and `skillpm update my-sdk` — and can atomically `skillpm rollback my-sdk` at any time.
