# Signing a local catalog

The reference client uses the optional Python `cryptography` package with Ed25519 support. Signed catalogs require that backend. Local workflows with a separately approved catalog digest can run with the standard library alone.

## Publisher

Generate a key once in a private directory outside the release folder. The private key is **unencrypted PKCS#8 PEM**. The client requests mode `0600` on POSIX. On Windows, restrict the directory ACL to the intended account before generating the key. Keep the private key out of source control, cartridges and shared directories.

These examples assume existing directories named `private`, `keys` and `release`. Every output path must be new.

```shell
python skill.py keygen --private private/vendor.pem --public keys/vendor.pub
python skill.py fingerprint keys/vendor.pub
python skill.py sign release/index.json --private private/vendor.pem --out release/index.json.sig
```

Review the index before signing. The signing command signs exactly the bytes supplied. Distribute the index, its detached signature and the referenced archives together. For an update, publish a fresh directory with an increased sequence number and sign the new index with the same key.

## Recipient

Confirm the publisher's fingerprint through an independent trusted channel. Store the public key in a user-controlled location and pass `--public keys/vendor.pub --fingerprint HEX` when adding the source. Never derive trust from the contents of a cartridge. A signature binds the catalog to the pinned key. Check package digests, compatibility and behavior separately. This first version has no automatic key rotation or revocation.

## Wire format

| Item | Encoding |
| --- | --- |
| Public key | Ed25519 SubjectPublicKeyInfo PEM |
| Fingerprint | Lowercase SHA-256 hex over the 32 raw public key bytes |
| Signed message | ASCII `OSC-CATALOG-v1`, one zero byte, then every byte of `index.json`, including the final LF |
| Signature | Standard Ed25519 over that message, stored as exactly 64 binary bytes in `index.json.sig` |

Preserve the original bytes when verifying. The catalog parser separately requires sorted compact ASCII JSON and one final LF.

To check another implementation, use [vector.json](signatures/vector.json). Decode `domain_hex` and append the UTF-8 bytes of the parsed `input_utf8` string. Verify the decoded `signature_hex` with `public_pem` and compare the fingerprint. This vector tests the signature alone. Its empty package list deliberately fails catalog validation, which requires at least one release.
