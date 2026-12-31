import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

import yaml
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import triage
from adventures import check, frontmatter, park_stale, with_fields
from health import activity, feed_yield, pipeline_state
from pipeline import final_low_score, run
from prioritize import select
from pull import collect
from runtime import atomic_json, locked

NOW = dt.datetime(2026, 12, 26, 12, tzinfo=dt.timezone.utc)
NOTE = ('---\ntype: adventure\ntitle: "Try: it"  # keep me\nsummary: >\n  folded\n  text\ndate: 2026-11-01\nstatus: idea\n'
        'source: https://example.com/a\ntags: [x]\n---\n\n# Body\n\nstatus: idea\n---\nend\n')


class Vault(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = Path(self.tmp.name).resolve()
        for folder in ('Next-Adventures', '_meta', 'Raw/Inbox/test', 'config'):
            (self.vault / folder).mkdir(parents=True)
        (self.vault / 'config/test.yaml').write_text(
            'slug: test\nfeeds:\n  rss: [https://example.com/feed]\n  keywords: [agent, drupal]\n')

    def note(self, name='a.md', text=NOTE):
        path = self.vault / 'Next-Adventures' / name
        path.write_text(text)
        return path

    def raw(self, name, title, age, state='collected', **extra):
        relative = f'Raw/Inbox/test/{name}.md'
        (self.vault / relative).write_text(f'---\nurl: "https://example.com/{name}"\n---\n\n"{title}"\n')
        return relative, {'urls': [f'https://example.com/{name}'], 'state': state,
                          'collected_at': (NOW - dt.timedelta(days=age)).isoformat(), **extra}

    def save(self, items, conflicts=()):
        atomic_json(self.vault / 'Raw/.url-index.json', {'version': 1, 'items': dict(items), 'conflicts': list(conflicts),
            'urls': {u: {'state': r['state'], 'paths': [p]} for p, r in items for u in r['urls']}})

    def load(self):
        return json.loads((self.vault / 'Raw/.url-index.json').read_text())


class QueueTests(Vault):
    def names(self, **kwargs):
        result = select(self.vault, self.vault / 'config', now=NOW, **kwargs)
        return [Path(e['item']).stem for e in result['selected'].get('test', [])]

    def test_relevance_then_age_not_filename(self):
        self.save([self.raw('0', 'cooking', 0), self.raw('f', 'Drupal agents', 0), self.raw('e', 'cooking', 28)])
        self.assertEqual(self.names(), ['e', 'f', '0'])
        self.assertEqual(self.names(limit=1), ['e'])

    def test_only_collected_unconflicted_items_and_mtime_fallback(self):
        old = self.raw('old', 'cooking', 0)
        del old[1]['collected_at']
        os.utime(self.vault / old[0], ((NOW - dt.timedelta(days=70)).timestamp(),) * 2)
        self.save([old, self.raw('new', 'agent', 0), self.raw('bad', 'agent', 9, state='failed'),
                   self.raw('dup', 'agent', 9)], [{'url': 'https://example.com/dup', 'sources': []}])
        self.assertEqual(self.names(), ['old', 'new'])

    def test_missing_raw_file_is_reported_not_selected(self):
        gone = self.raw('gone', 'agent', 0)
        (self.vault / gone[0]).unlink()
        self.save([gone])
        result = select(self.vault, self.vault / 'config', now=NOW)
        self.assertEqual((result['selected'], result['missing_files']), ({}, [gone[0]]))

    def test_pull_records_feed_and_time_without_new_identities(self):
        self.save([])
        feed = b'<rss><channel><item><title>agent</title><link>https://example.com/x</link></item></channel></rss>'
        collect(self.vault, self.vault / 'config', getter=lambda url: feed)
        (path, record), = self.load()['items'].items()
        self.assertEqual((record['feed'], record['urls']), ('https://example.com/feed', ['https://example.com/x']))
        self.assertEqual(frontmatter(self.vault / path)['collected_at'], record['collected_at'])
        self.assertEqual(self.names(), [Path(path).stem])

    def test_low_scores_are_final(self):
        low = self.raw('low', 'x', 1, 'failed', error='skip score 2: opinion')
        net = self.raw('net', 'x', 1, 'failed', error='timed out')
        self.save([low, net, self.raw('c', 'x', 1)])
        owner = run(self.vault, 'acquire')['owner']
        self.assertEqual(run(self.vault, 'sweep-low-score', owner, dry_run=True)['swept'], 1)
        self.assertEqual(self.load()['items'][low[0]]['state'], 'failed')
        self.assertEqual(run(self.vault, 'sweep-low-score', owner)['items'], [low[0]])
        items = self.load()['items']
        self.assertEqual((items[low[0]]['state'], items[net[0]]['state']), ('rejected', 'failed'))
        self.assertEqual(self.load()['urls']['https://example.com/low']['state'], 'rejected')
        run(self.vault, 'claim', owner, 'Raw/Inbox/test/c.md')
        with self.assertRaisesRegex(ValueError, 'use reject'):
            run(self.vault, 'fail', owner, 'Raw/Inbox/test/c.md', error='Skip score 1: junk')
        run(self.vault, 'fail', owner, 'Raw/Inbox/test/c.md', error='skip score 3: headline only; site fetch failed')

    def test_unread_pages_keep_their_retry(self):
        # Reasons recorded in the live index.
        for reason in ('skip score 4: headline only; site fetch failed.', 'skip score 2: Headline-only video; fetch was throttled.',
                       'skip score 3: alpha-era opinion; linked digest timed out', 'skip score 3: linked research file returned 404',
                       'skip score 1: Headline-only post; no substantive body was available.', 'skip score 8: body blocked by client challenge',
                       'skip score 3: digest inaccessible; review content unavailable', 'fetch failed', None):
            self.assertFalse(final_low_score(reason), reason)
        for reason in ('skip score 1: interface dragging is off topic.', 'skip score 1: maintainer preview build with no substantive release notes',
                       'skip score 3: T3 Code is only an example in a general interface discussion'):
            self.assertTrue(final_low_score(reason), reason)

    def test_inactive_domain_is_not_selected(self):
        self.save([self.raw('a', 'agent', 1)])
        (self.vault / 'config/test.yaml').write_text('slug: test\nactive: false\n')
        self.assertEqual(select(self.vault, self.vault / 'config', now=NOW)['selected'], {})

    def test_health_separates_failed_and_uses_collection_time(self):
        self.save([self.raw('w', 'x', 9), self.raw('n', 'x', 1), self.raw('f', 'x', 9, 'failed')])
        self.assertEqual(pipeline_state(self.vault, NOW)['domains']['test'],
                         {'waiting': 2, 'failed': 1, 'stale_over_7_days': 1, 'unindexed': []})

    def test_late_runs_and_feed_yield(self):
        ago = lambda h: (NOW - dt.timedelta(hours=h)).isoformat()
        fresh = activity({'a': {'started_at': ago(3)}, 'b': {'started_at': ago(27)}}, ago(5), NOW)
        self.assertEqual((fresh['late'], fresh['ingest_days_last_7']), ([], 2))
        self.assertEqual(activity({'a': {'started_at': ago(31)}}, ago(27), NOW)['late'], ['pull', 'ingest'])
        self.assertEqual(activity({'a': {'started_at': ago(1), 'state': 'collected'}}, ago(1), NOW)['late'], ['ingest'])
        self.assertEqual(activity({}, None, NOW)['late'], ['pull', 'ingest'])
        self.assertEqual(feed_yield({'a': {'feed': 'f', 'state': 'ingested'}, 'b': {'state': 'failed'}}), {'f': {'ingested': 1}})

    def test_adventure_cap(self):
        for i in range(5):
            self.note(f'{i}.md', NOTE.replace('status: idea\nsource', 'status: ready\nsource'))
        self.assertTrue(pipeline_state(self.vault)['adventures_triage']['new_adventures_allowed'])
        self.note('6.md', NOTE.replace('status: idea\nsource', 'status: ready\nsource'))
        self.assertFalse(pipeline_state(self.vault)['adventures_triage']['new_adventures_allowed'])


class EditTests(Vault):
    def test_edit_changes_only_named_fields(self):
        new = with_fields(NOTE, {'status': 'parked', 'revisit_when': 'later: "soon" # now'})
        self.assertEqual(new, NOTE.replace('status: idea\nsource', 'status: parked\nsource')
                         .replace('tags: [x]\n', 'tags: [x]\nrevisit_when: "later: \\"soon\\" # now"\n'))
        data = yaml.safe_load(with_fields(NOTE, {'summary': 'flat'}).split('---')[1])
        self.assertEqual((data['summary'], data['status']), ('flat', 'idea'))
        for bad in ('no frontmatter', '---\nstatus: idea\n', '---\n- list\n---\n'):
            with self.assertRaises(ValueError):
                with_fields(bad, {'status': 'idea'})

    def test_park_stale_is_bounded_and_owner_gated(self):
        self.note('old.md'); self.note('older.md', NOTE.replace('2026-11-01', '2026-10-01'))
        self.note('kept.md', NOTE.replace('tags:', 'triaged_at: "2026-12-20"\ntags:'))
        self.note('ready.md', NOTE.replace('status: idea\nsource', 'status: ready\nsource'))
        self.note('undated.md', NOTE.replace('date: 2026-11-01\n', ''))
        today = NOW.date()
        plan = park_stale(self.vault, limit=1, today=today)
        self.assertEqual((plan['parked'], plan['remaining'], plan['unreadable_or_undated']), (['older.md'], 1, ['undated.md']))
        self.assertEqual(frontmatter(self.vault / 'Next-Adventures/older.md')['status'], 'idea')
        with self.assertRaises(ValueError):
            park_stale(self.vault, today=today, apply=True, owner='wrong')
        atomic_json(self.vault / '_meta/ideas-funnel-owner.json', {'owner': 'me'})
        self.assertEqual(park_stale(self.vault, today=today, apply=True, owner='me')['parked'], ['older.md', 'old.md'])
        data = frontmatter(self.vault / 'Next-Adventures/old.md')
        self.assertEqual((data['status'], data['parked_by']), ('parked', 'auto'))
        self.assertFalse([i for i in check(self.vault)['issues'] if i['file'] == 'old.md'])


    def test_park_stale_skips_bad_notes_and_new_decisions(self):
        self.note('a.md', NOTE.replace('status: idea\nsource', 'status: idea\nstatus: idea\nsource'))
        started = self.note('b.md'); self.note('c.md', NOTE.replace('tags:', 'revisit_when: "in March"\ntags:'))
        atomic_json(self.vault / '_meta/ideas-funnel-owner.json', {'owner': 'me'})
        real = locked

        def decided_first(vault):
            started.write_text(NOTE.replace('status: idea\nsource', 'status: running\nsource'))
            return real(vault)
        with patch('adventures.locked', decided_first):
            result = park_stale(self.vault, today=NOW.date(), apply=True, owner='me')
        self.assertEqual((result['parked'], [s['file'] for s in result['skipped']]), (['c.md'], ['a.md', 'b.md']))
        self.assertEqual(frontmatter(started)['status'], 'running')
        self.assertEqual(frontmatter(self.vault / 'Next-Adventures/c.md')['revisit_when'], 'in March')


class TriageTests(Vault):
    def setUp(self):
        super().setUp()
        self.started = []
        self.triage = triage.Triage(self.vault, starter=lambda v, n, d: self.started.append(n) or 'thread-1')

    def item(self, name='a.md'):
        return next(i for i in self.triage.items()[0] if i['file'] == name)

    def decisions(self):
        return [json.loads(l) for l in (self.vault / triage.LOG).read_text().splitlines()]

    def test_each_decision(self):
        expected = {'start': 'running', 'keep': 'idea', 'park': 'parked', 'kill': 'killed'}
        for decision, status in expected.items():
            path = self.note()
            self.triage.decide('a.md', self.item()['hash'], decision, 'because')
            self.assertEqual(frontmatter(path)['status'], status)
        self.assertEqual(self.started, ['a.md'])
        self.assertEqual([d['decision'] for d in self.decisions()], list(expected))
        self.assertEqual(self.decisions()[0]['thread'], 'thread-1')

    def test_undo_restores_exact_bytes_and_never_overwrites_later_edits(self):
        path = self.note()
        self.triage.decide('a.md', self.item()['hash'], 'kill')
        self.triage.undo()
        self.assertEqual(path.read_text(), NOTE)
        self.triage.decide('a.md', self.item()['hash'], 'park')
        path.write_text(path.read_text() + 'edited')
        with self.assertRaises(triage.Refused):
            self.triage.undo()
        self.assertTrue(path.read_text().endswith('edited'))

    def test_refusals_leave_note_alone(self):
        path = self.note()
        seen = self.item()['hash']
        for args in (('a.md', 'stale', 'kill'), ('a.md', seen, 'explode'), ('../a.md', seen, 'kill'), ('README.md', seen, 'kill')):
            with self.assertRaises(triage.Refused):
                self.triage.decide(*args)
        def broken(*_):
            raise triage.Refused('T3 is down')
        self.triage.starter = broken
        with self.assertRaises(triage.Refused):
            self.triage.decide('a.md', seen, 'start')
        self.assertEqual(path.read_text(), NOTE)
        self.assertFalse((self.vault / triage.LOG).exists())

    def test_started_thread_is_never_lost(self):
        path = self.note()

        def edits_note(vault, name, data):
            path.write_text(NOTE + '## Outcome\n')
            return 't9'
        self.triage.starter = edits_note
        self.assertIsNone(self.triage.decide('a.md', self.item()['hash'], 'start')['warning'])
        self.assertEqual(frontmatter(path)['status'], 'running')
        self.assertTrue(path.read_text().endswith('## Outcome\n'))
        path.write_text(NOTE)
        self.triage.starter = lambda *_: path.write_text('broken') and 't10'
        self.assertIn('t10', self.triage.decide('a.md', self.item()['hash'], 'start')['warning'])
        self.assertEqual([d['thread'] for d in self.decisions()], ['t9', 't10'])

    def test_busy_vault_starts_no_thread_and_log_failure_keeps_undo(self):
        path = self.note()
        with locked(self.vault), patch.object(triage.time, 'sleep'):
            for decision in ('start', 'kill'):
                with self.assertRaisesRegex(triage.Refused, 'busy'):
                    self.triage.decide('a.md', self.item()['hash'], decision)
        self.assertEqual((self.started, path.read_text()), ([], NOTE))
        (self.vault / triage.LOG).mkdir()
        self.assertIn('not added', self.triage.decide('a.md', self.item()['hash'], 'kill')['warning'])
        self.triage.undo()
        self.assertEqual(path.read_text(), NOTE)

    def test_order_and_suggestions(self):
        self.note('idea.md'); self.note('kept.md', NOTE.replace('status: idea\nsource', f'status: ready\ntriaged_at: {dt.date.today()}\nsource'))
        self.note('ready.md', NOTE.replace('status: idea\nsource', 'status: ready\nsource')); self.note('broken.md', '---\na: [\n---\n'); self.note('unclosed.md', '---\nstatus: idea\n')
        atomic_json(self.vault / triage.SUGGESTIONS, {'idea.md': {'decision': 'kill', 'reason': 'r'}, 'ready.md': {'decision': 'nope'}})
        items, unreadable = self.triage.items()
        self.assertEqual([i['file'] for i in items], ['ready.md', 'idea.md', 'kept.md'])
        self.assertEqual([i['suggestion'] for i in items], [None, {'decision': 'kill', 'reason': 'r'}, None])
        self.assertEqual(unreadable, ['broken.md', 'unclosed.md'])

    def test_thread_command_passes_note_text_as_data(self):
        class Done:
            returncode, stdout, stderr = 0, '{"threadId": "t1"}', ''
        with patch.object(triage.subprocess, 'run', return_value=Done()) as call:
            self.assertEqual(triage.start_thread(self.vault, 'a.md', {'title': '$(rm) --x'}), 't1')
        command = call.call_args[0][0]
        self.assertIn('Adventure: $(rm) --x', command)
        self.assertNotIn('shell', call.call_args[1])
        Done.returncode = 1
        with patch.object(triage.subprocess, 'run', return_value=Done()), self.assertRaises(triage.Refused):
            triage.start_thread(self.vault, 'a.md', {})

    def test_http_requires_local_host_and_token(self):
        self.note()
        server = triage.serve(self.triage)
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_address[1]}'

        def call(path, body=None, **headers):
            request = urllib.request.Request(base + path, data=body and json.dumps(body).encode(), headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=5) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as exc:
                with exc:
                    return exc.code, exc.read().decode()
        status, page = call('/')
        token = page.split("token = '")[1].split("'")[0]
        self.assertEqual(status, 200)
        self.assertEqual(call('/', Host='evil.example')[0], 403)
        self.assertEqual(call('/api/state')[0], 404)
        body = {'file': 'a.md', 'hash': self.item()['hash'], 'decision': 'kill'}
        self.assertEqual(call('/api/decide', body)[0], 403)
        auth = {'X-Triage-Token': token}
        self.assertEqual(len(json.loads(call('/api/state', **auth)[1])['items']), 1)
        self.assertEqual(call('/api/decide', body, **auth)[0], 200)
        self.assertEqual(call('/api/decide', body, **auth)[0], 409)


if __name__ == '__main__':
    unittest.main()
