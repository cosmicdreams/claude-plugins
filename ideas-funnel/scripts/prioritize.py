#!/usr/bin/env python3
"""Order collected items by relevance and age. Read-only.

Raw filenames are URL hashes, so path order is random and starves whatever
hashes high. Priority adds distinct keyword hits (capped), a small Hacker News
points signal and the weeks an item has waited. Age has no cap, so every item
eventually reaches the front."""
import argparse
import datetime as dt
import json
from pathlib import Path
import re

MAX_KEYWORD_HITS = 4
MAX_POINTS = 200
POINTS = re.compile(r'^points: (\d+)\b', re.M)
FRONTMATTER = re.compile(r'\A---\n.*?\n---\n', re.S)


def collected_time(vault, relative, record):
    """Collection time as an aware datetime: the index record, else the file's mtime."""
    try:
        value = dt.datetime.fromisoformat(record['collected_at'])
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    except (KeyError, TypeError, ValueError):
        return dt.datetime.fromtimestamp((Path(vault) / relative).stat().st_mtime, dt.timezone.utc)


def keywords(config):
    """Keywords per domain slug; None marks a domain configured inactive."""
    import yaml
    result = {}
    for path in sorted(Path(config).glob('*.yaml')):
        try:
            conf = yaml.safe_load(path.read_text()) or {}
            if conf.get('active') is False:
                result[conf.get('slug') or path.stem] = None
                continue
            words = (conf.get('feeds') or {}).get('keywords') or []
            result[conf.get('slug') or path.stem] = [w.lower() for w in words if isinstance(w, str)]
        except (OSError, AttributeError, yaml.YAMLError):
            continue  # an unreadable domain still sorts by age
    return result


def priority(text, words, age_days):
    body = FRONTMATTER.sub('', text, count=1)
    lowered = body.lower()
    hits = sum(bool(re.search(r'(?<!\w)' + re.escape(w), lowered)) for w in set(words))
    match = POINTS.search(body)
    points = min(int(match[1]), MAX_POINTS) if match else 0
    return min(hits, MAX_KEYWORD_HITS) + points / MAX_POINTS + max(0, age_days) / 7


def select(vault, config, limit=24, max_domains=2, now=None):
    vault = Path(vault)
    now = now or dt.datetime.now(dt.timezone.utc)
    index = json.loads((vault / 'Raw/.url-index.json').read_text())
    words = keywords(config)
    conflicted = {c['url'] for c in index.get('conflicts', [])}
    queues, missing = {}, []
    for relative, record in index['items'].items():
        parts = Path(relative).parts
        if record.get('state') != 'collected' or len(parts) != 4 or parts[:2] != ('Raw', 'Inbox'):
            continue
        if words.get(parts[2], []) is None or conflicted & set(record.get('urls') or []):
            continue
        try:
            text = (vault / relative).read_text(errors='replace')
            age = (now - collected_time(vault, relative, record)).total_seconds() / 86400
        except OSError:
            missing.append(relative)
            continue
        queues.setdefault(parts[2], []).append({
            'item': relative, 'priority': round(priority(text, words.get(parts[2], []), age), 3),
            'age_days': round(age, 1)})
    for queue in queues.values():
        queue.sort(key=lambda e: (-e['priority'], e['item']))
    chosen = sorted(queues, key=lambda d: (-queues[d][0]['priority'], d))[:max_domains]
    return {'selected': {d: queues[d][:limit] for d in chosen},
            'waiting': {d: len(q) for d, q in sorted(queues.items())}, 'missing_files': sorted(missing)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vault', type=Path, required=True)
    parser.add_argument('--config', type=Path, default=Path.home() / '.config/ideas-funnel/domains')
    parser.add_argument('--limit', type=int, default=24)
    args = parser.parse_args()
    try:
        print(json.dumps(select(args.vault, args.config, limit=max(1, args.limit)), indent=2))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, str(exc) + '\n')
