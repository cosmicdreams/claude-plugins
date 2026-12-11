"""Capture two local Drupal deployment rehearsals on a fresh, explicitly selected MySQL project."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from compare_deploy import git, require
from drupal_probe import project
from verify_change import digest


def run(*args):
    return subprocess.check_output(["ddev", *args], text=True, timeout=90).strip()


STEPS = ("updatedb", "config:import", "cache:rebuild", "deploy:hook")

# Use Drupal's file encoding without exporting configuration values to the host.
INVENTORY = r"""
$store = \Drupal::service('config.storage');
$codec = new \Drupal\Core\Config\FileStorage(sys_get_temp_dir());
foreach (array_merge([''], $store->getAllCollectionNames()) as $key) {
  $reader = $key === '' ? $store : $store->createCollection($key);
  $prefix = $key === '' ? '' : str_replace('.', '/', $key) . '/';
  foreach ($reader->listAll() as $object) {
    $record = $reader->read($object);
    if (!is_array($record)) {
      throw new \RuntimeException('Configuration changed during inventory');
    }
    echo hash('sha256', $codec->encode($record)), '  ./', $prefix, $object, ".yml\n";
  }
}
"""


def inventory():
    data = run("drush", "php:eval", INVENTORY)
    result = {}
    for line in data.splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  \./([\w.-]+(?:/[\w.-]+)*\.yml)", line)
        require(match and match[2] not in result and not {".", ".."}.intersection(match[2].split("/")),
                "bad or duplicate inventory row")
        result[match[2]] = match[1]
    require("system.site.yml" in result, "empty Drupal inventory")
    return result


def identity(name, revision):
    root = Path.cwd()
    require(not git("rev-parse", "--show-prefix").strip(), "run from checkout root")
    branch = git("branch", "--show-current").decode().strip()
    require(branch and branch not in ("main", "master") and root.name not in ("main", "master")
            and (root / ".git").is_file(), "use a dedicated linked worktree")
    require(git("rev-parse", "HEAD").decode().strip() == revision, "revision mismatch")
    require(not git("status", "--porcelain"), "dirty rehearsal checkout")
    project(name)


def capture(args):
    require(args.step and all(step in STEPS for step in args.step), "invalid local deployment steps")
    folder = args.inventory.resolve()
    require(not folder.is_relative_to(Path.cwd()), "inventory must be outside checkout")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    prefix = args.role
    require(not any(folder.glob(prefix + "[12].json")), "use a fresh inventory directory")
    require(digest(args.snapshot) == args.sha256, "snapshot mismatch")
    identity(args.project, args.revision)
    result = run("mysql", "-N", "-B", "-e",
                 "SELECT DATABASE(),COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()")
    require(result == "db\t0", "requires an empty local db")

    def logged(label, *command):
        with (folder / (prefix + "." + label)).open("xb") as log:
            subprocess.run(["ddev", *command], stdout=log, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, timeout=360, check=True)

    logged("import", "import-db", "--no-drop", "--file=" + str(args.snapshot.resolve()))
    require(digest(args.snapshot) == args.sha256, "snapshot changed")
    for attempt in (1, 2):
        identity(args.project, args.revision)
        site = json.loads(run("drush", "status", "--fields=drupal-version,db-name,site,bootstrap",
                              "--format=json"))
        core = next(p["version"] for p in json.loads(Path("composer.lock").read_bytes())["packages"]
                    if p["name"] == "drupal/core")
        require(site == {"bootstrap":"Successful", "site":args.site, "db-name":"db",
                         "drupal-version":core}, "runtime does not match site and lock")
        before = inventory()
        for index, step in enumerate(args.step, 1):
            logged(f"deploy{attempt}.{index}", "drush", step, "--yes")
        data = dict(project=args.project, revision=args.revision, snapshot=args.sha256,
                    attempt=attempt, site=site, steps=args.step, before=before, after=inventory())
        identity(args.project, args.revision)
        with (folder / f"{prefix}{attempt}.json").open("x") as stream:
            json.dump(data, stream, sort_keys=True)
        print(prefix, attempt, len(data["before"]), "before,", len(data["after"]), "after")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--site", required=True)
    parser.add_argument("--step", action="append", required=True, choices=STEPS,
                        help="repeat in the project's deployment order")
    parser.add_argument("--revision", required=True)
    parser.add_argument("--role", choices=["base", "candidate"], required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("inventory", type=Path)
    os.umask(0o077)
    capture(parser.parse_args())


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as exc:
        print("UNVERIFIED |", exc)
        sys.exit(2)
