// The outer loop's one human step: once a day, decide which findings become tickets. Drafts are written to one page
// first; a ticket is filed in the project's official tracker only after a yes to that draft. Runs once a day and
// ends within 20 hours, so runs never pile up behind a question.
import { execFile } from "node:child_process";

const { workflow, step, ask, title, tags, daily, Tick } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";
const PER_DAY = 4; // questions a day, five hours each at most

const json = (args: string[]) =>
  Effect.tryPromise({
    try: () =>
      new Promise<any>((resolve, reject) =>
        execFile(PYTHON, ["-I", LOOPS, ...args], { timeout: 120_000, maxBuffer: 16 * 1024 * 1024 }, (err, stdout, stderr) =>
          err ? reject(new Error(`loops.py ${args.join(" ")}: ${String(stderr || err.message).slice(0, 800)}`))
            : resolve(JSON.parse(stdout.trim().split("\n").pop() ?? "{}")))),
    catch: (e) => e as Error,
  });

const Draft = Schema.Struct({ subject: Schema.String, project: Schema.String, title: Schema.String, body: Schema.String,
                              where: Schema.String, priority: Schema.String, digest: Schema.String });
const Drafts = Schema.Struct({ report: Schema.String, drafts: Schema.Array(Draft) });
const Result = Schema.Record(Schema.String, Schema.Unknown);
const PRIORITIES = ["P0", "P1", "P2", "P3", "P4"];

workflow(
  "loops-outer",
  { version: 3, payload: Tick, triggers: [daily("08:30")], concurrency: 1 },
  Effect.fn(function* () {
    yield* tags(["loops", "outer-loop"]);
    const { report, drafts } = yield* step("drafts", { returns: Drafts }, json(["outer", "drafts"]));
    const done: string[] = [];
    for (const [i, d] of drafts.slice(0, PER_DAY).entries()) {
      const answer = yield* ask(`ticket ${d.subject}`, {
        kind: "ticket",
        title: `Ticket ${i + 1} of ${drafts.length} for ${d.project}: "${d.title}". File it in ${d.where} as ${d.priority}? `
          + `The full text is in ${report}.`,
        choices: [`file as ${d.priority}`, ...PRIORITIES.filter((p) => p !== d.priority).map((p) => `file as ${p}`), "not today", "dismiss"],
        timeout: "5 hours",
      });
      const choice = Option.isNone(answer) ? "not today" : answer.value.choice;
      if (choice.startsWith("file as ")) {
        const made = yield* step(`file ${d.subject}`, { returns: Result },
          json(["outer", "create", d.subject, "--priority", choice.slice("file as ".length), "--digest", d.digest]));
        done.push(made.key ? `${made.key} filed` : made.changed ? `${d.title}: the draft changed, so it will be asked again` : `${d.title}: no longer needed`);
      } else if (choice === "dismiss") {
        yield* step(`dismiss ${d.subject}`, { returns: Result }, json(["outer", "dismiss", d.subject]));
        done.push(`${d.title}: dismissed`);
      }
    }
    yield* title(drafts.length ? `Tickets: ${done.join(" · ") || "none filed"}` : "Tickets: nothing to decide");
    return { waiting: drafts.length, done };
  }),
);
