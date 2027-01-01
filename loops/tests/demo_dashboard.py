"""Serve the dashboard with made-up acme events, for layout checks and demos. Touches no real data.

Run it with HOME and LOOPS_CONFIG pointed at an empty folder, as tests/layout.headless.mjs does:
    demo_dashboard.py <port> <scenario>
Scenarios:
    attention  one held unit (ACME-42, with a full path) older than the latest events of 25 passing units
    crowd      a step with more held units than fit, so some sit behind "+N", and outer-loop signals waiting
    failing    one source failed, one ran and found nothing, and an event type no step claims
    navigation GitHub and Jira issues, a pull request, and an item without an issue
"""
import datetime as dt
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import loops  # noqa: E402

NOW = dt.datetime.now(dt.timezone.utc)


def event(n, hours, etype, subject, **data):
    when = (NOW - dt.timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    return {"id": "demo-%s-%d" % (subject, n), "source": data.pop("source", "demo"), "type": etype, "subject": subject,
            "time": when, "data": dict({"project": "acme"}, **data)}


def acme_42():
    story = [(50, "signal.received", {"detail": "Slack: search page times out for editors", "source": "mac/sense-slack"}),
             (49, "signal.diagnosed", {"detail": "PHP fatal in SearchController, 14 hits"}),
             (47, "ticket.created", {"detail": "created ACME-42", "tracker": "Jira"}),
             (30, "unit.picked", {"branch": "fix/ACME-42-search"}),
             (29.5, "quick.checked", {"branch": "fix/ACME-42-search", "status": "fail", "held": True, "detail": "lint fail"}),
             (29, "quick.checked", {"branch": "fix/ACME-42-search", "status": "pass"}),
             (27, "proof.finished", {"branch": "fix/ACME-42-search", "status": "FAIL", "held": True,
                                     "detail": "PHPUnit 2 failing"}),
             (25, "proof.finished", {"branch": "fix/ACME-42-search", "status": "PASS"}),
             (24.8, "pr.allowed", {"branch": "fix/ACME-42-search", "detail": "fresh receipt"}),
             (24.7, "pr.opened", {"branch": "fix/ACME-42-search", "pr": 512, "url": "https://example.com/acme/pull/512"}),
             (3, "proof.finished", {"branch": "fix/ACME-42-search", "status": "FAIL", "held": True,
                                    "detail": "visual mobile"})]
    return [event(i, h, t, "ACME-42", key="ACME-42", title="Search page times out for editors", **d)
            for i, (h, t, d) in enumerate(story)]


def scenario(name):
    if name == "attention":
        passing = [event(0, 0.5 - i * 0.01, "quick.checked", "ACME-%d" % (100 + i), key="ACME-%d" % (100 + i),
                         title="Passing item %d" % i, branch="fix/acme-%d" % (100 + i), status="pass")
                   for i in range(25)]
        return acme_42() + passing
    if name == "crowd":
        held = [event(0, 10 - i * 0.1, "proof.finished", "ACME-%d" % (200 + i), key="ACME-%d" % (200 + i),
                      title="Held item %d" % i, branch="fix/acme-%d" % (200 + i), status="FAIL", held=True,
                      detail="unit tests failing") for i in range(14)]
        signals = [event(0, 1 + i, "signal.received", "acme:sig-%d" % i, title="Signal %d" % i, detail="error spike")
                   for i in range(3)]
        return acme_42() + held + signals
    if name == "failing":
        broken = loops.ran("mac/sense-slack", 0, ["HTTP 401: Bad credentials"])
        quiet = loops.ran("mac/sense-health", 0, [])
        odd = event(0, 0.1, "weird.thing", "acme:odd", title="Odd")
        return acme_42() + [broken, quiet, odd]
    if name == "projects":
        example = [event(0, 2 + i, "quick.checked", "example:fix/ex-%d" % i, project="example", title="Example item %d" % i,
                         branch="fix/ex-%d" % i, status="pass") for i in range(2)]
        signal = event(0, 1, "signal.received", "example:sig-1", project="example", title="Example signal", detail="error spike")
        return scenario("attention") + example + [signal]
    if name == "navigation":
        return acme_42() + [
            event(0, 5, "ticket.created", "example#217", project="example", key="example#217", title="GitHub work",
                  url="https://github.com/example/example/issues/217"),
            event(1, 3, "pr.opened", "example:fix/217-work", project="example", branch="fix/217-work", pr=300,
                  title="GitHub work", url="https://github.com/example/example/pull/300"),
            event(0, 2, "quick.checked", "example:fix/other", project="example", title="Work without an issue",
                  branch="fix/other", status="pass"),
            event(0, 1, "unit.picked", "example:fix/218-work", project="example", key="#218",
                  title="Work with a GitHub key only", branch="fix/218-work"),
        ]
    raise SystemExit("unknown scenario " + name)


def main():
    port, name = int(sys.argv[1]), sys.argv[2]
    events = scenario(name)
    if name == "navigation":
        loops.write_private(loops.WIDGET_SETTINGS, '{"jira_base": "https://jira.example.com"}')
        loops.write_private(loops.TESTLAB_PROJECTS, '{"/demo/example": {"repo": "example/example"}}')

    def load():
        state, _ = loops.build_state(events)
        acme = {"slug": "acme", "name": "Acme", "inner": True, "jira": True}
        if name == "navigation":
            state["projects"][0].update(acme)
        else:
            state["projects"] = [acme]
            if name == "projects":
                state["projects"].append({"slug": "example", "name": "Example", "inner": True, "jira": False})
        return state

    server = loops.make_dashboard(loops.Hub(load), "demo", loops.PLUGIN / "dashboard", port)
    print("http://127.0.0.1:%d/?t=demo" % port, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
