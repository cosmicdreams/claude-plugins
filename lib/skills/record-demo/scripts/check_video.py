#!/usr/bin/env python3
"""Review gates for a finished demo video.

    check_video.py demo.mp4 [--cap 5] [--allow 0:11.3 --allow 138:151]
                   [--timeline tmp/timeline.json] [--silent] [--sheet sheet.png]

Checks that frame 0 is not black (mean luma) and not one flat colour (luma range
and edge density), that in a narrated video frame 0 matches the embedded cover art
(the poster, so players and Slack show the same thumbnail), that every audio stream is mono
(a stereo segment joined to mono narration plays in one ear), and that no
freeze runs longer than --cap seconds outside an allowed span (slides and
deliberate holds). --timeline reads the allowed spans compose.py writes.
--sheet writes a contact sheet, one frame every --every seconds.

Prints a JSON report. Exit 0 when every gate passes, 1 when one fails,
2 for bad input or a missing ffmpeg/ffprobe.
"""
import argparse
import json
import math
import re
import shutil
import subprocess
import sys

MIN_LUMA = 24       # limited-range black is 16
MIN_RANGE = 16      # YMAX - YMIN: a solid-colour frame has almost none
MIN_EDGES = 0.1     # mean edge-detect luma: a blank frame is 0, a white text slide about 0.4, a poster about 4.5
MIN_COVER_SSIM = 0.9


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def probe(path):
    out = run(['ffprobe', '-v', 'error', '-show_entries',
               'format=duration:stream=index,codec_type,channels,channel_layout:stream_disposition=attached_pic',
               '-of', 'json', path])
    if out.returncode:
        raise SystemExit(f'ffprobe failed on {path}: {out.stderr.strip()}')
    return json.loads(out.stdout)


def stats(path, vf):
    err = run(['ffmpeg', '-hide_banner', '-nostats', '-i', path, '-map', '0:v:0', '-frames:v', '1',
               '-vf', f'{vf}signalstats,metadata=print', '-f', 'null', '-']).stderr
    found = {}
    for k, v in re.findall(r'signalstats\.(\w+)=([\d.]+)', err):
        found.setdefault(k, float(v))  # the null muxer can print a second frame; keep frame 0
    return found


def first_frame(path):
    """Mean luma, luma range and edge density of frame 0."""
    s, e = stats(path, ''), stats(path, 'format=gray,edgedetect,')
    if 'YAVG' not in s:
        return None, None, None
    return s['YAVG'], s['YMAX'] - s['YMIN'], e.get('YAVG', 0.0)


def cover_ssim(path, cover_index):
    """SSIM between frame 0 and the attached cover picture, scaled to the same size."""
    err = run(['ffmpeg', '-hide_banner', '-nostats', '-i', path, '-filter_complex',
               f'[0:v:0]trim=end_frame=1,format=yuv420p[f];[0:{cover_index}]format=yuv420p[c];'
               '[c][f]scale2ref[c2][f2];[f2][c2]ssim', '-frames:v', '1', '-f', 'null', '-']).stderr
    m = re.search(r'All:([\d.]+)', err)
    return float(m.group(1)) if m else None


def freezes(path, cap, duration):
    err = run(['ffmpeg', '-hide_banner', '-nostats', '-i', path, '-map', '0:v:0',
               '-vf', f'freezedetect=n=0.001:d={cap},metadata=print', '-f', 'null', '-']).stderr
    starts = [float(x) for x in re.findall(r'freeze_start=([\d.]+)', err)]
    ends = [float(x) for x in re.findall(r'freeze_end=([\d.]+)', err)]
    ends += [duration] * (len(starts) - len(ends))  # a freeze that runs to the end has no end mark
    return [(round(s, 2), round(e, 2)) for s, e in zip(starts, ends)]


def contact_sheet(path, out, duration, every, cols=8):
    # select, not fps: the first tile must be frame 0, the thumbnail.
    rows = math.ceil(max(1, math.ceil(duration / every)) / cols)
    pick = f"select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,{every})',scale=320:-2"
    label = 'drawtext=text=%{pts\\:hms}:x=6:y=6:fontsize=18:fontcolor=white:box=1:boxcolor=black@0.6'
    for vf in (f'{pick},{label},tile={cols}x{rows}', f'{pick},tile={cols}x{rows}'):  # drawtext needs libfreetype
        res = run(['ffmpeg', '-loglevel', 'error', '-y', '-i', path, '-map', '0:v:0', '-vf', vf,
                   '-fps_mode', 'vfr', '-frames:v', '1', out])
        if res.returncode == 0:
            return True
    return False


def span(text):
    a, b = text.split(':')
    return float(a), float(b)


def check(path, cap=5.0, allow=(), silent=False, sheet=None, every=1.0, tolerance=0.25):
    info = probe(path)
    duration = float(info['format']['duration'])
    streams = [s for s in info['streams'] if not s.get('disposition', {}).get('attached_pic')]
    audio = [s for s in streams if s['codec_type'] == 'audio']
    report = {'file': path, 'duration_s': round(duration, 2), 'failures': []}

    luma, spread, edges = first_frame(path)
    report['first_frame'] = {'luma': luma, 'range': spread, 'edges': edges}
    if luma is None or luma < MIN_LUMA:
        report['failures'].append(f'frame 0 is black (luma {luma}); open on the poster')
    elif spread < MIN_RANGE or edges < MIN_EDGES:
        report['failures'].append(f'frame 0 is one flat colour (range {spread:.0f}, edges {edges:.2f}); open on the poster')

    covers = [s for s in info['streams'] if s.get('disposition', {}).get('attached_pic')]
    if not silent:
        if not covers:
            report['failures'].append('no cover art; compose.py embeds the poster as attached_pic')
        else:
            sim = cover_ssim(path, covers[0]['index'])
            report['cover_ssim'] = sim
            if sim is None or sim < MIN_COVER_SSIM:
                report['failures'].append(f'frame 0 does not match the cover art (SSIM {sim}); both must be the poster')

    report['audio'] = [{'index': s['index'], 'channels': s.get('channels'),
                        'layout': s.get('channel_layout')} for s in audio]
    if not audio and not silent:
        report['failures'].append('no audio stream; pass --silent for a silent clip')
    for s in audio:
        if s.get('channels') != 1:
            report['failures'].append(f"audio stream {s['index']} has {s.get('channels')} channels; every segment must be mono")

    found = freezes(path, cap, duration)
    allowed = [(a - tolerance, b + tolerance) for a, b in allow]
    long = [f for f in found if not any(a <= f[0] and f[1] <= b for a, b in allowed)]
    report['freezes'] = found
    report['long_freezes'] = long
    for s, e in long:
        report['failures'].append(f'still for {e - s:.1f}s at {s:.1f}s (cap {cap}s); cut it, or mark the beat "hold"')

    if sheet:
        report['sheet'] = sheet if contact_sheet(path, sheet, duration, every) else None
    report['ok'] = not report['failures']
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('video')
    p.add_argument('--cap', type=float, default=5.0, help='longest still stretch allowed outside --allow spans')
    p.add_argument('--allow', action='append', type=span, default=[], metavar='START:END')
    p.add_argument('--timeline', help='timeline.json from compose.py; its "allow" spans are added')
    p.add_argument('--silent', action='store_true', help='a silent proof clip: no audio is expected')
    p.add_argument('--sheet', help='write a contact sheet PNG here')
    p.add_argument('--every', type=float, default=1.0, help='seconds between contact-sheet frames')
    a = p.parse_args(argv)
    missing = [t for t in ('ffmpeg', 'ffprobe') if not shutil.which(t)]
    if missing:
        print(f"missing tools: {', '.join(missing)}", file=sys.stderr)
        return 2
    allow = list(a.allow)
    if a.timeline:
        allow += [tuple(x) for x in json.load(open(a.timeline)).get('allow', [])]
    report = check(a.video, a.cap, allow, a.silent, a.sheet, a.every)
    print(json.dumps(report, indent=1))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
