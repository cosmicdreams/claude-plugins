// Loops outer-loop sensing as a T3 Workflow: every 5 minutes, code steps only, no agent turn and no launchd.
// It runs `loops.py sense`, which reads Slack, DDEV logs and loop health, publishes new signals and one
// source.ran per source, so a broken source shows red on the dashboard instead of "nothing found".
// `loops.py install-workflows` copies this file to ~/.t3/workflows and fills in the Python and loops.py paths below.
import { execFile } from "node:child_process";

const { workflow, step, title, tags, every, Tick } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";

const loops = (args: string[], timeoutMs = 300_000) =>
  Effect.tryPromise({
    try: () =>
      new Promise<string>((resolve, reject) =>
        execFile(PYTHON, ["-I", LOOPS, ...args], { timeout: timeoutMs, maxBuffer: 64 * 1024 * 1024 }, (err, stdout, stderr) =>
          err ? reject(new Error(`loops.py ${args.join(" ")}: ${String(stderr || err.message).slice(0, 800)}`)) : resolve(stdout))),
    catch: (e) => e as Error,
  });

const Finding = Schema.Struct({ subject: Schema.String, need: Schema.String });
const Sensed = Schema.Struct({ published: Schema.Number, failed: Schema.Array(Schema.String) });

workflow(
  "loops-sense",
  { version: 2, payload: Tick, triggers: [every("5 minutes")], concurrency: 1 },
  Effect.fn(function* () {
    yield* tags(["loops"]);
    const out = yield* step("sense", { returns: Sensed },
      Effect.map(loops(["sense"]), (o) => JSON.parse(o.trim().split("\n").pop() ?? "{}")));
    // Diagnose new findings right away. Whether one becomes a ticket is asked once a day, by loops-outer.
    const waiting = yield* step("findings", { returns: Schema.Array(Finding) },
      Effect.map(loops(["outer", "list"]), (o) => JSON.parse(o.trim().split("\n").pop() ?? "[]")));
    for (const f of waiting.filter((f) => f.need === "diagnose").slice(0, 5)) {
      yield* step(`diagnose ${f.subject}`, { returns: Schema.String }, loops(["outer", "diagnose", f.subject]));
    }
    const failed = out.failed.length ? ` · ${out.failed.length} source${out.failed.length === 1 ? "" : "s"} failed` : "";
    yield* title(`Loops sense: ${out.published} new signal${out.published === 1 ? "" : "s"}${failed}`);
    return out;
  }),
);
