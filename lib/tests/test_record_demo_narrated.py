"""record-demo narrated mode: check_video.py gates and the compose.py template.

Builds synthetic media with ffmpeg: a stereo clip with a black first frame (must
fail), and a two-beat build folder (poster, slide, clip, mono voice) that
compose.py turns into a video that must pass every gate.

Needs ffmpeg and ffprobe. Skipped without them unless REQUIRE_MEDIA_TOOLS=1.
"""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / 'skills/record-demo'
TEMPLATES = SKILL / 'templates'
spec = importlib.util.spec_from_file_location('check_video', SKILL / 'scripts/check_video.py')
cv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cv)

TOOLS = all(shutil.which(t) for t in ('ffmpeg', 'ffprobe'))
REQUIRED = os.environ.get('REQUIRE_MEDIA_TOOLS') == '1'


def media(test):
    if REQUIRED or TOOLS:
        return test
    return unittest.skip('ffmpeg or ffprobe not installed')(test)


def ff(*args):
    subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', *args], check=True)


class Templates(unittest.TestCase):
    def test_no_project_specifics(self):
        # Project details belong in beats.json and actions.mjs, never in the shared scripts.
        for f in TEMPLATES.iterdir():
            if f.name in ('beats.json', 'actions.mjs', 'README.template.md'):
                continue
            text = f.read_text()
            for bad in ('/Users/', 'ddev.site', 'drupal', 'Drupal', '#edit-'):
                self.assertFalse(bad in text, f'{f.name} contains {bad!r}')

    def test_beats_json_is_complete(self):
        c = json.loads((TEMPLATES / 'beats.json').read_text())
        for key in ('site', 'viewport', 'brand', 'voice', 'output', 'hold_cap', 'pronounce', 'shots', 'poster', 'beats'):
            self.assertIn(key, c)
        self.assertEqual(c['beats'][0]['kind'], 'slide')
        self.assertTrue(all(b.get('say') for b in c['beats']))

    def test_spoken_applies_rules(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copy(TEMPLATES / 'speak.py', tmp)
        (tmp / 'beats.json').write_text(json.dumps({'pronounce': [['MidCamp', 'Mid Camp']], 'beats': []}))
        out = subprocess.run([sys.executable, '-c', 'import speak; print(speak.spoken("See MidCamp."))'],
                             cwd=tmp, capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.strip(), 'See Mid Camp.')


@media
class Gates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        # Black for 1 s, then 6 s of one still frame, then motion; stereo audio.
        cls.bad = cls.tmp / 'bad.mp4'
        ff('-f', 'lavfi', '-i', 'color=black:s=320x180:r=30:d=1',
           '-f', 'lavfi', '-i', 'color=gray:s=320x180:r=30:d=6',
           '-f', 'lavfi', '-i', 'testsrc=s=320x180:r=30:d=2',
           '-f', 'lavfi', '-i', 'sine=f=440:d=9', '-filter_complex',
           '[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[v];[3:a]pan=stereo|c0=c0|c1=c0[a]',
           '-map', '[v]', '-map', '[a]', '-c:v', 'libx264', '-c:a', 'aac', str(cls.bad))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_bad_video_fails_every_gate(self):
        r = cv.check(str(self.bad), cap=5)
        self.assertFalse(r['ok'])
        text = ' '.join(r['failures'])
        self.assertIn('frame 0 is black', text)
        self.assertIn('2 channels', text)
        self.assertEqual(len(r['long_freezes']), 1)
        self.assertAlmostEqual(r['long_freezes'][0][0], 1.0, delta=0.1)

    def test_bad_video_has_no_cover_art(self):
        self.assertIn('no cover art', ' '.join(cv.check(str(self.bad), cap=5)['failures']))

    def test_flat_navy_first_frame_fails(self):
        # The PNCB video opened on a solid navy frame (luma 26): bright enough to pass the black check.
        flat = self.tmp / 'flat.mp4'
        ff('-f', 'lavfi', '-i', 'color=0x111b33:s=320x180:r=30:d=1', '-f', 'lavfi', '-i', 'testsrc=s=320x180:r=30:d=2',
           '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p[v]', '-map', '[v]', '-c:v', 'libx264', str(flat))
        r = cv.check(str(flat), cap=5, silent=True)
        self.assertEqual(r['first_frame']['range'], 0)
        self.assertNotIn('frame 0 is black', ' '.join(r['failures']))
        self.assertIn('one flat colour', ' '.join(r['failures']))

    def test_allowed_span_excuses_a_freeze(self):
        r = cv.check(str(self.bad), cap=5, allow=[(1.0, 7.0)])
        self.assertEqual(r['long_freezes'], [])

    def test_cli_exit_code(self):
        res = subprocess.run([sys.executable, '-I', str(SKILL / 'scripts/check_video.py'), str(self.bad)],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 1)
        self.assertFalse(json.loads(res.stdout)['ok'])


@media
class Compose(unittest.TestCase):
    """compose.py on a synthetic two-beat build: slide + clip, then check_video.py."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        b = cls.build = cls.tmp / 'build'
        for d in ('slides', 'clips', 'audio'):
            (b / d).mkdir(parents=True)
        shutil.copy(TEMPLATES / 'compose.py', b)
        (b / 'beats.json').write_text(json.dumps({'output': '../out.mp4', 'max_speed': 1.5, 'beats': [
            {'id': 's0', 'kind': 'slide', 'say': 'x'}, {'id': 'c1', 'kind': 'clip', 'hold': False, 'say': 'y'}]}))
        ff('-f', 'lavfi', '-i', 'testsrc2=s=640x360', '-frames:v', '1', str(b / 'slides/poster.png'))
        ff('-f', 'lavfi', '-i', 'color=navy:s=640x360', '-frames:v', '1', str(b / 'slides/s0.png'))
        # 1 s of staging, then 4 s of motion: offsets.json trims the staging.
        ff('-f', 'lavfi', '-i', 'testsrc=s=640x360:r=30:d=5', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
           '-f', 'mp4', str(b / 'clips/c1.webm'))
        (b / 'clips/offsets.json').write_text(json.dumps({'c1': 1.0}))
        for i, secs in enumerate((2, 3)):
            ff('-f', 'lavfi', '-i', f'sine=f=300:d={secs}:sample_rate=24000', '-ac', '1', str(b / f'audio/{i:02d}.wav'))
        cls.result = subprocess.run([sys.executable, '-I', str(b / 'compose.py')], capture_output=True, text=True)
        cls.out = cls.tmp / 'out.mp4'

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def test_compose_runs(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)
        self.assertIn('check_video.py', self.result.stdout)

    def test_output_passes_gates(self):
        timeline = json.loads((self.build / 'tmp/timeline.json').read_text())
        r = cv.check(str(self.out), cap=5, allow=[tuple(x) for x in timeline['allow']])
        self.assertTrue(r['ok'], r['failures'])
        self.assertEqual([a['channels'] for a in r['audio']], [1])

    def test_timeline_and_length(self):
        # poster 1 + slide (0.35 + 2 + 0.8 + 0.4) + clip max(4 s of motion, 0.35 + 3 + 0.8)
        timeline = json.loads((self.build / 'tmp/timeline.json').read_text())
        self.assertAlmostEqual(timeline['duration'], 1 + 3.55 + 4.15, delta=0.1)
        self.assertEqual(timeline['allow'][0], [0, 1.0])
        self.assertAlmostEqual(timeline['allow'][1][1], 4.55, delta=0.05)
        self.assertAlmostEqual(float(cv.probe(str(self.out))['format']['duration']), timeline['duration'], delta=0.2)

    def test_poster_is_frame_zero_and_cover_art(self):
        info = cv.probe(str(self.out))
        self.assertTrue(any(s.get('disposition', {}).get('attached_pic') for s in info['streams']))
        frame0 = self.tmp / 'f0.png'
        ff('-i', str(self.out), '-map', '0:v:0', '-frames:v', '1', '-vf', 'scale=640:360', str(frame0))
        err = subprocess.run(['ffmpeg', '-hide_banner', '-i', str(frame0), '-i', str(self.build / 'slides/poster.png'),
                              '-lavfi', 'ssim', '-f', 'null', '-'], capture_output=True, text=True).stderr
        self.assertGreater(float(re.search(r'All:([\d.]+)', err).group(1)), 0.9)


    def test_cover_art_must_match_frame_zero(self):
        other = self.tmp / 'other.png'
        ff('-f', 'lavfi', '-i', 'color=red:s=640x360', '-frames:v', '1', str(other))
        swapped = self.tmp / 'swapped.mp4'
        ff('-i', str(self.out), '-i', str(other), '-map', '0:v:0', '-map', '0:a', '-map', '1', '-c', 'copy',
           '-c:v:1', 'png', '-disposition:v:1', 'attached_pic', str(swapped))
        r = cv.check(str(swapped), cap=5, allow=[(0, 100)])
        self.assertIn('does not match the cover art', ' '.join(r['failures']))
        self.assertGreater(cv.check(str(self.out), cap=5, allow=[(0, 100)])['cover_ssim'], 0.9)


@media
class ComposeReleaseList(unittest.TestCase):
    """compose.py with the release poster: the intro shows the list, each item opens on its list
    card and carries its badge, and the chapters follow the list."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        b = cls.build = cls.tmp / 'build'
        for d in ('slides', 'clips', 'audio'):
            (b / d).mkdir(parents=True)
        shutil.copy(TEMPLATES / 'compose.py', b)
        items = [{'text': 'First', 'sourceBeat': 'c1'}, {'text': 'Second', 'sourceBeat': 'c3', 'fromBeat': 'c2'}]
        (b / 'beats.json').write_text(json.dumps({'output': '../out.mp4', 'viewport': [640, 360],
            'poster': {'release': {'name': 'P', 'version': '1', 'items': items}}, 'beats': [
                {'id': 's0', 'kind': 'slide', 'show': 'list', 'say': 'x'}, {'id': 'c1', 'kind': 'clip', 'say': 'y'},
                {'id': 'c2', 'kind': 'clip', 'say': 'y'}, {'id': 'c3', 'kind': 'clip', 'say': 'y'},
                {'id': 's1', 'kind': 'slide', 'title': 'Long slide title', 'chapter': 'Wrap-up', 'say': 'x'}]}))
        (b / 'slides/poster.json').write_text(json.dumps({'template': 'release'}))
        ff('-f', 'lavfi', '-i', 'testsrc2=s=640x360', '-frames:v', '1', str(b / 'slides/poster.png'))
        for name, colour in (('s0', 'red'), ('s1', 'navy'), ('list-0', 'teal'), ('list-1', 'orange'), ('list-2', 'purple')):
            ff('-f', 'lavfi', '-i', f'color={colour}:s=640x360', '-frames:v', '1', str(b / f'slides/{name}.png'))
        for k in (1, 2):
            ff('-f', 'lavfi', '-i', 'color=white:s=120x40', '-frames:v', '1', str(b / f'slides/badge-{k}.png'))
        for c in ('c1', 'c2', 'c3'):
            ff('-f', 'lavfi', '-i', 'testsrc=s=640x360:r=30:d=4', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-f', 'mp4', str(b / f'clips/{c}.webm'))
        for i in range(5):
            ff('-f', 'lavfi', '-i', 'sine=f=300:d=3:sample_rate=24000', '-ac', '1', str(b / f'audio/{i:02d}.wav'))
        cls.result = subprocess.run([sys.executable, '-I', str(b / 'compose.py')], capture_output=True, text=True)
        cls.out = cls.tmp / 'out.mp4'
        cls.timeline = json.loads((b / 'tmp/timeline.json').read_text()) if cls.result.returncode == 0 else {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def colour_at(self, t):
        raw = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(t), '-i', str(self.out), '-map', '0:v:0', '-frames:v', '1',
                              '-vf', 'crop=8:8:300:300,scale=1:1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True).stdout
        return tuple(raw[:3])

    def test_runs_and_passes_gates(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)
        r = cv.check(str(self.out), cap=5, allow=[tuple(x) for x in self.timeline['allow']])
        self.assertTrue(r['ok'], r['failures'])

    def test_chapters_follow_the_list(self):
        names = [c[1] for c in self.timeline['chapters']]
        self.assertEqual(names, ['Introduction', '1. First', '2. Second', 'Wrap-up'])
        embedded = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-show_chapters', '-of', 'json', str(self.out)],
                                             capture_output=True, text=True).stdout)['chapters']
        self.assertEqual([c['tags']['title'] for c in embedded], names)
        youtube = (self.tmp / 'out.chapters.txt').read_text().splitlines()
        self.assertEqual(youtube[0], '0:00 Introduction')
        self.assertEqual(len(youtube), 4)
        self.assertIn('YouTube ignores every chapter', self.result.stdout)

    def test_intro_and_item_cards_show_the_list(self):
        starts = dict((n, s) for s, n in self.timeline['chapters'])
        self.assertGreater(self.colour_at(2.0)[1], 100)            # teal list-0, not the red s0 slide
        self.assertGreater(self.colour_at(starts['1. First'] + 0.5)[0], 200)   # orange list-1
        r, g, bl = self.colour_at(starts['2. Second'] + 0.5)      # purple list-2, at c2 (fromBeat)
        self.assertTrue(r > 100 and bl > 100 and g < 60, (r, g, bl))
        self.assertIn([round(starts['1. First'], 2), round(starts['1. First'] + 2.0, 2)], self.timeline['allow'])


if __name__ == '__main__':
    unittest.main()
