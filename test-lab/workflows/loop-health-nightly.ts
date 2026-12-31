// Nightly loop health as a T3 Code workflow.
//
// For each workspace in ~/.config/test-lab/nightly.json, run scripts/loop_health.py: the full
// proof of the target branch with every check, twice, compared case by case. Quiet when healthy.
// Otherwise it asks Chris, and changes the reviewed profile only on his "apply draft".
//
// Install by copying into ~/.t3/workflows/ after setting INSTALL to an installed test-lab copy.
// Requires Settings → Labs → Workflows. See test-lab/references/loop-health.md.

import { execFile } from "node:child_process";
import { copyFileSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const { workflow, step, ask, title, tags, skip, daily, Tick } = T3;

const HOME = homedir();
const INSTALL = "__TEST_LAB__"; // set at install
const NIGHTLY = join(HOME, ".config/test-lab/nightly.json");
const POLICY = join(HOME, ".config/test-lab/projects.json");
const STATE = join(HOME, ".local/state/test-lab/health");
const PYTHON = "python3"; // found on PATH below
// The server may not share a login shell's PATH; checks call git, ddev and npx.
const PATH = [join(HOME, ".nvm/versions/node/v24.22.1/bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"].join(":");

const sh = (args: string[], timeoutMs: number) =>
  Effect.tryPromise({
    try: () =>
      new Promise<string>((resolve, reject) =>
        execFile(PYTHON, ["-I", ...args], { timeout: timeoutMs, maxBuffer: 16 * 1024 * 1024, env: { ...process.env, PATH } }, (err, stdout, stderr) =>
          // loop_health.py prints one JSON line, also on error (exit 2).
          stdout.trim() ? resolve(stdout) : reject(new Error(String(stderr || err?.message).slice(0, 1500))),
        ),
      ),
    catch: (e) => e as Error,
  });

const Result = Schema.Struct({
  healthy: Schema.optional(Schema.Boolean),
  report: Schema.optional(Schema.String),
  draft: Schema.optional(Schema.NullOr(Schema.String)),
  error: Schema.optional(Schema.String),
});

export default workflow(
  "test-lab-loop-health",
  {
    version: 1,
    payload: Tick,
    triggers: [daily("03:30")],
    concurrency: 1,
    asks: { profile: "Loop health" },
  },
  Effect.fn(function* (tick, run) {
    yield* title(`Loop health ${tick.scheduledAt.slice(0, 10)}`);
    yield* tags(["test-lab", "loop-health"]);
    const workspaces = yield* step(
      "workspaces",
      { returns: Schema.Array(Schema.String) },
      Effect.sync(() => Object.keys(JSON.parse(readFileSync(NIGHTLY, "utf8"))).sort()),
    );
    if (workspaces.length === 0) return yield* skip("no workspace in nightly.json");

    const attention: string[] = [];
    for (const [i, workspace] of workspaces.entries()) {
      const out = join(STATE, workspace.replace(/[^\w.-]+/g, "_"), `${tick.scheduledAt.slice(0, 10)}-${run.id}`);
      const result = yield* step(
        `health-${i}`,
        { returns: Result },
        Effect.map(sh([join(INSTALL, "scripts/loop_health.py"), "--workspace", workspace, "--out", out], 4 * 3600_000), (s) => JSON.parse(s)),
      );
      if (result.error) {
        attention.push(`${workspace}: could not run (${result.error})`);
        continue;
      }
      if (result.healthy) continue;
      attention.push(`${workspace}: ${result.report}`);
      if (!result.draft) continue; // Loops reads the report and drafts the ticket; a second question here is noise.
      const report = readFileSync(result.report!, "utf8").slice(0, 3000);
      const answer = yield* ask(`profile-${i}`, {
        kind: "profile",
        title: `Loop health: the tests that ran differ from the reviewed profile; a draft is at ${result.draft}. Apply it and re-pin?\n\n${report}`,
        choices: ["keep profile", "apply draft"],
        timeout: "20 hours", // ends before the next night's run, so runs never pile up behind a question
      });
      if (Option.isNone(answer) || answer.value.choice !== "apply draft") continue;
      yield* step(
        `apply-${i}`,
        { returns: Schema.String },
        Effect.gen(function* () {
          const profile = JSON.parse(readFileSync(POLICY, "utf8"))[workspace].default.profile as string;
          copyFileSync(profile, `${profile}.bak-${run.id}`);
          copyFileSync(result.draft!, profile);
          return yield* sh([join(INSTALL, "scripts/enroll.py"), "enroll", "--workspace", workspace, "--profile", profile], 60_000);
        }),
      );
    }
    yield* title(attention.length ? `Loop health: ${attention.length} need attention` : "Loop health: all healthy");
  }),
);
