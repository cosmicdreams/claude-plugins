// One agent for one next step that is Loops' own, in a project listed under `act` in loops.json. loops-import starts it.
// It never merges, deletes, files a ticket or posts; `loops.py act` records the answer.
import { execFile } from "node:child_process";

const { workflow, step, agent, title, tags } = T3;
const PYTHON = "__PYTHON__";
const LOOPS = "__LOOPS__";

const Next = Schema.Struct({ unit: Schema.String, title: Schema.String, key: Schema.String });
const Model = Schema.Struct({ instanceId: Schema.String, model: Schema.String,
                              options: Schema.Array(Schema.Struct({ id: Schema.String, value: Schema.String })) });
const Started = Schema.Struct({ unit: Schema.String, title: Schema.String, t3_project: Schema.String, model: Model,
                                brief: Schema.String });
const Worked = Schema.Struct({ outcome: Schema.String, summary: Schema.String, title: Schema.String, body: Schema.String,
                               priority: Schema.String });

const loops = (args: string[]) =>
  Effect.promise(() => new Promise<{ out: string; error: string }>((resolve) =>
    execFile(PYTHON, ["-I", LOOPS, ...args], { timeout: 180_000, maxBuffer: 8 * 1024 * 1024 }, (err, stdout, stderr) =>
      resolve({ out: String(stdout).trim().split("\n").pop() ?? "",
                error: err ? String(stdout || stderr || err.message).trim().slice(0, 300) : "" }))));
const Said = Schema.Struct({ out: Schema.String, error: Schema.String });

workflow(
  "loops-act",
  { version: 1, payload: Next, triggers: [], concurrency: 8 },
  Effect.fn(function* (next: typeof Next.Type) {
    yield* tags(["loops", "act"]);
    yield* title(`Loops: ${next.title}`.slice(0, 200));
    const begun = yield* step("start", { returns: Said }, loops(["act", next.unit]));
    if (begun.error) {  // loops-import lists it again, under a new key
      yield* title(`Not started: ${next.unit}, ${begun.error}`.slice(0, 200));
      return { unit: next.unit, ok: false };
    }
    const start = yield* step("brief", { returns: Started }, Effect.sync(() => JSON.parse(begun.out)));
    const work = yield* agent("work", {
      project: start.t3_project,
      model: start.model,
      title: `Loops: ${start.title}`.slice(0, 80),
      brief: `${start.brief}\n\nLeave a field you were not asked for empty.`,
      returns: Worked,
      timeout: "3 hours",
    });
    const done = yield* step("record", { returns: Said }, loops(["act", next.unit, "--result", JSON.stringify(work.value)]));
    yield* title(`Loops: ${work.value.outcome}, ${start.title}`.slice(0, 200));
    return { unit: next.unit, ok: !done.error };
  }),
);
