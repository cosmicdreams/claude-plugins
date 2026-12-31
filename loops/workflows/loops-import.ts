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
// Work a failed check or a reviewer sent back: one loops-rework run per reason. The key makes a repeat the same run,
// so the question is asked once, and this workflow never waits for the answer.
const T3_CLI = "__T3__";
const Back = Schema.Struct({ unit: Schema.String, title: Schema.String, why: Schema.String, key: Schema.String,
                             checkout: Schema.String, t3_project: Schema.String, new: Schema.Boolean, auto: Schema.Boolean });
const startRework = (b: typeof Back.Type) =>
  Effect.tryPromise({
    try: () => new Promise<boolean>((resolve, reject) =>
      execFile(T3_CLI, ["workflow", "start", "loops-rework", "--key", b.key, "--input", JSON.stringify(b)], { timeout: 60_000 },
        (err, _out, stderr) => (err ? reject(new Error(String(stderr || err.message).slice(0, 500))) : resolve(true)))),
    catch: (e) => e as Error,
  });
// The next prioritized ticket in each project that asked for it: one loops-pickup run each, never waited for.
const Next = Schema.Struct({ unit: Schema.String, title: Schema.String, key: Schema.String });
// Reminding and picking up answer with what went wrong instead of failing: the import before them has done its work.
const Extra = Schema.Struct({ next: Schema.Array(Next), error: Schema.String });
const extra = (command: string, args: string[]) =>
  Effect.promise(() => new Promise<typeof Extra.Type>((resolve) =>
    execFile(command, args, { timeout: 180_000 }, (err, stdout, stderr) => {
      const said = String(stdout).trim().split("\n").pop() ?? "";
      resolve({ next: !err && said.startsWith("[") ? JSON.parse(said) : [],
                error: err ? String(stderr || stdout || err.message).trim().slice(0, 300) : "" });
    })));
const startPickup = (n: typeof Next.Type) =>
  extra(T3_CLI, ["workflow", "start", "loops-pickup", "--key", n.key, "--input", JSON.stringify(n)]);
const startAct = (n: typeof Next.Type) =>
  extra(T3_CLI, ["workflow", "start", "loops-act", "--key", n.key, "--input", JSON.stringify(n)]);
const lastJson = (out: string) => JSON.parse(out.trim().split("\n").pop() ?? "{}");
const Published = Schema.Struct({ published: Schema.Number, failed: Schema.Array(Schema.String) });

workflow(
  "loops-import",
  { version: 7, payload: Tick, triggers: [every("5 minutes")], concurrency: 1 },
  Effect.fn(function* () {
    yield* tags(["loops"]);
    const before = yield* step("count-before", { returns: Counts }, counts);
    const out = yield* step("import", { returns: Published }, Effect.map(loops(["import", "--days", "2"]), lastJson));
    const after = yield* step("count-after", { returns: Counts }, counts);
    // T3 shows a workflow's question only on its Workflows page, so say each one until it is answered.
    const said = yield* step("remind", { returns: Extra }, extra(PYTHON, ["-I", LOOPS, "remind"]));
    const pick = yield* step("pick up", { returns: Extra }, extra(PYTHON, ["-I", LOOPS, "pickup"]));
    const wrong = [...out.failed, ...(said.error ? ["remind"] : []), ...(pick.error ? ["pick up"] : [])];
    for (const n of pick.next) {
      const started = yield* step(`start ${n.key}`, { returns: Extra }, startPickup(n));
      if (started.error) wrong.push(`start ${n.unit}`);
    }
    // Next steps that are Loops' own, in projects that opted in: one loops-act run per agent, never waited for.
    const act = yield* step("act", { returns: Extra }, extra(PYTHON, ["-I", LOOPS, "act"]));
    if (act.error) wrong.push("act");
    for (const n of act.next) {
      const started = yield* step(`act on ${n.key}`, { returns: Extra }, startAct(n));
      if (started.error) wrong.push(`act on ${n.unit}`);
    }
    const back = yield* step("sent-back", { returns: Schema.Array(Back) }, Effect.map(loops(["rework"]), lastJson));
    for (const b of back.filter((b) => b.new && b.t3_project && !b.auto)) {
      yield* step(`ask about ${b.key}`, { returns: Schema.Boolean }, startRework(b));
    }
    const failed = wrong.length ? ` · failed: ${wrong.join(", ")}` : "";
    yield* title(`Loops import: ${out.published} new event${out.published === 1 ? "" : "s"} · ${after.units} units (${after.held} held)${failed}`);
    return { published: out.published, before, after };
  }),
);
