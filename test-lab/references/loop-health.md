# Nightly loop health

The inner loop proves a change against a reviewed profile. Two things decay without anyone noticing: tests become flaky, and the profile's pinned test names drift from the tests a branch actually runs. Loop health finds both, on the target branch, before a change is blamed for them.

`scripts/loop_health.py` takes one enrolled workspace and its entry in `~/.config/test-lab/nightly.json`:

```json
{
  "/path/to/workspace": {
    "tree": "/path/to/workspace/worktrees/loop-health",
    "base": "release/2027-1",
    "prepare": [["ddev", "start", "-y"], ["ddev", "composer", "install", "--no-interaction"], ["ddev", "drush", "deploy", "-y"]]
  }
}
```

The tree is a worktree kept only for health runs, with its own local site. It must be clean, be its own worktree inside the workspace and have the enrolled repository as origin. Each run fetches the target branch, checks it out detached, runs the prepare steps, then runs `verify_change.py --all` twice (`--runs`).

`--all` runs every ready check whatever changed, and keeps going after a failed check so one failure does not hide the rest. A failed preflight still stops the run. The receipt state carries `"all": true`, so a health run can never be used as delivery evidence.

The report compares the runs case by case for JUnit and Playwright checks:

- fails every run: a real failure on the target branch, so not caused by the change under review;
- flaky: passed in one run and failed in another;
- in profile, not run, and ran, not in profile: drift. A draft profile with the cases that ran is written beside the report.

It writes `report.md`, `report.json` and any `profile.draft.json` to `--out`. It never changes the reviewed profile or the policy.

`workflows/loop-health-nightly.ts` is the T3 Workflow around it. It runs nightly at 03:30, and is quiet when every workspace is healthy. Loops reads an unhealthy report and drafts the ticket, unless the report is over three days old or a newer run covers the same branch. The workflow asks only when the tests that ran differ from the reviewed profile. Only the answer "apply draft" copies the draft over the profile, keeping a backup, and re-pins it with `enroll.py`.
