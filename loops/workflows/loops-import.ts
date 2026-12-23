// Loops importer as a T3 Workflow: every 5 minutes, code steps only, no agent turn and no launchd.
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

const Counts = Schema.Struct({ units: Schema.Number, inner: Schema.Number, outer: Schema.Number, held: Schema.Number });
const counts = Effect.map(loops(["status", "--json"]), (out) => {
  const units = (JSON.parse(out).units ?? []) as Array<{ loop?: string; held?: boolean }>;
  return {
    units: units.length,
    inner: units.filter((u) => u.loop === "inner").length,
    outer: units.filter((u) => u.loop === "outer").length,
    held: units.filter((u) => u.held).length,
  };
});
const lastJson = (out: string) => JSON.parse(out.trim().split("\n").pop() ?? "{}");
const Published = Schema.Struct({ published: Schema.Number, failed: Schema.Array(Schema.String) });

workflow(
  "loops-import",
  { version: 4, payload: Tick, triggers: [every("5 minutes")], concurrency: 1 },
  Effect.fn(function* () {
    yield* tags(["loops"]);
    const before = yield* step("count-before", { returns: Counts }, counts);
    const out = yield* step("import", { returns: Published }, Effect.map(loops(["import", "--days", "2"]), lastJson));
    const after = yield* step("count-after", { returns: Counts }, counts);
    const failed = out.failed.length ? ` · failed: ${out.failed.join(", ")}` : "";
    yield* title(`Loops import: ${out.published} new event${out.published === 1 ? "" : "s"} · ${after.units} units (${after.held} held)${failed}`);
    return { published: out.published, before, after };
  }),
);
