# Dependencies

External tools, runtimes, and credentials the plugins use. Not every plugin needs every tool. Find your plugins in the first table, then install only what they list.

## By plugin

"Optional" means the plugin still works without it: only the named feature is unavailable, or the plugin falls back to other behavior.

| Plugin | Required | Optional |
|--------|----------|----------|
| admin | [python3](#python3) | [Beads](#bd-beads) (`scaffold`), [jq](#jq) (scaffold detection hook), [headroom](#headroom-and-rtk) |
| design-lab | Node 24 / npm, [Figma](#figma) | Pinned Node dependencies and Chromium via `node scripts/lab_setup.ts install playwright` (shared cache); [ddev](#ddev) (Drupal usage counts) |
| golden-rule | macOS (`/usr/bin/sandbox-exec`), [python3](#python3) (`/usr/bin/python3`), Claude Code 2.1.287 or later (mods) | none |
| loops | macOS for now, [python3](#python3), `nats-server` and `nats` (`brew install nats-server nats`), [gh](#gh-github-command-line-tool) (pull request import) | none |
| drover | [python3](#python3), [Acquia credentials](#acli-acquia-command-line-tool) | [node / npm](#node--npm) (web-page reports), [Chrome or Chromium](#chrome-or-chromium) (Portable Document Format reports), [TypeSafe](#typesafe-api-key), [clickhouse](#clickhouse) (access-log trends) |
| drupal-lab | [python3](#python3), [ddev](#ddev), [jq](#jq) | [drupalorg-cli](#drupalorg-cli) (upstream contribution workflows), [twg](#twg) (`sprint-start`, `release-cut`, `branch-audit`), [Beads](#bd-beads) (development-environment slot tracking), [Obsidian](#obsidian), [headroom and rtk](#headroom-and-rtk) |
| ideas-funnel | [python3](#python3), [Obsidian](#obsidian) | [Beads](#bd-beads), [TypeSafe](#typesafe-api-key), [headroom](#headroom-and-rtk) |
| ideate | [node / npm](#node--npm) (`brainstorm`; `diagram` needs Node 22+ for the [Excalidraw CLI](#excalidraw-cli)) | [Obsidian](#obsidian) (archiving) |
| process-lab | [python3](#python3) | [headroom and rtk](#headroom-and-rtk) |
| lib | Per skill: [gh](#gh-github-command-line-tool), [twg](#twg), [Slack connector](#connectors) (`slack`), [ddev](#ddev), [acli](#acli-acquia-command-line-tool), [python3](#python3), [ffmpeg](#ffmpeg), [jq](#jq), [Bun](#bun-and-image-tools), [TestRail credentials](#testrail-credentials), [Obsidian](#obsidian) | [op](#op-1password-command-line-tool), [Cloudflare credentials](#cloudflare-credentials), [image tools](#bun-and-image-tools), [logstream](#acli-acquia-command-line-tool) |
| research-lab | [nlm](#nlm-notebooklm-command-line-tool), [python3](#python3) | [Obsidian](#obsidian), [headroom](#headroom-and-rtk) |
| test-lab | [python3](#python3), [node / npm](#node--npm), [Playwright](#playwright) | [Screaming Frog SEO Spider](#screaming-frog-seo-spider) and [ddev](#ddev) (`assess-accessibility`), [lighthouse](#lighthouse), [hyperfine](#hyperfine), [jq](#jq), [Chrome or Chromium](#chrome-or-chromium), [TestRail credentials](#testrail-credentials) (when TestRail is the source), [TypeSafe](#typesafe-api-key) |
| workshop | [python3](#python3); per integration: [twg](#twg), [gh](#gh-github-command-line-tool), and the host's Slack, Gmail and Google Calendar [connectors](#connectors) | [Obsidian](#obsidian), [TypeSafe](#typesafe-api-key) |

## Quick install

| Tool | Install |
|------|---------|
| [bd (Beads)](#bd-beads) | `brew install beads` |
| [python3](#python3) | built into macOS; `brew install python3` if missing |
| [jq](#jq) | `brew install jq` |
| [node / npm](#node--npm) | `brew install node` |
| [ddev](#ddev) | `brew install ddev/ddev/ddev` (needs Docker) |
| [acli (Acquia)](#acli-acquia-command-line-tool) | see below |
| [gh (GitHub)](#gh-github-command-line-tool) | `brew install gh` |
| [twg](#twg) | `curl -fsSL --retry 2 https://teamwork-graph.atlassian.com/cli/install \| bash` |
| [Connectors](#connectors) (Slack, Gmail, Google Calendar) | signed in through the host's connector settings; nothing to install |
| [op (1Password)](#op-1password-command-line-tool) | see below |
| [Obsidian](#obsidian) | see below |
| [Figma](#figma) | `claude plugin install figma@claude-plugins-official` |
| [Excalidraw CLI](#excalidraw-cli) | `npm i -g @excalidraw/cli` (or run through `npx`) |
| [Playwright](#playwright) | `npm i -D playwright && npx playwright install chromium` (per project) |
| [Chrome or Chromium](#chrome-or-chromium) | any desktop install |
| [clickhouse](#clickhouse) | `brew install --cask clickhouse` (about 1 GB; ask first) |
| [nlm (NotebookLM)](#nlm-notebooklm-command-line-tool) | `uv tool install notebooklm-mcp-cli` |
| [ffmpeg](#ffmpeg) | `brew install ffmpeg` |
| [lighthouse](#lighthouse) | `npm i -g lighthouse` |
| [hyperfine](#hyperfine) | `brew install hyperfine` |
| [Bun and image tools](#bun-and-image-tools) | `brew install oven-sh/bun/bun` |
| [TestRail credentials](#testrail-credentials) | no package; see below |
| [Cloudflare credentials](#cloudflare-credentials) | no package; see below |
| [TypeSafe](#typesafe-api-key) | no package; `export TYPESAFE_API_KEY=...` |
| [headroom and rtk](#headroom-and-rtk) | `pip install "headroom-ai[all]"` |

---

## bd (Beads)

Kanban and issue-tracking database used by plugins that manage project work items.

```bash
brew install beads
```

After installing, initialize the board in your project:

```bash
bd init --prefix project
```

Run `bd init` once per project; a second run errors if the board already exists.

**Used by:** drupal-lab (`ddev` slot tracking), ideas-funnel (`supervise`)

---

## python3

Python 3 runtime for plugin scripts. Built into macOS.

```bash
python3 --version   # should be 3.8+
```

If missing or outdated:

```bash
brew install python3
```

**Used by:** admin (`bump-version`), design-lab (all skills), golden-rule (the shell sandbox bootstrap), drover (all skills), drupal-lab (`browse-drupal-issues`, `module-dev-starter`), ideas-funnel (`ingest`), lib (`log-analyzer`), process-lab (runtime), research-lab (notebook scripts), test-lab (`ingest`), workshop (`sync`, `scout`, `prioritize`)

---

## jq

Processor for structured data on the command line.

```bash
brew install jq
```

**Used by:** drupal-lab (`ddev`), test-lab (`perf-measure`), lib (several skills); optionally admin (scaffold detection hook)

---

## node / npm

Node.js runtime and package manager. Also needed to install `lighthouse` and Playwright.

```bash
brew install node
```

Or use [nvm](https://github.com/nvm-sh/nvm) to manage Node versions. Drover's web-page renderer needs Node 20 or later.

**Used by:** design-lab (`capture`), drover (web-page and Portable Document Format reports), ideate (`brainstorm` canvas, `diagram` through the Excalidraw CLI), test-lab (running generated suites); indirectly lib and workshop through the tools above

---

## ddev

Docker-based PHP and Drupal development environment. Required for every drupal-lab skill that runs phpcs, phpstan, phpunit, drush, or composer inside containers. Needs Docker Desktop or another Docker runtime.

Install through the [official DDEV documentation](https://ddev.readthedocs.io/en/stable/users/install/ddev-installation/):

```bash
brew install ddev/ddev/ddev
```

Drover does not need `ddev` installed; `drover:init` only reads a project's `.ddev/config.yaml` when one exists.

**Used by:** drupal-lab (all development and validation skills), lib (`ddev`)

---

## acli (Acquia command-line tool)

Acquia Cloud Platform command-line tool. Drover calls the Acquia Cloud interface directly with Python, but reads its credentials from `~/.acquia/cloud_api.conf`, which `acli auth:login` creates. `lib:log-analyzer` uses `acli` to fetch logs from Acquia-hosted environments, or `logstream` when that is installed instead.

```bash
curl -OL https://github.com/acquia/cli/releases/latest/download/acli.phar
chmod +x acli.phar
mv acli.phar /usr/local/bin/acli
acli auth:login
```

**Used by:** drover (`acquia-pull`, credentials only), lib (`log-analyzer`)

---

## gh (GitHub command-line tool)

GitHub pull request and issue management.

```bash
brew install gh
gh auth login
```

**Used by:** lib (`github`, `babysit-pr`, `leave-pr-comment`, `upload-to-pr` — the last needs gh 2.99.0 or newer for `--attach`); optionally workshop (GitHub integration in `config`)

---

## twg

Atlassian's official Teamwork Graph command-line tool: Jira, Confluence, Bitbucket, and Rovo search. Replaces jira-cli.

```bash
curl -fsSL --retry 2 https://teamwork-graph.atlassian.com/cli/install | bash
twg login
```

`twg login` signs in through the browser and covers every site in your Atlassian organization. A site owned by another organization needs token sign-in; see `workshop:config`. Enriched and Rovo commands can spend Rovo credits; plain Jira reads do not.

**Used by:** lib (`jira`), workshop (`prioritize`, `config`), drupal-lab (`sprint-start`, `release-cut`, `branch-audit`)

---

## Connectors

Slack, Gmail and Google Calendar are reached through the connectors of the assistant's host: integrations the user signs in to once in the host's connector settings, which the assistant then sees as tools. There is nothing to install and no token to store. No plugin here uses a third-party command-line tool for these services.

A connector acts as the account signed in to the host, so work data is reached from the host signed in with the work account. The Slack connector reaches one workspace per sign-in and does not expose unread state.

**Used by:** lib (`slack`), workshop (`prioritize`, `deploy-post`, `personal-email`, `personal-calendar`)

---

## op (1Password command-line tool)

Used by `lib:testrail` to read the TestRail key from 1Password. Falls back to macOS Keychain, then the `TESTRAIL_API_KEY` environment variable.

Install through the [1Password desktop app](https://developer.1password.com/docs/cli/get-started/) → Settings → Developer → Integrate with 1Password command-line tool.

```bash
op signin
```

**Used by:** lib (`testrail`, optional)

---

## Obsidian

Skills that archive output write into an Obsidian vault. Most write files straight into the vault folder; `lib:vault-store` and `drupal-lab:issue-summary` also call the `obsidian` command-line tool, and `workshop:organize` and `workshop:obsidian-lint` move notes with it so links are updated.

1. Install the [Obsidian](https://obsidian.md) desktop app and open your vault at least once.
2. Turn on the `obsidian` command-line tool that ships with the app, as described at https://help.obsidian.md/cli. Do not install the unrelated npm packages named `obsidian-cli`. The tool talks to the running app, so Obsidian must be open.
3. For link-safe moves, turn on Settings → Files and links → Automatically update internal links. Otherwise every move waits on a dialog in Obsidian.

```bash
obsidian help    # verify
obsidian vault   # prints the vault the current directory belongs to
```

Optional: [Defuddle](https://github.com/kepano/defuddle) (`npm i -g defuddle`) gives `ideas-funnel:ingest` cleaner article text than WebFetch. The official agent skills for Obsidian syntax, Bases, Canvas and the CLI come from `claude plugin install obsidian@obsidian-skills` (marketplace `obsidianmd/obsidian-skills`).

**Vault configuration:** skills default to a vault named `Neurons` at `~/Vaults/Neurons`. Override with the `OBSIDIAN_VAULT_NAME` environment variable.

**Used by:** ideas-funnel (all skills), lib (`archive`, `vault-store`, `vault-search`, `wiki-query`), workshop (`organize`, `obsidian-lint`); optionally ideate (archiving), drupal-lab (`analyze-issue`, `issue-summary`), research-lab (`gather`, `understand`, `synthesize`, `teach`)

---

## Figma

design-lab builds component libraries through Figma's Model Context Protocol server and its `figma-use` and `figma-generate-library` skills, which must load before any Figma write.

```bash
claude plugin install figma@claude-plugins-official
```

Sign in to Figma when the plugin first asks. Connecting Figma under claude.ai connector settings also provides the server, but not the skills.

**Used by:** design-lab (`figma-foundation`, `figma-component`, `figma-index`, `verify`)

---

## Excalidraw CLI

Official Excalidraw command-line tool. `excalidraw render` turns a local `.excalidraw` file into a PNG using an installed Chrome, Edge, Chromium, or Firefox; it needs no account. Needs Node 22 or later.

```bash
npm i -g @excalidraw/cli
excalidraw render drawing.excalidraw --out drawing.png
```

Skills fall back to `npx -y @excalidraw/cli` when it is not installed globally. Set `EXCALIDRAW_BROWSER_PATH` if no browser is found.

**Used by:** ideate (`diagram`)

---

## Playwright

Browser automation. The plugins ship no browser binary; install Playwright and Chromium in the project that needs them.

```bash
npm i -D playwright
npx playwright install chromium
```

**Used by:** test-lab (running generated suites; `assess-accessibility` installs its own Chromium, Firefox and WebKit in its `scripts/checks` folder); lib (`record-demo` narrated walkthroughs); optionally design-lab (`capture`)

---

## Screaming Frog SEO Spider

Licensed desktop crawler, run headless from the command line. The licence unlocks the command line, JavaScript rendering and the accessibility checks. Accept the EULA in the app once.

```bash
brew install --cask screaming-frog-seo-spider
```

**Used by:** test-lab (`assess-accessibility`, through `scripts/frog/frog_crawl.py`)

---

## Chrome or Chromium

Drover renders Portable Document Format reports with a local Chrome or Chromium. Point `DROVER_PDF_BROWSER` at the browser binary if it is not found automatically.

**Used by:** optionally drover (`report`)

---

## clickhouse

Optional and large: the single `clickhouse` binary is about 1 GB, so ask before installing it. Drover uses `clickhouse local` (no server, no account) to summarise each month of Acquia access logs for traffic-trend reports. Error reports do not need it.

- macOS: `brew install --cask clickhouse`
- Linux: `curl https://clickhouse.com/ | sh`, then move `./clickhouse` onto `PATH`

Version 26.10 or newer. Drover looks for `DROVER_CLICKHOUSE` (a path to the binary) first, then `clickhouse` on `PATH`; `python3 drover/scripts/clickhouse.py` prints what it found. `DROVER_CLICKHOUSE_MAX_MEMORY` caps each query's memory in bytes (default 4 GB).

**Used by:** optionally drover (`report`, access-log trends)

---

## nlm (NotebookLM command-line tool)

Command-line access to Google NotebookLM, from the `notebooklm-mcp-cli` package.

```bash
uv tool install notebooklm-mcp-cli     # recommended
pipx install notebooklm-mcp-cli        # alternative
nlm login
```

**Used by:** research-lab (`gather`, `understand`, and other notebook-backed work)

---

## ffmpeg

Audio and video processing. Used by `lib:ffmpeg` for compression, format conversion, and media inspection, and by `lib:record-demo` to cut and compose demo videos.

```bash
brew install ffmpeg
```

**Used by:** lib (`ffmpeg`, `record-demo`)

---

## lighthouse

Web performance and accessibility auditing tool. Produces structured scores that `research-lab:experiment` can use as a metric.

```bash
npm i -g lighthouse
```

**Used by:** test-lab (`perf-measure`)

---

## hyperfine

Command-line benchmarking tool. Produces structured timing results for `test-lab:perf-measure`.

```bash
brew install hyperfine
```

**Used by:** test-lab (`perf-measure`)

---

## Bun and image tools

`lib:image-optimize` needs Bun 1.3.14 or later; its built-in image support covers resizing, rotation, metadata stripping, and encoding to the common web formats.

```bash
brew install oven-sh/bun/bun
```

Install the other tools only when a task needs what Bun cannot do:

| Need | Install |
|------|---------|
| Scalable Vector Graphics, favicons, Photoshop files, TIFF | `brew install imagemagick` · `npm i -g svgo` |
| Animated GIF to animated WebP | `brew install webp` |
| Maximum AVIF compression | `brew install libavif` |
| Lossless JPEG optimization | `brew install mozjpeg` |

**Used by:** lib (`image-optimize`)

---

## TestRail credentials

No package. `lib:testrail` needs the TestRail host, user, and key. It reads the key from 1Password ([op](#op-1password-command-line-tool)), then macOS Keychain, then the `TESTRAIL_API_KEY` environment variable.

**Used by:** lib (`testrail`); optionally test-lab (`ingest`, when TestRail is the source)

---

## Cloudflare credentials

No package. `lib:log-analyzer` adds Cloudflare traffic data when both variables are set:

```bash
export CF_API_TOKEN=...
export CF_ZONE_ID=...
```

**Used by:** lib (`log-analyzer`, optional)

---

## TypeSafe API key

Optional. [TypeSafe](https://docs.typesafe.ai)'s Jev model returns typed judgments (a choice, a yes-or-no probability, a score) that several skills use as an added layer: test-case triage, raw-item ranking and duplicate matching, scout relevance, prioritize action classification, and drover's severity, cause-merging, and ticket-worthiness calls. Nothing to install; each plugin ships its own Python client (`scripts/jev_client.py`).

```bash
export TYPESAFE_API_KEY=...     # from console.typesafe.ai; put it in ~/.zshrc
export JEV_DISABLED=1           # opt out without removing the key
```

Everything works without the key: every skill falls back to its previous behavior and records each verdict's source as `fallback` with a reason. Calls cost fractions of a cent and accept text only.

**Used by:** drover (`report`), ideas-funnel (`ingest`), test-lab (`ingest`), workshop (`scout`, `prioritize`)

---

## headroom and rtk

Optional output compressors. Skills use them when present and skip them otherwise.

`headroom` compresses large artifacts such as logs, fetched articles, and session transcripts:

```bash
pip install "headroom-ai[all]"
# or
npm install -g headroom-ai
```

`rtk` shortens verbose command output. Several unrelated projects share the name; install the "Rust Token Killer" and check with `rtk gain`.

**Used by:** optionally admin, drupal-lab (`ddev`), ideas-funnel (`ingest`), research-lab (`gather`)

## drupalorg-cli

Required for drupal-lab's Drupal.org/GitLab contribution features; unrelated DDEV/Drush site operations work without it. `drupal-lab:config` provisions a checksum-pinned PHAR inside a dedicated feature worktree and executes it through DDEV. Do not install or run host PHP for this dependency. Read `drupal-lab/references/drupalorg-cli.md` for setup, runtime selection, credentials and exact command examples. Existing GitLab access through `DRUPALORG_GITLAB_TOKEN` or `glab` is reused without saving secrets in config. Anonymous discovery does not prove permission to read discussion or post.
