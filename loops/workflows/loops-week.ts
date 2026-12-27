// Four numbers about the loops, every Monday: first-try proofs, refusals, signal to merge, and how often Chris stepped
// in. Code steps only. The run's title carries the first number; its result holds all four.
import { execFile } from "node:child_process";

const { workflow, step, title, tags, skip, daily, Tick } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";

const week = Effect.tryPromise({
  try: () => new Promise<string>((resolve, reject) =>
    execFile(PYTHON, ["-I", LOOPS, "week"], { timeout: 120_000 }, (err, stdout, stderr) =>
      err ? reject(new Error(String(stderr || err.message).slice(0, 800))) : resolve(stdout.trim()))),
  catch: (e) => e as Error,
});

workflow(
  "loops-week",
  { version: 1, payload: Tick, triggers: [daily("08:00")], concurrency: 1 },
  Effect.fn(function* () {
    const monday = yield* step("is it Monday", { returns: Schema.Boolean }, Effect.sync(() => new Date().getDay() === 1));
    if (!monday) return yield* skip("the week's numbers are counted on Mondays");
    yield* tags(["loops", "week"]);
    const text = yield* step("count", { returns: Schema.String }, week);
    yield* title(`Loops week: ${text.split("\n")[0]}`);
    return { numbers: text.split("\n") };
  }),
);
