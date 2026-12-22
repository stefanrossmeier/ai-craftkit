# Automated security inspection

GitHub Actions starts [Nightly security inspection](../.github/workflows/security.yml)
once daily at 04:05 Europe/Berlin from the default branch. GitHub may delay a
scheduled run; this is a requested start time, not a completion deadline. It also
runs for pull requests changing the workflow, auditor or runner dependency
manifest/lock. An operator can select **Run workflow** for a manual retry.

Each job runs on a fresh GitHub-hosted Ubuntu 24.04 runner with Python 3.12,
read-only repository permissions and checkout credentials disabled. Actions are
pinned to commit SHAs. The job runs synthetic auditor regressions, records the
source commit and lock, and uses `scripts/audit_lock.py` to inspect the exact
registry graph in `agents/repository-review/uv.lock`, including development tools.
It neither resolves new versions nor installs/imports those dependencies.

The auditor queries current OSV and PyPI advisory data, downloads the selected
locked wheels and checks their archive SHA-256, internal RECORD hashes/sizes,
member paths and installation hooks. Native binary names are recorded; their
behavior is not certified. Pure wheels and supported macOS arm64/Linux
x86_64/arm64 wheels are selected; this is not an exhaustive audit of every
platform or source distribution. A known-compromised-version denylist is an
additional check, not a complete malware detector.

High/Critical advisories and unknown severities fail the job. Collection errors,
integrity failures, known compromised versions and unreviewed installation hooks
also fail. Low/Medium advisories remain in the report without failing this
explicit `high` policy. A failed advisory request is retried up to three times
for transient network/server failures, then remains a failure. The CLI defaults
to the stricter `any` threshold when no threshold is supplied.

Actions retains `dependencies.json`, the inspected lock and source identity for
30 days, including available evidence from failed runs. The job summary lists
blocking packages, collection errors and lower-severity advisories. Reports are
available under **Actions → Nightly security inspection → run → Artifacts**.
GitHub sends workflow emails according to each user's Actions notification
settings; this workflow has no email credentials or custom notification sender.

## Scope and limits

This inspection covers the repository-review runner's committed dependency
graph. Build-system requirements declared separately in `[build-system]` are
not part of that lock and are not certified by this report. Skills, templates,
shell instructions and application trust boundaries still require source review.
There is no container build definition in this repository to scan. The job does
not inspect any deployed service, a developer's installed environment or external
review-service configuration. A green run means the checked inputs passed the
configured policy at that time, not that the whole repository is vulnerability-free.

The separate AI repository-review runner is not invoked. No LLM/gateway/provider
credentials, model calls, report pushes, deployment or publication are involved.

## Reproduce the check

From the repository root with Python 3.12 or later:

```sh
python3.12 -m unittest discover -s scripts -p 'test_security_audit.py' -v
python3.12 scripts/audit_lock.py --lock agents/repository-review/uv.lock \
  --cache /tmp/ai-craftkit-reviewed-wheels --output /tmp/ai-craftkit-dependencies.json \
  --advisory-threshold high
```

The audit requires network access to OSV, PyPI and the locked wheel hosts.

## Auditor provenance

The MIT-licensed auditor originates in `stefanrossmeier/llm-gateway` and is reused
from [local-first-llm commit 694d00b](https://github.com/stefanrossmeier/local-first-llm/blob/694d00b6f3cc0ff49da40e6796c39184bd1ee428/scripts/audit_lock.py).
The upstream file SHA-256 is
`10f79ac07b0b7e189591ebfb4b6761c7f805e8696ede03a11cc5d778267ae6c5`.
Local changes name ai-craftkit in the HTTP user agent and update this attribution.
The copyright and [full MIT license](security-review-third-party-MIT.txt) are retained.
