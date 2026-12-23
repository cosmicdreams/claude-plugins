// The outer loop for Loop health findings, as a T3 Workflow: diagnose, file a Beads ticket, then ask Chris
// to accept, change or skip the proposed priority. Only an accepted answer publishes unit.prioritized.
// Code steps only; the one human step is `ask`. `loops.py install-workflows` fills in the paths below.
import { execFile } from "node:child_process";

const { workflow, step, ask, store, title, tags, every, Tick } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";
const PER_RUN = 3; // findings handled per run, so one run never queues a pile of questions

const loops = (args: string[], timeoutMs = 120_000) =>
  Effect.tryPromise({
    try: () =>
      new Promise<string>((resolve, reject) =>
        execFile(PYTHON, ["-I", LOOPS, ...args], { timeout: timeoutMs, maxBuffer: 16 * 1024 * 1024 }, (err, stdout, stderr) =>
          err ? reject(new Error(`loops.py ${args.join(" ")}: ${String(stderr || err.message).slice(0, 800)}`)) : resolve(stdout))),
    catch: (e) => e as Error,
  });
const json = (args: string[]) => Effect.map(loops(args), (o) => JSON.parse(o.trim().split("\n").pop() ?? "{}"));

const Finding = Schema.Struct({ subject: Schema.String, need: Schema.String, project: Schema.String, key: Schema.String,
                                title: Schema.String, ref: Schema.String, proposal: Schema.String });
const Result = Schema.Record(Schema.String, Schema.Unknown);
const PRIORITIES = ["P0", "P1", "P2", "P3", "P4"];
const DAY = 86_400_000;
// A skipped (or unanswered) question waits a day before it is asked again.
const skipped = (key: string) => store.entry(`loops-outer/skipped/${key}`, Schema.String);

workflow(
  "loops-outer",
  { version: 1, payload: Tick, triggers: [every("5 minutes")], concurrency: 1 },
  Effect.fn(function* () {
    yield* tags(["loops", "outer-loop"]);
    const waiting = yield* step("list", { returns: Schema.Array(Finding) }, json(["outer", "list"]));
    const done: string[] = [];
    for (const f of waiting.slice(0, PER_RUN)) {
      let need = f.need, key = f.key, proposal = f.proposal;
      if (need === "diagnose") {
        const d = yield* step(`diagnose ${f.subject}`, { returns: Result }, json(["outer", "diagnose", f.subject]));
        done.push(`${f.subject}: ${d.disposition}`);
        if (d.disposition !== "ticket") continue;
        need = "ticket";
      }
      if (need === "ticket") {
        const t = yield* step(`ticket ${f.subject}`, { returns: Result }, json(["outer", "ticket", f.subject]));
        key = String(t.key);
        proposal = String(t.priority ?? proposal);
        done.push(`${f.subject}: ticket ${key}`);
      }
      const resting = yield* step(`asked lately ${key}`, { returns: Schema.Boolean }, Effect.gen(function* () {
        const last = yield* skipped(key).get;
        return Option.isSome(last) && Date.now() - Date.parse(last.value) < DAY;
      }));
      if (resting) continue;
      const answer = yield* ask(`priority ${key}`, {
        kind: "priority",
        title: `${key}: "${f.title}". Proposed priority ${proposal}. Accept it, pick another, or skip for now?`,
        choices: [`accept ${proposal}`, ...PRIORITIES.filter((p) => p !== proposal), "skip"],
        timeout: "1 day",
      });
      if (Option.isNone(answer) || answer.value.choice === "skip") {
        yield* step(`skip ${key}`, { returns: Schema.Boolean }, Effect.as(skipped(key).set(new Date().toISOString()), true));
        done.push(`${key}: priority skipped`);
        continue;
      }
      const chosen = answer.value.choice.startsWith("accept ") ? proposal : answer.value.choice;
      yield* step(`prioritize ${key}`, { returns: Result }, json(["outer", "prioritize", key, "--priority", chosen]));
      done.push(`${key}: ${chosen}`);
    }
    yield* title(waiting.length ? `Loops outer: ${done.join(" · ") || "nothing to do"}` : "Loops outer: nothing waiting");
    return { waiting: waiting.length, done };
  }),
);
