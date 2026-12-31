// One drafted ticket, one question. loops-outer starts it. A ticket is filed in the project's official tracker only after
// a yes to exactly this draft. It ends within 20 hours, before the next day's question about the same draft.
import { execFile } from "node:child_process";

const { workflow, step, ask, title, tags } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";
const PRIORITIES = ["P0", "P1", "P2", "P3", "P4"];

const json = (args: string[]) =>
  Effect.tryPromise({
    try: () =>
      new Promise<any>((resolve, reject) =>
        execFile(PYTHON, ["-I", LOOPS, ...args], { timeout: 120_000, maxBuffer: 16 * 1024 * 1024 }, (err, stdout, stderr) =>
          err ? reject(new Error(`loops.py ${args.join(" ")}: ${String(stderr || err.message).slice(0, 800)}`))
            : resolve(JSON.parse(stdout.trim().split("\n").pop() ?? "{}")))),
    catch: (e) => e as Error,
  });

const Asked = Schema.Struct({ subject: Schema.String, project: Schema.String, title: Schema.String, where: Schema.String,
                              priority: Schema.String, digest: Schema.String, report: Schema.String, nth: Schema.String });
const Result = Schema.Record(Schema.String, Schema.Unknown);

workflow(
  "loops-ticket",
  { version: 1, payload: Asked, triggers: [], concurrency: 8 },
  Effect.fn(function* (d: typeof Asked.Type) {
    yield* tags(["loops", "outer-loop"]);
    yield* title(`Ticket for ${d.project}: ${d.title}`.slice(0, 200));
    const answer = yield* ask(`ticket ${d.subject}`, {
      kind: "ticket",
      title: `Ticket ${d.nth} for ${d.project}: "${d.title}". File it in ${d.where} as ${d.priority}? The full text is in ${d.report}.`,
      choices: [`file as ${d.priority}`, ...PRIORITIES.filter((p) => p !== d.priority).map((p) => `file as ${p}`), "not today", "dismiss"],
      timeout: "20 hours",
    });
    const choice = Option.isNone(answer) ? "unanswered" : answer.value.choice;
    let done = choice;
    if (choice.startsWith("file as ")) {
      const made = yield* step("file", { returns: Result },
        json(["outer", "create", d.subject, "--priority", choice.slice("file as ".length), "--digest", d.digest]));
      done = made.key ? `${made.key} filed` : made.changed ? "the draft changed, so it will be asked again" : "no longer needed";
    } else if (choice === "dismiss") {
      yield* step("dismiss", { returns: Result }, json(["outer", "dismiss", d.subject]));
      done = "dismissed";
    }
    yield* title(`Ticket ${done}: ${d.title}`.slice(0, 200));
    return { done };
  }),
);
