// Work that a failed check or a reviewer sent back to Edit. loops-import starts one run per reason; this run asks
// Chris whether an agent should take it, and starts one only on a yes. Nothing here merges or answers a reviewer.
// One agent per project: "packet" fails while another is at work there, and resuming the run tries again.
import { execFile } from "node:child_process";

const { workflow, step, agent, ask, title, tags } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";
// Tier 4 (multi-file work, debugging) in ~/.claude/model-routing.md as of 2026-12-22.
const MODEL = { instanceId: "codex", model: "gpt-6.1-terra", options: [{ id: "reasoningEffort", value: "high" }] };

const Back = Schema.Struct({ unit: Schema.String, title: Schema.String, why: Schema.String, key: Schema.String,
                             checkout: Schema.String, t3_project: Schema.String, new: Schema.Boolean });
const Fixed = Schema.Struct({ pushed: Schema.Boolean, commit: Schema.String, summary: Schema.String,
                              replies: Schema.Array(Schema.String) });

const packet = (unit: string, how: string) =>
  Effect.tryPromise({
    try: () => new Promise<string>((resolve, reject) =>
      execFile(PYTHON, ["-I", LOOPS, "rework", unit, how], { timeout: 120_000, maxBuffer: 8 * 1024 * 1024 }, (err, stdout, stderr) =>
        err ? reject(new Error(String(stderr || err.message).slice(0, 800))) : resolve(stdout))),
    catch: (e) => e as Error,
  });

workflow(
  "loops-rework",
  { version: 2, payload: Back, triggers: [] },
  Effect.fn(function* (back: typeof Back.Type) {
    yield* tags(["loops", "rework"]);
    yield* title(`Sent back: ${back.title}`);
    const answer = yield* ask("who fixes it", {
      kind: "rework",
      title: `${back.unit}: "${back.title}" was sent back. ${back.why}. Start an agent to fix it, prove it and push to its branch?`,
      choices: ["start an agent", "I will take it"],
      timeout: "1 day",
    });
    if (Option.isNone(answer) || answer.value.choice !== "start an agent") return { started: false };
    const brief = yield* step("packet", { returns: Schema.String }, packet(back.unit, "--claim"));
    const fixed = yield* agent("fix", {
      project: back.t3_project,
      model: MODEL,
      title: `Fix: ${back.title}`.slice(0, 80),
      brief: `${brief}\n\nRules: work only in that checkout and on that branch; do not create a worktree. Read the project's `
        + `instructions first. Commit, run the project's proof, then push to the same branch. Do not merge, do not force-push, `
        + `and do not post on GitHub: return the reply you suggest for each reviewer comment instead. If the checkout has `
        + `uncommitted work or its commit is not the one on GitHub, change nothing and say so.`,
      returns: Fixed,
      timeout: "3 hours",
    });
    yield* step("release", { returns: Schema.String }, packet(back.unit, "--release"));
    yield* title(`${fixed.value.pushed ? "Fixed and pushed" : "Not fixed"}: ${back.title}`);
    return { started: true, ...fixed.value };
  }),
);
