# Repository-review check-in: secret audit

**Result: no API key or private-key material was found in the inspected scope.**
No credential rotation or history rewrite was performed because this inspection
found no leaked credential. This is a scoped inspection result, not a guarantee
about unrelated histories, future commits or every possible secret encoding.

## Scope and methods

Inspected on 2026-11-30:

- The tracked public `ai-craftkit` tree at merged implementation commit
  `900a0bfa15e0f384afe69077cf2ca46c54ce3905`.
- Every Git blob and commit introduced from planning baseline
  `18b15d8f1530ff197ae1442fee656287fc7cc98f` through that merge, including intermediate
  implementation versions: **five commits and 76 distinct blobs** (81 objects).
  This includes the new review runner, skill, example profile, CI workflow,
  dependencies, notices and documentation, not only the final folder contents.

Checks performed:

1. **Offline secret detector:** pinned `detect-secrets==1.5.0`, default detectors,
   with network verification disabled. Scanned the tracked tree and materialized
   historical objects using relative paths. Detector reports stayed outside the
   public repository.
2. **Token-format checks:** scanned historical objects for OpenRouter, OpenAI-style,
   NVIDIA, GitHub, Google and AWS credential formats and private-key markers.
   No matches were found.
3. **Exact deployed-key comparison:** on the existing deployment host, compared
   all 81 committed objects against the actual runtime OpenRouter key in plaintext,
   base64 and hex forms. **Zero matches.** The key remained on that host; no value,
   fingerprint or encoded representation was printed or copied into this repository.
   This read the external credential reference without making an inference request.
4. **Manual data-flow inspection:** checked credential loading, configuration
   receipts, request headers/body, errors, model receipts, tests, examples and
   backup serialization against the implemented code.

## Detector findings reviewed

The detector reported 13 high-entropy hexadecimal strings in
`third_party/reuse-manifest.json`. They are pinned upstream Git SHAs and SHA-256
file hashes used for license/provenance verification, not credentials. The same
manifest accounts for the historical detector candidates. No broad suppression or
secret-scanner allowlist was added.

The checked-in `OPENROUTER_API_KEY` text is an environment-variable **name**.
The credential-reader unit fixture uses an intentionally invalid synthetic value;
it is not the deployed credential. Neither is evidence of a leaked key.

## Credential boundary confirmed in code

- The example profile contains model IDs and an external credential reference,
  not a key value.
- The credential-reference validation in `config.py` accepts only `kind`, `path` and
  `variable`; inline fields in that object are rejected.
- `transport.credential()` resolves the external value in memory. `_request()`
  places it in the Authorization header to the fixed OpenRouter HTTPS destination,
  not in the model prompt or serialized call receipt.
- The runner does not log request headers or echo raw provider error bodies.
  Public configuration receipts omit credential-reference details.
- State/results export does not serialize the transport's headers. Backup
  configuration contains external references, not the values read from those
  files/variables. Deployment configuration, credential files and offline backup
  identities are outside the public check-in.

See [workflow and inference details](WORKFLOW.md) for the full request path.
The audit made no OpenRouter inference calls and did not change deployed model
selection, credentials, findings or accounting.
