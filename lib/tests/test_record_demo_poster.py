"""record-demo poster templates: which template poster.mjs picks, and the rules that refuse one.

Runs choosePoster() under Node against a temporary build folder with recorded shot metadata
(boxes and visible text, as shots.mjs writes them). No browser is needed. Skipped without
Node unless REQUIRE_MEDIA_TOOLS=1.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

TEMPLATES = Path(__file__).resolve().parents[1] / 'skills/record-demo/templates'
NODE = shutil.which('node')
REQUIRED = os.environ.get('REQUIRE_MEDIA_TOOLS') == '1'

# One page's worth of recorded metadata: a score tile, a chart heading and rows, a question,
# its structured-data line, a feature card and a navigation rail (CSS pixels, 1600 x 900).
SHOT = {
    'scale': 2,
    'boxes': {'tile': [240, 120, 300, 120], 'q': [240, 400, 900, 30], 'jq': [260, 600, 500, 26],
              'card': [240, 700, 560, 150], 'wide': [60, 300, 1300, 500], 'rail': [1536, 0, 64, 900]},
    'texts': [
        {'t': '75.4', 'b': [260, 130, 90, 50]}, {'t': 'was 0', 'b': [260, 200, 60, 20]},
        {'t': 'The busiest pages now score 62 to 96', 'b': [240, 280, 600, 30]},
        {'t': '96', 'b': [1300, 330, 30, 20]}, {'t': '62', 'b': [1300, 360, 30, 20]},
        {'t': 'Q: Is a degree required?', 'b': [240, 404, 300, 22]},
        {'t': '"name": "Is a degree required?",', 'b': [262, 602, 420, 22]},
        {'t': 'Spring Conference 2027', 'b': [260, 720, 300, 24]},
    ],
}


def base():
    return {
        'viewport': [1600, 900], 'brand': {},
        'shots': [{'name': 'page', 'path': '/'}],
        'poster': {
            'kicker': 'K', 'title': 'T', 'runtime': '2:00',
            'chips': ['One'], 'cards': [{'shot': 'page'}],
        },
        'beats': [{'id': 's0', 'kind': 'slide', 'say': 'x'}] + [{'id': f'c{i}', 'kind': 'clip', 'say': 'x'} for i in range(1, 5)],
    }


NUMBER = {'before': '0', 'value': '75.4', 'label': 'Readiness', 'sourceBeat': 'c2',
          'card': {'shot': 'page', 'crop': [200, 260, 1200, 140]}, 'caption': 'The busiest pages now score 62 to 96'}
RELEASE = {'name': 'Example', 'version': '1.0.0', 'items': [{'text': 'A', 'sourceBeat': 'c1'}, {'text': 'B', 'sourceBeat': 'c3'}]}
COMPARE = {'left': {'label': 'On the page', 'shot': 'page', 'item': 'q', 'sourceBeat': 'c1'},
           'right': {'label': 'In its data', 'shot': 'page', 'item': 'jq', 'sourceBeat': 'c1'}}
ZOOM = {'shot': 'page', 'element': 'card', 'avoid': ['rail'], 'context': [0, 0, 1500, 900], 'sourceBeat': 'c3'}


@unittest.skipUnless(NODE or REQUIRED, 'node not installed')
class ChoosePoster(unittest.TestCase):
    def choose(self, **poster):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        for f in ('demo.mjs', 'poster.mjs'):
            shutil.copy(TEMPLATES / f, tmp)
        (tmp / 'shots').mkdir()
        (tmp / 'shots/page.png').write_bytes(b'')
        (tmp / 'shots/page.json').write_text(json.dumps(SHOT))
        c = base()
        c['poster'].update(poster)
        c['poster'] = {k: v for k, v in c['poster'].items() if v is not None}
        (tmp / 'beats.json').write_text(json.dumps(c))
        r = subprocess.run(['node', '--input-type=module', '-e',
                            "import { choosePoster } from './poster.mjs';"
                            "try { const p = choosePoster((await import('./demo.mjs')).config);"
                            " console.log(JSON.stringify({ order: p.order, warnings: p.warnings })); }"
                            " catch (e) { console.log(JSON.stringify({ error: e.message })); }"],
                           cwd=tmp, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def warned(self, result, text):
        self.assertTrue(any(text in w for w in result['warnings']), result['warnings'])

    def test_defaults_to_cards(self):
        self.assertEqual(self.choose()['order'], ['cards'])

    def test_single_eligible_template_is_inferred(self):
        self.assertEqual(self.choose(number=NUMBER)['order'], ['number', 'cards'])

    def test_several_eligible_fall_back_to_cards_and_say_so(self):
        r = self.choose(number=NUMBER, release=RELEASE)
        self.assertEqual(r['order'], ['cards'])
        self.warned(r, 'several templates fit (release, number)')

    def test_explicit_template_wins(self):
        self.assertEqual(self.choose(number=NUMBER, release=RELEASE, template='release')['order'], ['release', 'cards'])

    def test_number_card_must_not_repeat_the_headline(self):
        r = self.choose(number={**NUMBER, 'card': {'shot': 'page', 'crop': [200, 100, 600, 150]}, 'caption': 'was 0'})
        self.assertEqual(r['order'], ['cards'])
        self.warned(r, 'shows the headline value "75.4" again')

    def test_number_caption_must_be_visible(self):
        r = self.choose(number={**NUMBER, 'card': {'shot': 'page', 'crop': [200, 320, 1200, 30]}})
        self.warned(r, 'caption number "62" is not visible')

    def test_number_value_must_be_on_screen(self):
        self.warned(self.choose(number={**NUMBER, 'value': '80.1'}), '"80.1" does not appear')

    def test_release_needs_two_items_in_video_order(self):
        self.warned(self.choose(release={**RELEASE, 'items': RELEASE['items'][:1]}), 'at least 2 items')
        r = self.choose(release={**RELEASE, 'items': list(reversed(RELEASE['items']))})
        self.warned(r, "follow the video's order")

    def test_release_from_beat_must_not_follow_its_source(self):
        items = [{'text': 'A', 'sourceBeat': 'c1', 'fromBeat': 'c2'}, {'text': 'B', 'sourceBeat': 'c3'}]
        self.warned(self.choose(release={**RELEASE, 'items': items}), 'no later than its sourceBeat')
        items = [{'text': 'A', 'sourceBeat': 'c1'}, {'text': 'B', 'sourceBeat': 'c3', 'fromBeat': 'c2'}]
        self.assertEqual(self.choose(release={**RELEASE, 'items': items})['order'][0], 'release')

    def test_release_beat_must_exist(self):
        self.warned(self.choose(release={**RELEASE, 'items': [{'text': 'A', 'sourceBeat': 'c9'}, RELEASE['items'][1]]}), 'not a clip beat')

    def test_compare_before_after_needs_states(self):
        bad = {**COMPARE, 'left': {**COMPARE['left'], 'label': 'Before'}}
        self.warned(self.choose(compare=bad), 'Before/After labels need mode "states"')
        self.assertEqual(self.choose(compare=COMPARE)['order'], ['compare', 'cards'])

    def test_zoom_refuses_a_weak_enlargement(self):
        self.warned(self.choose(zoom={**ZOOM, 'element': 'wide'}), 'it needs 1.5x')
        self.assertEqual(self.choose(zoom=ZOOM)['order'], ['zoom', 'cards'])

    def test_zoom_must_not_cover_navigation(self):
        self.warned(self.choose(zoom={**ZOOM, 'context': None}), 'would cover "rail"')

    def test_cards_limits(self):
        self.assertIn('error', self.choose(cards=[]))
        self.assertIn('error', self.choose(chips=['a', 'b', 'c', 'd']))

    def test_broken_cards_still_render_a_valid_template(self):
        self.assertEqual(self.choose(cards=[], number=NUMBER)['order'], ['number'])


if __name__ == '__main__':
    unittest.main()
