#!/usr/bin/env python3
"""Emit a read-only snapshot for an ideas-funnel dispatcher."""
import argparse
import datetime as dt
import json
import math
import re
import subprocess
import sys
from pathlib import Path

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from compounding import analyze as analyze_compounding, split_frontmatter
from prioritize import collected_time

ADVENTURE_STATUS = re.compile(r'^status:[ \t]*(.+)$', re.M)
TERMINAL_STATES = ('ingested', 'skipped', 'rejected')
DEFAULT_READY_CAP = 5
# Two pulls and one ingest a day, plus slack for a run that starts late.
LATE_AFTER_HOURS = {'pull': 26, 'ingest': 30}


def allowance(command, max_age):
    try:
        result = subprocess.run([str(command), '--json'], capture_output=True, text=True, timeout=15, check=True)
        pools = json.loads(result.stdout)
        if not isinstance(pools, list):
            raise ValueError('expected a list of pools')
        output = {}
        for pool in pools:
            windows = pool.get('windows') or []
            name = pool.get('pool')
            if not isinstance(name, str):
                continue
            valid = bool(windows) and all(
                type(w.get('remaining_pct')) in (int, float)
                and math.isfinite(w['remaining_pct'])
                and 0 <= w['remaining_pct'] <= 100
                and type(w.get('age_minutes')) in (int, float)
                and math.isfinite(w['age_minutes'])
                and 0 <= w['age_minutes'] < max_age
                and not w.get('stale', False)
                for w in windows
            ) and not pool.get('stale', False)
            output[name] = {'available': valid and all(w['remaining_pct'] >= 20 for w in windows),
                            'windows': windows, 'fresh': valid}
        return output, None
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError) as exc:
        return {}, str(exc)


def parse_time(value):
    try:
        parsed = dt.datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def activity(records, last_pull, now):
    """When pull and ingest last ran, and which are late. A sleeping Mac starts
    no scheduled task and reports nothing, so lateness is judged from the data."""
    # A released claim keeps started_at but returns to collected: nothing was ingested.
    started = [t for t in (parse_time(r.get('started_at')) for r in records.values()
                           if r.get('state') != 'collected') if t]
    times = {'pull': parse_time(last_pull), 'ingest': max(started, default=None)}
    ages = {k: round((now - t).total_seconds() / 3600, 1) if t else None for k, t in times.items()}
    return {'last': {k: t.isoformat() if t else None for k, t in times.items()}, 'hours_ago': ages,
            'late': [k for k, hours in ages.items() if hours is None or hours > LATE_AFTER_HOURS[k]],
            'ingest_days_last_7': len({t.astimezone().date() for t in started if (now - t).days < 7})}


def feed_yield(records):
    """Outcome counts per feed, for items collected since feeds were recorded."""
    result = {}
    for record in records.values():
        if record.get('feed'):
            counts = result.setdefault(record['feed'], {})
            counts[record['state']] = counts.get(record['state'], 0) + 1
    return result


def pipeline_state(vault, now=None):
    """Everything known from vault files alone: no allowance command, no graph analysis."""
    now = now or dt.datetime.now(dt.timezone.utc)
    def load(relative, default):
        try:
            return json.loads((vault / relative).read_text())
        except FileNotFoundError:
            return default
        except (OSError, ValueError):
            return {'error': 'unreadable ' + relative}
    index = load('Raw/.url-index.json', {})
    runs = load('_meta/ideas-funnel-pull.json', {})
    records = index.get('items', {})
    domains = {}
    inbox = vault / 'Raw/Inbox'
    for domain in sorted(p for p in inbox.glob('*') if p.is_dir()):
        files = [p for p in domain.glob('*.md') if p.name.lower() != 'readme.md']
        found = {p: records.get(str(p.relative_to(vault)), {}) for p in files}
        waiting = [p for p, r in found.items() if r.get('state') not in TERMINAL_STATES + ('failed',)]
        domains[domain.name] = {'waiting': len(waiting),
            'failed': sum(r.get('state') == 'failed' for r in found.values()),
            'stale_over_7_days': sum((now - collected_time(vault, p.relative_to(vault), found[p])).days >= 7
                                     for p in waiting),
            'unindexed': [str(p.relative_to(vault)) for p in files if str(p.relative_to(vault)) not in records][:20]}
    lease = load('_meta/ideas-funnel-owner.json', {})
    states = {state: sum(r.get('state') == state for r in records.values())
              for state in ('collected', 'processing', 'ingested', 'failed', 'skipped', 'rejected')}
    summary = {'states': states, 'conflicts': index.get('conflicts', [])[:20],
               'conflict_count': len(index.get('conflicts', [])), 'error': index.get('error')}
    adventures = {}
    idea_files = []
    adv_dir = vault / 'Next-Adventures'
    if adv_dir.is_dir():
        for p in sorted(adv_dir.glob('*.md')):
            if p.name.lower() in ('readme.md', '_index.md'):
                continue
            fm, _ = split_frontmatter(p.read_text(errors='ignore'))
            m = ADVENTURE_STATUS.search(fm)
            st = m.group(1).strip().strip('"\'') if m else 'unknown'
            adventures[st] = adventures.get(st, 0) + 1
            if st == 'idea':
                idea_files.append((p.stat().st_mtime, str(p.relative_to(vault))))
    idea_files.sort()
    ready_count = adventures.get('ready', 0)
    adventures_triage = {
        'counts': adventures,
        'idea_count': adventures.get('idea', 0),
        'ready_count': ready_count,
        'ready_cap': DEFAULT_READY_CAP,
        'ready_cap_exceeded': ready_count > DEFAULT_READY_CAP,
        'new_adventures_allowed': ready_count <= DEFAULT_READY_CAP,
        'oldest_ideas': [path for _, path in idea_files[:5]],
    }
    dead_or_failing_feeds = []
    for dom_rep in (runs.get('domains') or []) if isinstance(runs, dict) else []:
        errs = dom_rep.get('errors') or []
        redir = dom_rep.get('redirects_skipped', 0)
        if errs or (dom_rep.get('created', 0) == 0 and redir > 0):
            dead_or_failing_feeds.append({
                'domain': dom_rep.get('domain'),
                'created': dom_rep.get('created', 0),
                'redirects_skipped': redir,
                'error_count': len(errs),
                'errors': errs[:5],
            })
    return {'run_owner': lease, 'url_index': summary, 'last_pull': runs, 'generated_at': now.isoformat(),
            'activity': activity(records, runs.get('at') if isinstance(runs, dict) else None, now),
            'domains': domains, 'adventures': adventures, 'adventures_triage': adventures_triage,
            'feed_yield': feed_yield(records), 'dead_or_failing_feeds': dead_or_failing_feeds}


def snapshot(vault, command, max_age=360):
    pools, error = allowance(command, max_age)
    return {**pipeline_state(vault), 'compounding': analyze_compounding(vault)['summary'],
            'allowance': pools, 'allowance_error': error}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vault', type=Path, required=True)
    parser.add_argument('--allowance', type=Path, default=Path.home() / 'bin' / 'allowance')
    parser.add_argument('--max-age-minutes', type=int, default=360)
    args = parser.parse_args()
    if not args.vault.is_dir() or args.max_age_minutes < 0:
        parser.error('vault must exist and max age must be nonnegative')
    print(json.dumps(snapshot(args.vault, args.allowance, args.max_age_minutes), indent=2))


if __name__ == '__main__':
    main()
