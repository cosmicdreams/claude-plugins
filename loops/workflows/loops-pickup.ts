// A prioritized ticket, worked to an open pull request. loops-import starts one run per ticket; the ticket was approved
// and given its priority already, so nothing is asked here. It never merges: that decision stays with a person.
import { execFile } from "node:child_process";

const { workflow, step, agent, title, tags } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";
// The model is the first in `pickup.models` (loops.json) whose account has allowance left when the work starts.
const Model = Schema.Struct({ instanceId: Schema.String, model: Schema.String,
                              options: Schema.Array(Schema.Struct({ id: Schema.String, value: Schema.String })) });

const Next = Schema.Struct({ unit: Schema.String, title: Schema.String, key: Schema.String });
const Started = Schema.Struct({ unit: Schema.String, title: Schema.String, checkout: Schema.String, branch: Schema.String,
                                t3_project: Schema.String, model: Model, brief: Schema.String });
const Worked = Schema.Struct({ pull_request: Schema.String, summary: Schema.String, stopped_because: Schema.String,
                               findings: Schema.Array(Schema.String) });

const loops = (args: string[]) =>
  Effect.tryPromise({
    try: () => new Promise<string>((resolve, reject) =>
      execFile(PYTHON, ["-I", LOOPS, ...args], { timeout: 180_000, maxBuffer: 8 * 1024 * 1024 }, (err, stdout, stderr) =>
        err ? reject(new Error(String(stdout || stderr || err.message).slice(0, 800))) : resolve(stdout))),
    catch: (e) => e as Error,
  });

const begin = (unit: string) =>
  Effect.promise(() => new Promise<{ start: typeof Started.Type | null; error: string }>((resolve) =>
    execFile(PYTHON, ["-I", LOOPS, "pickup", unit], { timeout: 180_000, maxBuffer: 8 * 1024 * 1024 }, (err, stdout, stderr) =>
      resolve(err ? { start: null, error: String(stderr || stdout || err.message).trim().slice(0, 300) }
        : { start: JSON.parse(stdout.trim().split("\n").pop() ?? "null"), error: "" }))));

workflow(
  "loops-pickup",
  { version: 1, payload: Next, triggers: [], concurrency: 8 },
  Effect.fn(function* (next: typeof Next.Type) {
    yield* tags(["loops", "pickup"]);
    yield* title(`Picking up ${next.unit}: ${next.title}`);
    const begun = yield* step("start", { returns: Schema.Struct({ start: Schema.NullOr(Started), error: Schema.String }) }, begin(next.unit));
    const start = begun.start;
    if (!start) {  // loops-import asks again tomorrow, under a new key
      yield* title(`Not started: ${next.unit}, ${begun.error}`.slice(0, 200));
      yield* step("say why", { returns: Schema.String }, loops(["notify", `Loops could not start ${next.unit}`, begun.error, "--unit", next.unit]));
      return { pull_request: "", summary: "", stopped_because: begun.error, findings: [], branch: "" };
    }
    const work = yield* agent("work", {
      project: start.t3_project,
      model: start.model,
      title: `${start.unit}: ${start.title}`.slice(0, 80),
      brief: `${start.brief}\n\nReturn the pull request's address, or an empty string and why you stopped. List new problems you found as findings.`,
      returns: Worked,
      timeout: "3 hours",
    });
    const made = work.value.pull_request;
    yield* title((made ? `Ready for you: ${start.unit}, ${start.title}` : `Stopped: ${start.unit}, ${work.value.stopped_because}`).slice(0, 200));
    yield* step("tell", { returns: Schema.String },
      loops(["notify", made ? "Loops: a pull request is ready" : "Loops: work stopped", `${start.title}. ${made || work.value.stopped_because}`, "--unit", start.unit]));
    return { ...work.value, branch: start.branch };
  }),
);
