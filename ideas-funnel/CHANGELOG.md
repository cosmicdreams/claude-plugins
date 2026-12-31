# Changelog

## 3.6.0 — 2026-12-26

- New `ideas-funnel:triage` and `scripts/triage.py`: a local screen that shows one adventure at a time with start, keep, park, kill and undo. Start opens a T3 thread for the first step only. Decisions edit the note's frontmatter and append to `_meta/ideas-funnel-decisions.jsonl`.
- Collected items are chosen by relevance and age (`scripts/prioritize.py`). They were taken in raw-path order, and filenames are URL hashes, so the order was random and some items waited for weeks.
- One daily pass takes up to 24 items per domain in batches of 12, replacing several daily passes. Routine Refinery work moves from every daily run to the weekly run, up to three batches; contradictions still trigger it daily.
- No new adventures while more than `ready_cap` are ready. The weekly run parks up to 10 ideas nobody has triaged for 30 days (`adventures.py --park-stale`).
- An item that was read and scored 1–3 is final: `fail` refuses it, and `sweep-low-score` rejects older ones recorded as failures. Items whose page could not be read keep their retry.
- `health.py` no longer counts failed items as `waiting`, and adds `failed`, `activity` (late pulls and ingests), `feed_yield` and `new_adventures_allowed`. Pulls record each item's feed and collection time.
- Recommended times are 13:00 daily and Sunday 09:00, because scheduled tasks do not start while a laptop sleeps.
- Claude and Codex manifests share version 3.6.0.

## 3.5.0 — 2026-11-25

- New deterministic analyzer `scripts/compounding.py`: computes shared `Concepts/`/`Entities/`/`Bridges/` sync backlogs (`min_sync_sources=1`), ≥3-unrelated-origin promotion candidates (collapsing origin-less Sources to one bucket, normalizing hostnames, and honoring `promote: false` opt-outs), cross-domain Bridge candidates (≥2 backlinks in ≥2 domains, `bridge_score >= 0.3`, with `sources_batch`), and a mixed-quota 5-slot `refinery_plan` with 15-source resumable batches.
- `pipeline.py finish` enforces compounding: refuses `Sources/`-only commits unless `--pages` includes a `Domains/`/`Concepts/`/`Entities/` page, the Source links to an existing shared `Concepts/` or `Entities/` page outside code blocks, or `--allow-source-only <reason>` is provided.
- New terminal state `rejected` (`pipeline.py reject`) for first-pass off-topic, low-value, duplicate, or permanently blocked items, plus owner-gated `pipeline.py sweep-redirects` (with `--dry-run`) to clear legacy opaque redirects in bulk.
- `pull.py` captures fenced, bounded feed excerpts (RSS, Atom, Hacker News Algolia), skips opaque `news.google.com/rss/articles/` redirects (`redirects_skipped`), stops `urls()` at `## Feed excerpt (untrusted)`, and prefixes feed errors with the failing feed URL.
- New SSRF-safe `scripts/prefetch.py` validates global non-multicast IPs, disables environment proxies, pins sockets to the validated IP while preserving TLS SNI, and enforces timeout/size caps.
- `health.py` adds `rejected`, `adventures_triage` (`idea`/`ready` counts vs `ready_cap`, oldest ideas), `dead_or_failing_feeds`, and `compounding` summary. Dispatch, ingest, refinery, lint, and rescue skills updated to match.
- Claude and Codex manifests share version 3.5.0.

## 3.4.0 — 2026-11-16

- New terminal item state `skipped`. `pipeline.py skip --owner <token> --item <path> --error <reason>` applies only to a claimed item that was `failed` before the claim, records the reason and `skipped_at`, and keeps the raw file. `claim` never takes a skipped item.
- Daily selects only `collected` items, so items that keep failing no longer crowd out new ones.
- Weekly first retries up to 50 failed items once. A success is finished as usual; a second failure is skipped, not failed again, and the run appends one `retry` entry to `log.md` listing each skipped path and reason.
- `health.py` counts `skipped` and leaves skipped items out of each domain's `waiting`.
- Claude and Codex manifests share version 3.4.0.

## 3.3.2 — 2026-11-16

- `ingest` fetches articles with `defuddle parse <url> --md` when Defuddle is installed, falling back to WebFetch. It named `obsidian:defuddle` before, but never said how to run it or what to do without it.
- Claude and Codex manifests share version 3.3.2.

## 3.3.1 — 2026-11-05

- `query` may search `Research-Lab/` for questions about research done in the vault, starting from its index, but reads and cites only: it never writes, tags or links there, and never files an answer back into it.
- `rescue` never adds orphan links inside `Research-Lab/`, which the research-lab plugin owns.
- Claude and Codex manifests share version 3.3.1.

## 3.3.0 — 2026-11-05

- `pipeline.py resolve --owner <token> --url <url> --pages Sources/<kept>.md` clears one URL conflict after its duplicate Source pages were merged. It refuses unless the kept page is the only Source still naming the URL, repoints index `paths`, item `pages` and manifest `wiki_pages` from the merged pages to the kept one, and never changes item states. Dispatch and onboarding describe the merge procedure.
- Claude and Codex manifests share version 3.3.0.

## 3.2.0 — 2026-11-05

- Hub URLs are not source identities. Feed URLs (`/atom/`, `/rss.xml`, `/feed` and similar) and subreddit front pages are excluded automatically; shared site roots and listing pages are excluded when listed in the vault's `_meta/ideas-funnel-hubs.txt`. Migration, `pipeline.py index` and pulls ignore them, so distinct Sources that cite one hub no longer conflict, and pulls skip feed items that link only to a hub (counted as `hubs`).
- Site roots stay identities by default, because a product's homepage is often its only URL.
- `pull.py --prune-hubs` removes hub URLs and their conflicts from an existing index without touching any run state; it is a dry run unless `--apply` is given.
- Claude and Codex manifests share version 3.2.0.

## 3.1.2 — 2026-11-05

- `lint` skips `Research-Lab/`, which research-lab manages: no scan, flags or frontmatter writes there.

## 3.1.1 — 2026-11-05

- `init` runs the in-place vault check before creating the scaffold, so it refuses a vault inside a `main` reference checkout or a linked git worktree, like the pull and pipeline commands.

## 3.1.0 — 2026-11-05

- Write the live vault in place. Dispatch, onboarding and schedule no longer ask for a dedicated vault worktree, a reviewed funnel branch or a local merge; Obsidian sees output as soon as a run writes it.
- The funnel lock refuses a vault inside a git checkout folder named `main` or a linked git worktree, so pull and pipeline commands cannot write a golden-rule reference or hide output in a worktree.
- Each run still holds durable ownership, uses one coordinator writer and commits only the files it touched, with no push. Desk reports name the commit instead of a pending merge.
- Claude and Codex manifests share version 3.1.0.

## 3.0.0 — 2026-11-02

- Replace session cron with approval-gated T3 registration and a five-line desk report. New tasks are disabled; shaping remains excluded.
- Add bounded deterministic RSS/Atom/Hacker News collection, canonical URL migration and repeat-pull regression coverage from 118 real raw records. Legacy manifest fields survive state transitions.
- Add allowance freshness checks, current tier routing, a durable exclusive run ownership and interrupted-run recovery. Ingest workers propose; one coordinator writes shared pages.
- Add adventure schema/exact-source checks and preserve optional Jev fallback.
- Retain an explicitly manual Claude Workflow fallback; remove hard-coded supervisor/worker models. Claude and Codex manifests share version 3.0.0.
- No production registration, migration, activation, plugin reinstall, service install, local skill archival or notification is performed by this release. Unattended and seven-day validation remain pending.

## 2.3.0

- `ingest` writes actionable items to `Next-Adventures/` (renamed from `Next-Experiments/`) as `type: adventure`, `status: idea`, checking for an existing item on the same idea first.
- `lint` points at `Next-Adventures/` and its own schema.

## 2.2.1 — 2026-09-29

- `refinery` agent reduced to its single-writer boundary and steps; thresholds, formulas, and the concept frontmatter moved to `references/refinery-rules.md`.

## 2.2.0 — 2026-09-21

### Added

- `scripts/jev_ingest.py` — optional Jev layer for `ideas-funnel:ingest`. Per raw item, one request carries three Scores (source quality, novelty, actionability) and a duplicate / augment / new Choice against candidate pages found by token overlap with `index.md`. Confident scores rank the item; a confident dedup verdict names the page to link or enrich in Step 4. Uncertain answers, and every item without `TYPESAFE_API_KEY`, fall back to the worker agent's judgment as before. Thresholds (0.5 for scores, 0.8 for dedup) are starting points named in the script.
- `scripts/jev_client.py` — shared standard-library client (identical copy in drover, test-lab, workshop).
- `tests/test_jev_ingest.py` — offline tests.

### Changed

- `skills/ingest/SKILL.md` Step 2 and Step 4b describe the Jev layer and its fallback; the pipeline ingest prompt points workers at it and the ingest result schema accepts an optional `jev` count block.

## 2.1.0 — 2026-07-09

### Added

- `skills/supervise/SKILL.md` — Fable-owned loop supervisor for backlog health, unknown discovery, run caps, priorities, and worker routing.
- `skills/delegate/SKILL.md` — cost-aware routing policy: Fable for strategy, GPT-5.5-style workers for expensive extraction/clustering, cheap/local workers or shell for mechanical work.
- `skills/decay/SKILL.md` — valid memory state-machine updates.
- `skills/stats/SKILL.md` — `_meta/stats.md` writer for health/backlog/model routing telemetry.
- `skills/rescue/SKILL.md` — stale raw, orphan, and at-risk recovery loop.
- `skills/funnel-export/SKILL.md` — capped Beads-to-Raw export guidance.

### Changed

- Workflow now starts with Fable supervision, applies per-domain backpressure, delegates bounded worker ingest, and runs lint/decay/rescue/stats every run.
- Removed invalid scorer instructions that used `state: stale` and `state: hardened`; `hardened` is now handled only as a boolean flag.
- `query` no longer writes directly to shared `Concepts/`; it drafts domain synthesis or a Refinery promotion request.
- README and templates now describe the v2 singleton Workflow instead of the retired Monitor/orchestrator path.

## 2.0.0 — 2026-06-10

**Breaking change — singleton pipeline.** The per-instance scheduling model is replaced by a single cron entry. Any old per-instance cron loops created by 0.x must be manually removed: `CronDelete <id>` for each entry, then delete `$VAULT/_meta/ideas-funnel-scheduler.json` if present, then run `ideas-funnel:schedule` once to re-register under the new singleton discipline.

### Removed

- `orchestrator` agent — replaced by the pipeline Workflow script.
- Lock-file protocol (`Raw/.lock`) — replaced by vault marker at `_meta/ideas-funnel-scheduler.json`.
- Backlog queue and signal-parsing machinery.
- `monitors/` directory and `monitors.json` registration — no longer needed; the cron replaces the Monitor-driven loop.
- Per-instance scheduling code in the init skill.

### Added

- `skills/schedule/SKILL.md` — idempotent singleton cron registration with vault marker for cross-instance de-duplication.
- `skills/schedule/scripts/funnel-pipeline.js` — Workflow script: `parallel()` per-domain ingest → threshold check → conditional refinery → conditional monthly scorer.

### Changed

- `skills/init/SKILL.md` — Step 6 now calls `ideas-funnel:schedule` to register the singleton cron.
- `agents/ingest.md` — trimmed to a lean agentType target (≤40 lines); orchestration prose removed.
- `agents/refinery.md` — trimmed to a lean agentType target (≤60 lines); orchestration prose removed.
- `skills/ingest/SKILL.md` — removed orchestrator-specific procedure; added headroom compression note for large articles (optional, degrades silently when absent).
- Plugin version bumped to 2.0.0.

### Kept verbatim

- Ingest page-breaking logic and full v2 frontmatter schema.
- Domain-scoped write discipline (ingest → Domains/, Refinery → Concepts/).
- Concept density threshold logic (≥3 unrelated sources triggers refinery).
- Contradiction detection and tension scoring in refinery.
- Bridge page creation logic in refinery.
- `skills/lint/SKILL.md` — all nine steps, all schema checks, all severity definitions.
- `skills/query/SKILL.md` — tiered retrieval, file-back offer, log entry.
- Vault bootstrap in `skills/init/SKILL.md` (Steps 1–5 unchanged).
- All templates.

### Desktop Personal Plugins compatibility

Distributable as a zip: compress the plugin directory so `.claude-plugin/` is at the archive root, then upload the `.zip` file.

## 0.2.2 — 2026-04-15

Fix: `rss-ingest.sh` used jq's `// empty` idiom inside mikefarah yq v4 expressions, which errored with `lexer: invalid input text "empty"` and aborted the first poll. The trailing `[]?` already produces no output when a key is absent, so `// empty` was redundant — removed.

## 0.2.1 — 2026-04-15

Fix: `monitors/monitors.json` was wrapped in a `{"monitors": [...]}` object; the harness expects a raw array (see drover). The umbrella monitor was silently skipped at load time. Reformatted to a bare array.

## 0.2.0 — 2026-04-14

Phase 2 — AI-Workflows vertical slice. First runtime; manual-invocation testable.

Agents:
- `orchestrator` (sonnet) — per-signal fan-out; ephemeral; lock + backlog
- `ingest` (haiku) — domain-scoped raw → domain-scoped wiki pages; emits concept-density signals
- `refinery` (sonnet) — single writer for shared `Concepts/`, `Entities/`, `Bridges/`, `Conflicts/`; tension-based contradiction handling

Skills:
- `init` — idempotent bootstrap (config dir, vault scaffold, schema extension append)
- `ingest` — ported from vault's existing ingest skill; extended with multi-domain dispatch, manifest delta-tracking, v2 frontmatter, concept-density signal emission
- `lint` — ported from vault's vault-lint; extended with v2 frontmatter validation, timeline sidecar migration, taxonomy enforcement
- `query` — synthesize + cite + file-back

Scripts:
- `scripts/monitors/umbrella-ideas.sh` — registered in `monitors.json`; multiplexes producers + heartbeats
- `scripts/monitors/rss-ingest.sh` — polls RSS + JSON APIs per active domain; dedupes via seen-URL cache; emits `batch_complete` signals
- `scripts/monitors/nightly-sweep.sh` — system-cron maintenance stub (phase 2: writes `.lint-requested` marker)

Other:
- `monitors/monitors.json` — plugin monitor registration
- `monitors/README.md` — full signal catalog

## 0.1.0 — 2026-04-14

Initial scaffold. Plugin manifest, README, ONBOARDING, templates.
