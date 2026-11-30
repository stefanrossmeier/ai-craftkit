# Upstream reuse assessment

Checked: 2026-11-30. Scope: 13 upstream repositories, their actual license files,
relevant source/skill files, and runtime fit for this implementation plan. The
interesting-items catalog was inspected at commit
`bd63297fcee7a542ef4d0a011c2d104b91c03df3`; Visa is also assessed because the
existing implementation plan already cited it. Repository metadata is a discovery
aid, not the license authority. Revisions below are pinned inspection baselines,
not installed dependencies. No upstream code, model calls, or setup scripts were
executed for this assessment.

## Decision

Reuse selected material from **Matt Pocock, Cloudflare, and Alireza Rezvani** as
attributed, bounded review criteria. Keep the agent interface, persistent finding
registry, issue-compatible schema, provenance, scheduler, and request ledger owned
by this project. No inspected package replaces all of those responsibilities.

Use existing project checks first. Consider **crapper/dryer** as optional local
metric inputs, and **Alibaba Open Code Review** only as a conditional engine
adapter after proving per-dispatch accounting and safety. Defer large frameworks,
code graphs, and mutation testing until pilot measurements justify them.

The inspected top-level licenses permit reuse under standard permissive terms.
The easy path is selected prompt/rule adaptation with retained notices, not wholesale
installation. Runtime dependencies, nested licenses, copied upstream material, and
provider terms need review for the exact components shipped. A permissive project
license does not make a provider-dependent or mutating workflow suitable.

## License and fit matrix

License links point to actual text at the inspected commits. Source links and
revision identifiers are listed at the end. Decisions apply to the specified
material, not every file in a large catalog.

| Upstream | Inspected license | Purpose/runtime fit | Decision |
|---|---|---|---|
| [mattpocock/skills][matt] | [MIT][matt-license] | Generic source review. Code review is diff-based standards/specification checking; architecture and diagnosis skills have interactive or mutating steps. No mandatory cloud platform. | Adapt selected criteria; do not invoke the whole workflow. |
| [cloudflare/security-audit-skill][cloudflare] | [MIT][cloudflare-license] | General repository security audit with coverage and fresh verification. Cloud-specific attack classes are optional domains; this is not a Cloudflare-service scanner. | Primary security methodology/checklist source; select applicable domains. |
| [alibaba/open-code-review][alibaba] | [Apache-2.0][alibaba-license] | Local Go executable; diff and whole-file review; configurable model protocols. Optional cloud-provider routes do not require using those clouds. | Conditional engine experiment, subject to accounting gate below. |
| [visa/visa-vulnerability-agentic-harness][visa] | [Apache-2.0][visa-license], plus [NOTICE][visa-notice] | General source-security pipeline with compatible endpoint routes. Larger dependency graph and optional remediation/exploit/sandbox subsystems. | Reference/playbook ideas; no runtime dependency in pilot. |
| [anthropics/claude-code-security-review][anthropic] | [MIT][anthropic-license] | Generic target languages, but shipped Action/runtime requires Claude Code/Anthropic credentials and is PR-oriented. | Prompt/filter concepts only; reject its runtime for the free NVIDIA profile. |
| [unclebob/crapper][crapper] | [0BSD][crapper-license] | Local Python-supported complexity/coverage metrics; no model or mandatory cloud. Default launcher bootstraps an environment and writes reports. | Optional metric adapter after setup and fixture checks. |
| [unclebob/dryer][dryer] | [0BSD][dryer-license] | Local structural duplication metrics, including Python; no mandatory cloud. Reports are candidates, not proven redundant behavior. | Optional metric adapter; do not turn similarity into automatic debt findings. |
| [unclebob/mutator][mutator] | [0BSD][mutator-license] | Local mutation testing, real test execution, worker overlays, and a sibling crapper checkout. Runtime grows with mutants and suite duration. | Defer; narrowly scoped sandbox experiment only if test review needs it. |
| [tirth8205/code-review-graph][graph] | [MIT][graph-license] | Local Tree-sitter/SQLite context index; cloud embeddings are optional. Installer changes agent configs/hooks/instruction files. | Defer graph adapter; no installer or cloud embeddings in pilot. |
| [wshobson/agents][wshobson] | [MIT][wshobson-license] | General specialist prompts mixed with cloud/compliance topics; comprehensive workflow has checkpoints and `model: opus` metadata. | Secondary prompt reference only; no marketplace/framework installation. |
| [alirezarezvani/claude-skills][alireza] | [MIT][alireza-license] for selected reviewer paths | Generic language-specific reviewer, including Python. Offline dependency-auditor scripts are pattern matching, not current advisory intelligence. Some unrelated subtrees have their own licenses. | Adapt universal/Python rules only; no full catalog or dependency-auditor engine. |
| [addyosmani/agent-skills][addy] | [MIT][addy-license] | Generic multi-axis pre-merge review with useful quality criteria; surrounding workflow includes agent skills and merge policy. | Secondary checklist reference; avoid duplicate criteria and imported policy. |
| [garrytan/gstack][gstack] | [MIT][gstack-license], with [third-party notices][gstack-notice] | Useful test/reliability/CI material, but review runtime has local gstack binaries, harness paths, interaction, telemetry scaffolding, and fix/ship behavior. | Reference selected checklists; no gstack runtime or automatic import of derived catalogs. |

Visa's GitHub license metadata reports `NOASSERTION`, but its actual LICENSE and
NOTICE explicitly identify Apache-2.0. The [dependency inventory][visa-third-party]
separately lists runtime/container/bundled-JRE licensing obligations. That is not
an obstacle to reading its playbooks; it is a reason not to treat bundling the
whole runtime as a simple one-license import.

## Matt Pocock: useful review exists, with explicit adaptation

At the pinned revision, [code-review/SKILL.md][matt-review] reviews changes from a
specified Git base along two independent axes: documented standards and the
originating specification. Use its source-citation discipline in our architecture/
specification and quality packs. Preserve the source axis in finding metadata so
requirements and maintainability judgments remain distinguishable.

It is not a general bug hunter or a baseline audit: it expects a nonempty diff,
looks for tracker/spec setup, can ask questions, and aggregates rather than
independently verifying claims. Therefore keep our baseline mode, defect hunting,
registry deduplication, and A/B verification. For unattended runs, configuration
supplies the comparison base; absent specs become missing evidence, not a prompt
for a user at night. Standards are review data, not authority to override the
runner's execution/security policy. The upstream [review documentation][matt-review-doc]
also warns about recursive delegation. Workers must not call skills, spawn more
workers, or start another review; enforce limits in the runner, not only prose.

[improve-codebase-architecture][matt-architecture] has suitable exploration criteria
for coupled or shallow modules, but its full flow opens a CDN-backed HTML report,
asks for a selection, and may update glossary/ADR material through other skills.
Adapt only read-only candidate assessment into the debt/architecture packs. Do not
inherit that output, forced vocabulary, interaction, or editing behavior.

[diagnosing-bugs][matt-diagnosis] contributes falsifiable reproducers and competing
hypotheses to validation. Do not import its production-traffic, instrumentation,
or open-ended debugging options. [triage][matt-triage] contributes prior-context and
prior-rejection lookup, but its tracker comments/labels/closing actions conflict
with this release's private-storage-only scope. Do not install it for nightly use.

## Cloudflare: security methodology without cloud assumptions

Select relevant material under `skills/security-audit/`:

- [RECONNAISSANCE.md][cf-recon] and [VALIDATION-AND-REPORTING.md][cf-validation]:
  trust boundaries, complete source traces, fresh verification, and unresolved facts.
- [AI-AND-LLM.md][cf-llm]: model/tool authority, untrusted context, and output boundaries.
- [SUPPLY-CHAIN-AND-RELEASE.md][cf-supply]: dependency/build trust and privileged CI.
- [RESOURCE-EXHAUSTION-AND-AVAILABILITY.md][cf-resource]: cancellation, retry storms,
  quotas, retained work, and bounded availability failures.

Load only rules supported by actual target features. In
[CLOUD-AND-DEPLOYMENT.md][cf-cloud], container/secret configuration may fit these
repositories; AWS/Azure/GCP IAM, managed cloud storage, serverless, Kubernetes,
browser, native-binary, or tenant-isolation claims require an actual corresponding
surface. Their absence is not a defect. Source configuration cannot establish live
cloud deployment behavior; retain needs-validation when runtime evidence is absent.

The [upstream skill][cf-skill] assumes a tool-capable agent with isolated children,
Node validators, and substantial sandbox orchestration. Map its methodology onto
our bounded jobs rather than running the entire skill as a nested orchestrator.
Its [findings schema][cf-schema] represents security-specific verdicts and uses
validator-specific constraints. Do not substitute it for our issue-compatible
multi-category JSON contract or assume a generic JSON Schema engine enforces every
custom keyword. Reuse definitions/validation ideas selectively and test our schema.

## Other precise reuse boundaries

**Alireza Rezvani:** adapt
[code-reviewer/rules/universal.md][ar-universal] and
[code-reviewer/languages/python.md][ar-python] for Python input, subprocess,
async, resource, and error-handling checks. Both are generic source criteria.
Convert blanket style rules into project-specific, evidence-backed judgments;
a broad exception handler is not automatically wrong. Do not copy the whole
[code-reviewer][ar-review] tool suite just to obtain its rules. Its separate
[dependency-auditor][ar-deps] documents that offline CVE patterns are incomplete;
current advisory evidence must come from an approved current source.

**Alibaba:** the [README][alibaba-readme] confirms local diff/full-file scanning,
Git >= 2.41, and OCR-managed versus host-delegated inference. The provider registry
supports compatible protocols; none of this proves our chosen NVIDIA route works.
The inspected [retry observer][alibaba-observer] explicitly bypasses requests
without RequestMeta, including scan/test paths. Do not assume the review retry
report covers whole-repository scan dispatches, or that a passive observer reserves
quota before sending. Engine adoption requires a test showing every inference
request and SDK retry passes our durable pre-dispatch admission and receipts,
including scan, resume, repair, delegation, and context follow-ups. If the adapter
cannot provide that boundary, reject it and keep bounded owned discovery. Telemetry
must have no unapproved export and findings must never be auto-posted.

**Anthropic:** the [shipped Action][anthropic-readme] requires Claude credentials;
a custom endpoint-shaped configuration is not evidence that Claude Code can use
our NVIDIA models. Generic rules in [claudecode/prompts.py][anthropic-prompts]
can inform the security pack under MIT with notices. Do not copy automatic PR
comments, permissions, model defaults, or its trusted-PR execution assumptions.

**Deterministic metric tools:** crapper/dryer can supply measured leads with zero
inference calls. Prepare pinned tools outside the target; bypass bootstrapping
launchers during review. Direct metrics/output writes to disposable scratch space,
use existing coverage or explicitly labeled complexity-only analysis, and verify
source remains unchanged. Run no tests merely to obtain a metric. Mutator's
[README][mutator-readme] describes real baseline execution and the sibling checkout;
it is deferred behind the existing OS sandbox/check profile and time limits.

**Graph:** [code-review-graph][graph-readme] is local and does not require a cloud.
Defer until the pilot demonstrates context-selection problems. If adopted, use
controlled build/query operations and scratch state; do not run its installer,
modify target instructions/hooks, or enable optional cloud embeddings. Review its
exact dependency footprint and measure request savings independently.

**Broad prompt catalogs:** wshobson's [full-review][wh-full] stops for approval and
uses host-specific orchestration; use only individual applicable criteria.
Addy's [multi-axis review][addy-review] is useful secondary material, not a new
mandatory process. Normalize repeated rules instead of pasting all prompts.

**gstack:** its [testing specialist][gstack-testing] and
[gate-integrity catalog][gstack-gate] identify useful review questions, but the
latter explicitly derives from another skill. Root MIT and the existing NOTICE
are not a completed file-level provenance chain for that catalog. Do not copy its
catalog text/pattern IDs until that upstream source license is verified; keep CI
rules independently authored meanwhile. Do not inherit [review/SKILL.md][gstack-review]
setup, telemetry, fixing, or shipping steps. A missing test is not automatically a
critical defect even where an upstream specialist assigns that severity.

## License handling when implementation imports material

- **MIT:** selected code and associated documentation can be used and modified,
  including in this Apache-2.0 project, retaining the upstream copyright and full
  permission notice in copies/substantial adaptations.
- **Apache-2.0:** retain the license and applicable notices, preserve relevant NOTICE
  attribution where supplied, and mark modified files. Review supplied notices and
  exact dependencies before redistribution; the license does not grant trademarks.
- **0BSD:** the inspected texts permit use/modification/distribution without an
  attribution condition. Still record origin/version for reproducibility.
- Check selected file headers, nested licenses, NOTICE, vendored components, and
  referenced upstream sources. Root metadata alone does not clear every subtree.
- Article excerpts and social-post prompts in interesting-items do not establish
  upstream permission for verbatim reuse. Its collection license cannot establish
  rights the original author did not grant. Prefer the verified licensed repository
  material above; otherwise author our own criteria from general ideas and record
  the reference. Do not import the cited CI auto-fix loop into a read-only reviewer.

Before each actual import, create/update `third_party/reuse-manifest.json` with
upstream repository, full SHA, selected file paths/content hashes, inspected license,
mode (dependency/adapted/copied/reference), local destinations, modifications,
required notices, and any remaining exclusions. Keep full required license texts
under `third_party/licenses/` and applicable attribution in
`THIRD_PARTY_NOTICES.md`. No third-party source is vendored by this planning change,
so those implementation artifacts are not created yet.

Rule/prompt versions should reference that manifest and record their digest on
run receipts. A finding's rule provenance should resolve to the local rule and its
upstream origin, while source evidence separately pins the inspected target SHA.
No automatic upstream updates, global skill installation, provider preset imports,
or parallel nested review frameworks. Run fixtures after any selected upstream
revision changes. Test actual model calls; prompt reuse does not add a separate
unmetered set of reviewer invocations.

## Inspection revisions and source links

The links below preserve the inspected source state. Compatibility conclusions are
static source/documentation findings; runtime adoption remains gated by pilot tests.

- `garrytan/gstack`: `4f96df4d7574a47e4f62ef0d94f3c50530aa44ae`.
- `tirth8205/code-review-graph`: `bbdda4b9e4b4818a9f04d7ef96ac0e50da13f208`.
- `mattpocock/skills`: `9d775f407fb793553675fbe2c12749c89263825d`.
- `visa/visa-vulnerability-agentic-harness`: `2b4248bd0c91764b0f47ee9dd2f8d985e6ae04e5`.
- `wshobson/agents`: `c96b5f6552dba32e4492307493ee613581430715`.
- `cloudflare/security-audit-skill`: `c1c8a8c1471069fb0e188eeaff69b8e8db6564a8`.
- `anthropics/claude-code-security-review`: `0c6a49f1fa56a1d472575da86a94dbc1edb78eda`.
- `unclebob/mutator`: `264dc965fa79b60942018143e7e323b517635a69`.
- `alirezarezvani/claude-skills`: `b0f2dfc1c27038155a910f7bc045d68b6e583a93`.
- `unclebob/crapper`: `fdd0c01387e4211c74b23c2cdd11c06d90883838`.
- `alibaba/open-code-review`: `4e04c92886ae11802519954c8ea80da7007a43ec`.
- `unclebob/dryer`: `ad371d460854b937039410d2c3889a4da94a753a`.
- `addyosmani/agent-skills`: `e997ac5b9a74eab332d5e9793bb38a38c8cfdd74`.

[matt]: https://github.com/mattpocock/skills/tree/9d775f407fb793553675fbe2c12749c89263825d
[matt-license]: https://github.com/mattpocock/skills/blob/9d775f407fb793553675fbe2c12749c89263825d/LICENSE
[matt-review]: https://github.com/mattpocock/skills/blob/9d775f407fb793553675fbe2c12749c89263825d/skills/engineering/code-review/SKILL.md
[matt-review-doc]: https://github.com/mattpocock/skills/blob/9d775f407fb793553675fbe2c12749c89263825d/docs/engineering/code-review.md
[matt-architecture]: https://github.com/mattpocock/skills/blob/9d775f407fb793553675fbe2c12749c89263825d/skills/engineering/improve-codebase-architecture/SKILL.md
[matt-diagnosis]: https://github.com/mattpocock/skills/blob/9d775f407fb793553675fbe2c12749c89263825d/skills/engineering/diagnosing-bugs/SKILL.md
[matt-triage]: https://github.com/mattpocock/skills/blob/9d775f407fb793553675fbe2c12749c89263825d/skills/engineering/triage/SKILL.md
[cloudflare]: https://github.com/cloudflare/security-audit-skill/tree/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8
[cloudflare-license]: https://github.com/cloudflare/security-audit-skill/blob/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/LICENSE
[alibaba]: https://github.com/alibaba/open-code-review/tree/4e04c92886ae11802519954c8ea80da7007a43ec
[alibaba-license]: https://github.com/alibaba/open-code-review/blob/4e04c92886ae11802519954c8ea80da7007a43ec/LICENSE
[alibaba-readme]: https://github.com/alibaba/open-code-review/blob/4e04c92886ae11802519954c8ea80da7007a43ec/README.md
[alibaba-observer]: https://github.com/alibaba/open-code-review/blob/4e04c92886ae11802519954c8ea80da7007a43ec/internal/llm/retry_observer.go
[visa]: https://github.com/visa/visa-vulnerability-agentic-harness/tree/2b4248bd0c91764b0f47ee9dd2f8d985e6ae04e5
[visa-license]: https://github.com/visa/visa-vulnerability-agentic-harness/blob/2b4248bd0c91764b0f47ee9dd2f8d985e6ae04e5/LICENSE
[visa-notice]: https://github.com/visa/visa-vulnerability-agentic-harness/blob/2b4248bd0c91764b0f47ee9dd2f8d985e6ae04e5/NOTICE
[visa-third-party]: https://github.com/visa/visa-vulnerability-agentic-harness/blob/2b4248bd0c91764b0f47ee9dd2f8d985e6ae04e5/THIRD_PARTY_LICENSES.md
[anthropic]: https://github.com/anthropics/claude-code-security-review/tree/0c6a49f1fa56a1d472575da86a94dbc1edb78eda
[anthropic-license]: https://github.com/anthropics/claude-code-security-review/blob/0c6a49f1fa56a1d472575da86a94dbc1edb78eda/LICENSE
[anthropic-readme]: https://github.com/anthropics/claude-code-security-review/blob/0c6a49f1fa56a1d472575da86a94dbc1edb78eda/README.md
[anthropic-prompts]: https://github.com/anthropics/claude-code-security-review/blob/0c6a49f1fa56a1d472575da86a94dbc1edb78eda/claudecode/prompts.py
[crapper]: https://github.com/unclebob/crapper/tree/fdd0c01387e4211c74b23c2cdd11c06d90883838
[crapper-license]: https://github.com/unclebob/crapper/blob/fdd0c01387e4211c74b23c2cdd11c06d90883838/LICENSE
[dryer]: https://github.com/unclebob/dryer/tree/ad371d460854b937039410d2c3889a4da94a753a
[dryer-license]: https://github.com/unclebob/dryer/blob/ad371d460854b937039410d2c3889a4da94a753a/LICENSE
[mutator]: https://github.com/unclebob/mutator/tree/264dc965fa79b60942018143e7e323b517635a69
[mutator-license]: https://github.com/unclebob/mutator/blob/264dc965fa79b60942018143e7e323b517635a69/LICENSE
[mutator-readme]: https://github.com/unclebob/mutator/blob/264dc965fa79b60942018143e7e323b517635a69/README.md
[graph]: https://github.com/tirth8205/code-review-graph/tree/bbdda4b9e4b4818a9f04d7ef96ac0e50da13f208
[graph-license]: https://github.com/tirth8205/code-review-graph/blob/bbdda4b9e4b4818a9f04d7ef96ac0e50da13f208/LICENSE
[graph-readme]: https://github.com/tirth8205/code-review-graph/blob/bbdda4b9e4b4818a9f04d7ef96ac0e50da13f208/README.md
[wshobson]: https://github.com/wshobson/agents/tree/c96b5f6552dba32e4492307493ee613581430715
[wshobson-license]: https://github.com/wshobson/agents/blob/c96b5f6552dba32e4492307493ee613581430715/LICENSE
[wh-full]: https://github.com/wshobson/agents/blob/c96b5f6552dba32e4492307493ee613581430715/plugins/comprehensive-review/commands/full-review.md
[alireza]: https://github.com/alirezarezvani/claude-skills/tree/b0f2dfc1c27038155a910f7bc045d68b6e583a93
[alireza-license]: https://github.com/alirezarezvani/claude-skills/blob/b0f2dfc1c27038155a910f7bc045d68b6e583a93/LICENSE
[ar-review]: https://github.com/alirezarezvani/claude-skills/blob/b0f2dfc1c27038155a910f7bc045d68b6e583a93/engineering-team/skills/code-reviewer/SKILL.md
[ar-universal]: https://github.com/alirezarezvani/claude-skills/blob/b0f2dfc1c27038155a910f7bc045d68b6e583a93/engineering-team/skills/code-reviewer/rules/universal.md
[ar-python]: https://github.com/alirezarezvani/claude-skills/blob/b0f2dfc1c27038155a910f7bc045d68b6e583a93/engineering-team/skills/code-reviewer/languages/python.md
[ar-deps]: https://github.com/alirezarezvani/claude-skills/blob/b0f2dfc1c27038155a910f7bc045d68b6e583a93/engineering/skills/dependency-auditor/SKILL.md
[addy]: https://github.com/addyosmani/agent-skills/tree/e997ac5b9a74eab332d5e9793bb38a38c8cfdd74
[addy-license]: https://github.com/addyosmani/agent-skills/blob/e997ac5b9a74eab332d5e9793bb38a38c8cfdd74/LICENSE
[addy-review]: https://github.com/addyosmani/agent-skills/blob/e997ac5b9a74eab332d5e9793bb38a38c8cfdd74/skills/code-review-and-quality/SKILL.md
[gstack]: https://github.com/garrytan/gstack/tree/4f96df4d7574a47e4f62ef0d94f3c50530aa44ae
[gstack-license]: https://github.com/garrytan/gstack/blob/4f96df4d7574a47e4f62ef0d94f3c50530aa44ae/LICENSE
[gstack-notice]: https://github.com/garrytan/gstack/blob/4f96df4d7574a47e4f62ef0d94f3c50530aa44ae/NOTICE.md
[gstack-testing]: https://github.com/garrytan/gstack/blob/4f96df4d7574a47e4f62ef0d94f3c50530aa44ae/review/specialists/testing.md
[gstack-gate]: https://github.com/garrytan/gstack/blob/4f96df4d7574a47e4f62ef0d94f3c50530aa44ae/review/gate-integrity.md
[gstack-review]: https://github.com/garrytan/gstack/blob/4f96df4d7574a47e4f62ef0d94f3c50530aa44ae/review/SKILL.md
[cf-recon]: https://github.com/cloudflare/security-audit-skill/blob/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/skills/security-audit/RECONNAISSANCE.md
[cf-validation]: https://github.com/cloudflare/security-audit-skill/blob/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/skills/security-audit/VALIDATION-AND-REPORTING.md
[cf-llm]: https://github.com/cloudflare/security-audit-skill/blob/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/skills/security-audit/AI-AND-LLM.md
[cf-supply]: https://github.com/cloudflare/security-audit-skill/blob/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/skills/security-audit/SUPPLY-CHAIN-AND-RELEASE.md
[cf-resource]: https://github.com/cloudflare/security-audit-skill/blob/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/skills/security-audit/RESOURCE-EXHAUSTION-AND-AVAILABILITY.md
[cf-cloud]: https://github.com/cloudflare/security-audit-skill/blob/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/skills/security-audit/CLOUD-AND-DEPLOYMENT.md
[cf-skill]: https://github.com/cloudflare/security-audit-skill/blob/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/skills/security-audit/SKILL.md
[cf-schema]: https://github.com/cloudflare/security-audit-skill/blob/c1c8a8c1471069fb0e188eeaff69b8e8db6564a8/skills/security-audit/report-schema.json
