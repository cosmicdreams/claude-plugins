// A prioritized ticket, worked to an open pull request. loops-import starts one run per ticket; the ticket was approved
// and given its priority already, so nothing is asked here. It never merges: that decision stays with a person.
import { execFile } from "node:child_process";

const { workflow, step, agent, title, tags } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";
// Tier 5 (unsupervised work) in ~/.claude/model-routing.md as of 2026-12-22. `pickup.allowance` in loops.json watches this pool.
const MODEL = { instanceId: "codex", model: "gpt-6.2-sol", options: [{ id: "reasoningEffort", value: "medium" }] };

const Next = Schema.Struct({ unit: Schema.String, title: Schema.String, key: Schema.String });
const Started = Schema.Struct({ unit: Schema.String, title: Schema.String, checkout: Schema.String, branch: Schema.String,
                                t3_project: Schema.String, brief: Schema.String });
const Worked = Schema.Struct({ pull_request: Schema.String, summary: Schema.String, stopped_because: Schema.String,
                               findings: Schema.Array(Schema.String) });

const loops = (args: string[]) =>
  Effect.tryPromise({
    try: () => new Promise<string>((resolve, reject) =>
      execFile(PYTHON, ["-I", LOOPS, ...args], { timeout: 180_000, maxBuffer: 8 * 1024 * 1024 }, (err, stdout, stderr) =>
        err ? reject(new Error(String(stdout || stderr || err.message).slice(0, 800))) : resolve(stdout))),
    catch: (e) => e as Error,
  });

workflow(
  "loops-pickup",
  { version: 1, payload: Next, triggers: [] },
  Effect.fn(function* (next: typeof Next.Type) {
    yield* tags(["loops", "pickup"]);
    yield* title(`Picking up ${next.unit}: ${next.title}`);
    const start = yield* step("start", { returns: Started },
      Effect.map(loops(["pickup", next.unit]), (o) => JSON.parse(o.trim().split("\n").pop() ?? "{}")));
    const work = yield* agent("work", {
      project: start.t3_project,
      model: MODEL,
      title: `${start.unit}: ${start.title}`.slice(0, 80),
      brief: `${start.brief}\n\nReturn the pull request's address, or an empty string and why you stopped. List new problems you found as findings.`,
      returns: Worked,
      timeout: "3 hours",
    });
    const made = work.value.pull_request;
    yield* title((made ? `Ready for you: ${start.unit}, ${start.title}` : `Stopped: ${start.unit}, ${work.value.stopped_because}`).slice(0, 200));
    yield* step("tell", { returns: Schema.String },
      loops(["notify", made ? "Loops: a pull request is ready" : "Loops: work stopped", `${start.title}. ${made || work.value.stopped_because}`]));
    return { ...work.value, branch: start.branch };
  }),
);
