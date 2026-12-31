// The outer loop's one human step: once a day, ask which findings become tickets. Drafts are written to one page first,
// then each question is its own loops-ticket run, so every one stays open until shortly before the next day's.
import { execFile } from "node:child_process";

const { workflow, step, title, tags, daily, Tick } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";
const T3_CLI = "__T3__";
const PER_DAY = 4; // questions a day

const run = (command: string, args: string[]) =>
  Effect.tryPromise({
    try: () =>
      new Promise<string>((resolve, reject) =>
        execFile(command, args, { timeout: 120_000, maxBuffer: 16 * 1024 * 1024 }, (err, stdout, stderr) =>
          err ? reject(new Error(`${args.slice(0, 4).join(" ")}: ${String(stderr || err.message).slice(0, 800)}`)) : resolve(stdout))),
    catch: (e) => e as Error,
  });

const Draft = Schema.Struct({ subject: Schema.String, project: Schema.String, title: Schema.String, body: Schema.String,
                              where: Schema.String, priority: Schema.String, digest: Schema.String });
const Drafts = Schema.Struct({ report: Schema.String, drafts: Schema.Array(Draft) });

workflow(
  "loops-outer",
  { version: 5, payload: Tick, triggers: [daily("08:30")], concurrency: 1 },
  Effect.fn(function* () {
    yield* tags(["loops", "outer-loop"]);
    const { report, drafts, day } = yield* step("drafts", { returns: Schema.Struct({ ...Drafts.fields, day: Schema.String }) },
      Effect.map(run(PYTHON, ["-I", LOOPS, "outer", "drafts"]), (out) =>
        ({ ...JSON.parse(out.trim().split("\n").pop() ?? "{}"), day: new Date().toISOString().slice(0, 10) })));
    const asked = drafts.slice(0, PER_DAY);
    for (const [i, d] of asked.entries()) {
      const { body: _, ...rest } = d;
      const input = JSON.stringify({ ...rest, report, nth: `${i + 1} of ${drafts.length}` });
      yield* step(`ask about ${d.subject}`, { returns: Schema.Boolean },
        Effect.map(run(T3_CLI, ["workflow", "start", "loops-ticket", "--key", `ticket-${d.digest}-${day}`, "--input", input]), () => true));
    }
    yield* title(asked.length ? `Tickets: ${asked.length} asked${drafts.length > asked.length ? `, ${drafts.length - asked.length} tomorrow` : ""}`
      : "Tickets: nothing to decide");
    return { waiting: drafts.length, asked: asked.length };
  }),
);
