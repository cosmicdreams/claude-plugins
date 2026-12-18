# Changelog

## 5.1.1 — 2026-12-07

- `install` dependency map lists what `test-lab:assess-accessibility` needs: a licensed Screaming Frog SEO Spider, DDEV, and its own Playwright browsers.

## 5.1.0 — 2026-11-27

- `create-worktree`: in T3 Code, a worktree for a Jira key links the thread to the issue with `link_issue` once the input is validated.

## 5.0.6 — 2026-11-13

- `scaffold` templates say project decisions live in the repository's `docs/adr/`, and cross-project ones in the vault.

## 5.0.5 — 2026-11-13

- `scaffold` templates point to `/process-lab:adr`, which replaces `/ideate:adr`.

## 5.0.4 — 2026-11-11

- `install` drops the dependency map entry for the removed `test-lab:accessibility-scan`.

## 5.0.3 — 2026-11-10

- `install` no longer installs or asks for sign-in to `agent-slack` or `gws`. Slack, Gmail and Google Calendar skills now use the host's connectors, which `install` reports as "needs connector" when missing. The dependency map and the unavailable-tools list say the same, and the stale `agent-slack` row under `workshop:scout` is gone.

## 5.0.2 — 2026-11-10

- `bump-version.sh`, `reinstall-plugin.sh` and `update-plugins.sh` no longer carry a hand-kept plugin list. The first two read every top-level folder with `.claude-plugin/plugin.json`; `update-plugins.sh` reads the plugins installed in the local cache. The lists had fallen behind when `golden-rule` was added, so `bump-version.sh` refused every bump.
- `admin/scripts/validate-plugin-list.sh` is removed: with no list there is nothing to validate.
- `sync-codex-manifests.sh` skips Claude-only plugins (`golden-rule`, a mod that hooks Claude Code), which have no Codex manifest.

## 5.0.1 — 2026-11-09

- `install` no longer maps dependencies for `lib:csv-analysis`, which lib 2.0.0 removes.

## 5.0.0 — 2026-11-02

**Breaking: `new-skill` removed.** It wrapped Anthropic's skill-creator to carry local authoring preferences, but it had not been invoked in 90 days, and a lift study found its only measurable gain was naming the right sibling skill in the description's "Not for" clause; it never got the verb-naming convention across. Use skill-creator directly. The two authoring preferences now live in the workspace instructions. Its trigger-eval scripts (`run-trigger-evals.sh`, `run_eval.py`, `run_loop.py`) go with it.

## 4.1.0 — 2026-11-02

- Add `admin/model-routing/`: `frontier.py` turns the Slopalytics cost-versus-intelligence data into the tier table behind the global model-routing guidance. It parses the site's embedded dataset without running site code, computes Pareto frontiers within each provider's pool, picks a primary per tier, and saves dated snapshots so each weekly pull reports only what changed. `config.json` holds tier floors, locked tiers, account denials, effort ceilings, and the Argon medium substitution. Retrieval or missing-data failures exit 2 instead of producing a partial table.

## 4.0.0 — 2026-09-29

**Breaking: sprint mode removed.** The sprint, retro, and improve plugins are retired in favor of process-lab.

- `scaffold` sets up a generic project (`.claude/`, `analysis-reports/`, `plans/`, `CLAUDE.md`) and no longer creates a sprint Beads board or the Team Sprint Mode block.
- `optimize-agents` absorbs the definition lint rules from improve and gains two found in the 2026-09-29 agent audit: `agent-name-prefix` (a plugin-prefixed `name` registers twice-prefixed) and `unknown-agent-field` (`allowed-tools` on an agent is ignored). `model-tier-mismatch` now checks pins against the per-account model denylist. Runtime rules about agent behavior (retries, confirmations, self-reporting) are dropped. It also asks whether each agent should exist at all.
- `new-agent` and `agent-team` lose sprint-team templates and exclusions.
- Hardcoded plugin lists in bump-version, reinstall, update-plugins, changelog, and trigger-eval scripts drop sprint, retro, and improve and add process-lab, design-lab, and test-lab where missing.

## 3.0.3
- Add `admin/scripts/sync-codex-manifests.sh`: copies each plugin's version into its `.codex-plugin/plugin.json` and checks that every plugin has a Codex manifest and a Codex marketplace entry. `--check` reports drift without writing.
- `bump-version.sh` runs the sync after every bump, so Claude and Codex manifests can no longer drift apart.

## 3.0.2
- Install maps list twg instead of jira-cli.
- Add `test-lab` to the bump and reinstall script plugin lists.
- Remove the separate ZIP packaging script and `admin:package` skill. Plugin distribution now relies on the repository's plugin manifests and the host's supported installation flow.
- Remove packaging guidance from the install skill and the package command from the skill listing. Historical release notes and existing local archives are retained.

## 3.0.1
- Fix scaffold-detect hook ignoring `agentSquad.scaffoldDetect: false`; jq `// true` treated false as missing, so the scaffold prompt showed every startup

## 3.0.0 — 2026-06-10 — Fable-era rewrite

- **agent-team**: supersedes `feature/agent-team-refresh` branch; corrected stale SendMessage syntax (`type=`/`recipient=`/`content=` → `{to, summary, message}`); added Step 0 routing table (parallel Agent calls vs. Workflow vs. team)
- **new-agent**: collapsed four-phase eight-question wizard into judgment + a short checklist (≤20 lines); kept color-collision check and omit-to-inherit model guidance; trimmed to 60–80 line target
- **new-skill**: kept progressive-disclosure structure guidance; trimmed wizard steps and references list
- **optimize-agents**: rewritten around omit-to-inherit; audit now checks stale tool syntax (old SendMessage schema, stale model IDs), stale model roster (date-versioned IDs), defensive-prose bloat; removed tier-assignment decision tree
- **scaffold**: removed markdown-kanban directory creation (Beads is the tracker); merged `scaffold-silence` skill as a `--silent` flag; `scaffold-silence.sh` moved into scaffold skill directory
- **scaffold-silence**: deleted as a separate skill — functionality merged into `scaffold --silent`
- **install**: added rtk dependency mapping (binary install path, `command -v rtk` check, name-collision note); added headroom dependency mapping (`pip install "headroom-ai[all]"` or `npm install -g headroom-ai`); added Claude Desktop packaging section (zip plugin directory contents, upload as `.zip` to Customize → Personal Plugins → Upload Plugin)
- **bump-version, changelog, create-worktree, update-plugins**: kept jobs; trimmed process narration to essentials
- Plugin distributable via Claude Desktop Personal Plugins — see install skill for packaging instructions

## 2.5.1
- Add `admin/scripts/validate-plugin-list.sh`: scans repo root for plugin dirs (by presence of `.claude-plugin/plugin.json`), cross-checks against the hardcoded PLUGINS array, and exits 1 with a clear diff on mismatch
- `bump-version.sh` and `reinstall-plugin.sh`: call validator on entry; fix stale PLUGINS array (remove retired `office`, add `ideas-funnel`)
- `bump-version` and `changelog` SKILL.md: update valid plugin names list to match
- `bump-version.sh`: strip any stray `version` field from a plugin's `marketplace.json` entry on bump — a stale field there makes `claude plugin install` skip the re-pull

## 2.5.0
- Move `accessibility-scan` to `improve` plugin — measurement skills belong with improvement primitives
- Update `install` skill: add perf-measure deps for improve and drupal-lab; broaden description to cover all installed plugins

## 2.4.3
- `update-plugins` SKILL.md: document single-plugin reinstall syntax (`uninstall` + `install <name>@local`); no `reinstall` command exists, no `--local` flag, no path-based install

## 2.4.2
- `reinstall-plugin.sh`: add missing plugins (lib, workflow, drover, research-lab, improve) to PLUGINS array
- `bump-version.sh`: same fix
- `bump-version` SKILL.md: update valid plugin names list
- `changelog` SKILL.md: update valid plugin names list and tighten description
- `new-agent` SKILL.md: update color table (process-improvement → process-engineer)
- `scaffold` CLAUDE.md template: update retro interview agent list

## 2.4.1
- `scaffold`: creates `.claude/progress.jsonl` for session continuity tracking
- `scaffold`: CLAUDE.md template includes Session Progress Log section with JSONL schema and read/write instructions

## 2.4.0
- New `accessibility-scan` skill: multi-tool a11y audit (Pa11y + axe-core + Lighthouse) that outputs a JSON score tuple for experiment improvement loops

## 2.3.6
- `scaffold-detect` hook: updated references from retired `drupal-module-starter` to `drupal-lab:module-dev-starter`

## 2.3.5
- `admin:bump-version`: updated reinstall instructions to use `/reload-plugins` in the current session instead of starting a new one

## 2.3.4
- `admin:scaffold`: CLAUDE.md and MEMORY.md templates now include ADR section pointing to `~/Vaults/Neurons/Architecture/ADRs/` — every scaffolded project knows to consult accepted ADRs before making architectural decisions

## 2.3.2
- `admin:new-skill`: eval records now write to `Skill-Evals/` directly (removed `shared/` prefix); filesystem-direct write replaces Obsidian CLI check

## 2.3.1
- Fix `reinstall-plugin.sh` verification note — example skill updated from `sprint:changelog` to `admin:changelog sprint --latest`

## 2.3.0
- `admin:changelog` now handles changelogs for all plugins — pass the plugin name as the first argument (e.g. `admin:changelog sprint --latest`); no plugin argument lists available plugins
- `admin:changelog` resolves sibling plugins from the shared cache directory, so no per-plugin changelog skills are needed
- Added `admin:agent-team` skill — sets up a proper agent team using TeamCreate so spawned agents share a communication channel and can coordinate via SendMessage

## 2.2.1
- Fixed `bump-version` skill to use `zsh` instead of `bash` in reinstall command output and code blocks

## 2.2.0
- Added `admin:schedule` skill — create, list, enable, disable, delete, and view logs for macOS launchd scheduled tasks under the `com.chrisweber.*` namespace; supports prompt, skill, and script task types
- Added `admin:schedule ui` — local web dashboard at localhost:7474 showing all scheduled tasks with status, log viewer, and enable/disable/delete actions
- Fixed `admin:new-skill` testing reference to document `--plugin-skill` requirement when evaluating installed skills (omitting it causes 0% recall)

## 2.1.0
- `admin:new-skill` now saves an eval record to the Neurons vault after every skill create/improve pass (`shared/Skill-Evals/<plugin>/<skill-name>/`)
- Eval storage uses `OBSIDIAN_VAULT_NAME` env var with full absolute path; falls back to same path locally if Obsidian not running
- Removed cross-plugin dependency on `lib:vault-store` — eval storage logic is self-contained

## 2.0.0
- Rename `release-notes` skill to `changelog` — invoke as `/admin:changelog`; `/admin:release-notes` no longer works
- Remove `git-ops` plugin from source tree — fully superseded by `admin:create-worktree`
- Remove stale `.claude/settings.json` from `admin/skills/` (leftover dev artifact)
- Add trigger evals and improved description for `admin:new-agent`

## 1.2.2
- Speed up `admin:scaffold` by offloading all filesystem work to `scaffold.sh` — replaces ~17 LLM tool calls with a single bash invocation; CLAUDE.md and MEMORY.md now written from static template files
- Remove `Write` from scaffold skill's allowed-tools (no longer needed)

## 1.2.1
- Fix reinstall-plugin.sh: lower non-empty install assertion threshold from >5 to >2 files so small plugins like ideate pass correctly

## 1.2.0
- Absorb create-worktree skill from retired git-ops plugin — git worktree creation now lives in admin
- Update bump-version PLUGINS array: replace git-ops with retro and ideate to reflect current plugin roster
- Fix reinstall-plugin.sh: lower non-empty install threshold from >5 to >2 files to correctly pass small plugins like ideate; update PLUGINS array and comment to match current roster; remove git-ops@local from settings.json enabledPlugins

## 1.1.1
- Rewrite admin skill descriptions as triggering conditions (CSO audit) — new-agent, new-skill, optimize-agents, and scaffold now open with "Use when..." and include concrete trigger phrases and negative boundaries

## 1.1.0
- Update scaffold-detect.sh with Drupal project detection (composer.json + core/lib/Drupal.php check) and three-state prompting; adds independent `drupalScaffoldComplete` flag
- Update new-agent SKILL.md template to include Error Recovery and Quality Gates sections with guided questions

## 1.0.0
- Initial release — split from agent-squad plugin
- Skills: bump-version, new-agent (was agent-creator), new-skill (was skill-creator), optimize-agents, scaffold, scaffold-silence, update-plugins, release-notes
- Hooks: SessionStart (scaffold-detect.sh)
