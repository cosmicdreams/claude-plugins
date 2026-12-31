#!/usr/bin/env python3
"""Adventure schema and exact-source checks, status edits, and bounded auto-parking."""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import tempfile
import yaml
from runtime import canonical, locked, read_json

KEY = re.compile(r'^([A-Za-z_][\w-]*):')


def frontmatter(path):
    text = path.read_text()
    if not text.startswith('---\n'):
        return {}
    return yaml.safe_load(text.split('---', 2)[1]) or {}


def identity(source):
    return canonical(source) if source.startswith(('http://', 'https://')) else source


def matches(vault, source):
    key = identity(source)
    found, warnings = [], []
    for path in sorted((vault / 'Next-Adventures').glob('*.md')):
        if path.name == 'README.md':
            continue
        try:
            existing = frontmatter(path).get('source')
            if isinstance(existing, str) and identity(existing) == key:
                found.append(path.name)
        except (ValueError, AttributeError, TypeError, yaml.YAMLError) as exc:
            warnings.append({'file': path.name, 'warning': str(exc)})
    return {'matches': found, 'warnings': warnings}


def check(vault):
    issues, sources = [], {}
    for path in sorted((vault / 'Next-Adventures').glob('*.md')):
        if path.name == 'README.md':
            continue
        try:
            data = frontmatter(path)
            errors = []
            for field in ('type', 'title', 'summary', 'date', 'status', 'source', 'tags'):
                if not data.get(field):
                    errors.append('missing ' + field)
            if data.get('type') != 'adventure':
                errors.append('legacy or invalid type')
            status = data.get('status')
            if status not in ('idea','shaped','ready','running','done','parked','killed'):
                errors.append('legacy or invalid status')
            for field in ('payoff', 'tier'):
                if field in data and (type(data[field]) is not int or not 1 <= data[field] <= 5):
                    errors.append('invalid ' + field)
            if 'cost' in data and data['cost'] not in ('S','M','L'):
                errors.append('invalid cost')
            if status in ('shaped','ready'):
                for field in ('payoff','cost','first_step'):
                    if not data.get(field):errors.append('missing ' + field)
            if status == 'parked' and not data.get('revisit_when'):
                errors.append('missing revisit_when')
            if data.get('date'):
                datetime.date.fromisoformat(str(data['date']))
            if data.get('tags') and not isinstance(data['tags'], list):
                errors.append('tags must be a list')
            source = data.get('source')
            if isinstance(source, str):
                sources.setdefault(identity(source), []).append(path.name)
            issues.extend({'file': path.name, 'warning': error} for error in errors)
        except (ValueError, AttributeError, TypeError, yaml.YAMLError) as exc:
            issues.append({'file':path.name, 'warning':str(exc)})
    collisions = {u:p for u,p in sources.items() if len(p) > 1}
    return {'issues':issues, 'exact_source_collisions':collisions}


def with_fields(text, fields):
    """Return the note with top-level frontmatter keys set, every other byte unchanged.

    Edits lines instead of re-dumping YAML, so comments, order and quoting stay."""
    if not text.startswith('---\n') or '\n---' not in text[3:]:
        raise ValueError('note has no frontmatter')
    end = text.index('\n---', 3)
    lines, rest = text[4:end].split('\n'), text[end:]
    before = yaml.safe_load('\n'.join(lines))
    if not isinstance(before, dict):
        raise ValueError('frontmatter is not a mapping')
    for key, value in fields.items():
        new = f'{key}: {json.dumps(value, ensure_ascii=False) if key != "status" else value}'
        at = next((i for i, line in enumerate(lines) if (m := KEY.match(line)) and m[1] == key), None)
        if at is None:
            lines.append(new)
            continue
        stop = at + 1
        while stop < len(lines) and not KEY.match(lines[stop]) and not lines[stop].startswith('#'):
            stop += 1  # continuation lines of a folded or nested value
        lines[at:stop] = [new]
    block = '\n'.join(lines)
    if yaml.safe_load(block) != {**before, **fields}:
        raise ValueError('frontmatter edit would change other fields')
    return '---\n' + block + rest


def write_note(path, text):
    """Replace a note atomically, keeping its permissions."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as stream:
            stream.write(text)
        os.chmod(name, path.stat().st_mode & 0o777)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def read_note(path):
    with path.open(encoding='utf-8', newline='') as stream:
        return stream.read()


def as_date(value):
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def park_stale(vault, days=30, limit=10, today=None, owner=None, apply=False):
    """Park the oldest `idea` notes nobody has triaged for `days`. Dry run unless apply.

    Untouched means neither `date` nor `triaged_at` is recent. File times are not
    used, because lint and decay rewrite notes. Notes without a date are reported."""
    today = today or datetime.date.today()
    stale, undated = [], []
    for path in sorted((vault / 'Next-Adventures').glob('*.md')):
        if path.name == 'README.md':
            continue
        try:
            data = frontmatter(path)
        except (ValueError, yaml.YAMLError):
            undated.append(path.name)
            continue
        if not isinstance(data, dict) or data.get('status') != 'idea':
            continue
        seen = [d for d in (as_date(data.get('date')), as_date(data.get('triaged_at'))) if d]
        if not seen:
            undated.append(path.name)
        elif (today - max(seen)).days >= days:
            stale.append((max(seen), path.name))
    stale.sort()
    chosen = [name for _, name in stale[:max(0, limit)]]
    parked, skipped = chosen, []
    if apply and chosen:
        parked = []
        with locked(vault):
            lease = read_json(vault / '_meta/ideas-funnel-owner.json', {})
            if not owner or lease.get('owner') != owner:
                raise ValueError('wrong or missing run owner')
            for name in chosen:
                path = vault / 'Next-Adventures' / name
                try:
                    # Decide again under the lock: the user may have triaged it since the scan.
                    data, text = frontmatter(path), read_note(path)
                    seen = [d for d in (as_date(data.get('date')), as_date(data.get('triaged_at'))) if d]
                    if data.get('status') != 'idea' or not seen or (today - max(seen)).days < days:
                        skipped.append({'file': name, 'reason': 'changed since the scan'})
                        continue
                    fields = {'status': 'parked', 'parked_by': 'auto', 'triaged_at': today.isoformat()}
                    if not data.get('revisit_when'):
                        fields['revisit_when'] = f'A current project needs it; auto-parked after {days} days without a decision.'
                    write_note(path, with_fields(text, fields))
                    parked.append(name)
                except (ValueError, OSError, AttributeError, yaml.YAMLError) as exc:
                    skipped.append({'file': name, 'reason': str(exc)[:200]})
    return {'parked': parked, 'applied': apply, 'skipped': skipped, 'remaining': len(stale) - len(chosen),
            'unreadable_or_undated': undated}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vault', type=Path, required=True)
    parser.add_argument('--source', help='Find exact canonical URL or string-exact non-URL source matches')
    parser.add_argument('--park-stale', action='store_true', help='List stale ideas; park them with --apply --owner')
    parser.add_argument('--days', type=int, default=30)
    parser.add_argument('--limit', type=int, default=10)
    parser.add_argument('--owner')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if args.source is not None:
        print(json.dumps(matches(args.vault, args.source), indent=2))
        raise SystemExit(0)
    if args.park_stale:
        try:
            print(json.dumps(park_stale(args.vault, args.days, args.limit, owner=args.owner, apply=args.apply), indent=2))
        except (ValueError, OSError, RuntimeError, yaml.YAMLError) as exc:
            parser.exit(1, str(exc) + '\n')
        raise SystemExit(0)
    result = check(args.vault)
    print(json.dumps(result, indent=2))
    raise SystemExit(bool(result['issues'] or result['exact_source_collisions']))
