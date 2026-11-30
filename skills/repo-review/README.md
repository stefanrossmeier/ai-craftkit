# Repository review skill

Install this folder in the target agent's skill directory after deploying the
runner and private profile. The skill uses a small JSON adapter and delegates
stateful work to its durable worker. It does not require changing the assistant's
conversational model. Other agents can use the same application interface.

For native Hermes scheduling, copy `scripts/nightly.py` into the active profile's
scripts directory and create exactly one script-only (`no_agent`) job at the
chosen local schedule. Leave findings and pilot results in private storage;
keep delivery local until a notification destination/policy is selected.

Runner implementation and installation: [repository-review](../../agents/repository-review/README.md).
The installed skill is self-contained: its API reference is included and must be
refreshed from the maintained runner API whenever the interface changes.
