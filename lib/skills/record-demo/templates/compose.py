# Builds the video from slides/, clips/ and audio/: a 1 s poster segment (frame 0 is the
# thumbnail), then one segment per beat with its own narration, re-encoded and joined.
# A clip shorter than its narration holds its last frame; a longer one plays faster, up to
# max_speed. Every segment is mono at 48 kHz, so the join never moves the voice to one ear.
# With the release poster (slides/poster.json says so), the video follows its list: a slide beat
# with "show": "list" shows the list, each item's first beat opens on the list with that item
# lit (CARD seconds, under the narration), and its clips carry the "k of n" badge. Chapters
# come from the same list: embedded in the video and written as YouTube timestamps beside it.
# Writes tmp/timeline.json (the still spans check_video.py should allow). Usage: python3 -I compose.py
import json, pathlib, subprocess

H = pathlib.Path(__file__).parent
C = json.loads((H / "beats.json").read_text())
off = json.loads((H / "clips/offsets.json").read_text()) if (H / "clips/offsets.json").exists() else {}
LEAD, TAIL, POSTER, FPS, CARD = 0.35, 0.8, 1.0, 30, 2.0
W, HT = C.get("viewport", [1600, 900])
MAX_SPEED = C.get("max_speed", 1.5)
V = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS), "-pix_fmt", "yuv420p"]
A = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "1"]


def ff(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def dur(p):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]))


def stamp(s):
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


# The release list, when the poster used it: which beat opens each item, and which beats it covers.
pj = H / "slides/poster.json"
ITEMS = C["poster"]["release"]["items"] if pj.exists() and json.loads(pj.read_text()).get("template") == "release" else []
ids = [b["id"] for b in C["beats"]]
opens, item_of = {}, {}
for k, it in enumerate(ITEMS, 1):
    a, z = ids.index(it.get("fromBeat", it["sourceBeat"])), ids.index(it["sourceBeat"])
    opens[ids[a]] = k
    for j in range(a, z + 1):
        item_of[ids[j]] = k

seg = H / "tmp" / "seg"
seg.mkdir(parents=True, exist_ok=True)
ff("-loop", "1", "-framerate", str(FPS), "-t", f"{POSTER}", "-i", str(H / "slides/poster.png"),
   "-f", "lavfi", "-t", f"{POSTER}", "-i", "anullsrc=r=48000:cl=mono", *V, *A, "-shortest", str(seg / "poster.mp4"))
parts, allow, t, start = [seg / "poster.mp4"], [[0, POSTER]], POSTER, {}
for i, b in enumerate(C["beats"]):
    wav, out = H / "audio" / f"{i:02d}.wav", seg / f"{i:02d}.mp4"
    a, start[b["id"]], extra = dur(wav), t, []
    if b["kind"] == "slide":
        d = LEAD + a + TAIL + 0.4
        still = H / "slides" / ("list-0.png" if b.get("show") == "list" and ITEMS else f"{b['id']}.png")
        inp = ["-loop", "1", "-framerate", str(FPS), "-t", f"{d:.3f}", "-i", str(still)]
        vf = ("" if i == 0 else "fade=t=in:st=0:d=0.4,") + f"fade=t=out:st={d - 0.4:.3f}:d=0.4,format=yuv420p"
        graph = f"[0:v]{vf}[v]"
    else:
        card = CARD if b["id"] in opens else 0
        src = H / "clips" / f"{b['id']}.webm"
        L = dur(src) - off.get(b["id"], 0)
        target = LEAD + a + TAIL - card
        f = min(MAX_SPEED, L / target) if L > target else 1.0
        L /= f
        d = card + max(target, L)
        inp = ["-ss", f"{off.get(b['id'], 0):.3f}", "-i", str(src)]
        vf = f"setpts=PTS/{f:.4f},tpad=stop_mode=clone:stop_duration={max(0, d - card - L) + 0.5:.3f},fps={FPS},scale={W}:{HT},setsar=1,format=yuv420p"
        graph, last = f"[0:v]{vf}[c]", "[c]"
        if b["id"] in item_of:
            extra += ["-i", str(H / "slides" / f"badge-{item_of[b['id']]}.png")]
            graph += f";{last}[2:v]overlay=main_w-overlay_w-28:22{last.replace(']', 'b]')}"
            last = last.replace("]", "b]")
        if card:
            extra += ["-loop", "1", "-framerate", str(FPS), "-t", f"{card}", "-i", str(H / "slides" / f"list-{opens[b['id']]}.png")]
            n = 2 + (b["id"] in item_of)
            graph += f";[{n}:v]fps={FPS},scale={W}:{HT},setsar=1,format=yuv420p,fade=t=out:st={card - 0.25}:d=0.25[k];[k]{last}concat=n=2:v=1:a=0[v]"
            allow.append([round(t, 2), round(t + card, 2)])
        else:
            graph += f";{last}null[v]"
    ff(*inp, "-i", str(wav), *extra, "-filter_complex", f"{graph};[1:a]adelay={int(LEAD * 1000)}:all=1,apad[a]",
       "-map", "[v]", "-map", "[a]", "-t", f"{d:.3f}", *V, *A, str(out))
    if b["kind"] == "slide" or b.get("hold"):
        allow.append([round(t, 2), round(t + d, 2)])
    parts.append(out)
    t += d
    print(b["id"], f"{d:.1f}s", end="  ", flush=True)

(seg / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
ff("-f", "concat", "-safe", "0", "-i", str(seg / "list.txt"), *V, *A, "-movflags", "+faststart", str(seg / "joined.mp4"))
final = (H / C.get("output", "../demo.mp4")).resolve()

# Chapters: what comes before the first item, one per item, then one per beat after the last item.
chapters = []
if ITEMS:
    first = ids.index(ITEMS[0].get("fromBeat", ITEMS[0]["sourceBeat"]))
    chapters.append((0, C["beats"][0].get("chapter", "Introduction")))
    for k, it in enumerate(ITEMS, 1):
        chapters.append((start[it.get("fromBeat", it["sourceBeat"])], f"{k}. {it['text']}"))
    for b in C["beats"][ids.index(ITEMS[-1]["sourceBeat"]) + 1:]:
        chapters.append((start[b["id"]], b.get("chapter") or b.get("title") or b["id"]))
meta = H / "tmp/chapters.ffmeta"
meta.write_text(";FFMETADATA1\n" + "".join(
    f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={int(s * 1000)}\nEND={int((chapters[k + 1][0] if k + 1 < len(chapters) else t) * 1000)}\ntitle={name}\n"
    for k, (s, name) in enumerate(chapters)))
# The poster also goes in as cover art, for players that show that instead of frame 0.
ff("-i", str(seg / "joined.mp4"), "-i", str(H / "slides/poster.png"), "-i", str(meta), "-map", "0", "-map", "1",
   "-map_chapters", "2" if chapters else "-1", "-c", "copy",
   "-c:v:1", "png", "-disposition:v:1", "attached_pic", "-movflags", "+faststart", str(final))
(H / "tmp/timeline.json").write_text(json.dumps({"duration": round(t, 2), "allow": allow,
                                                  "chapters": [[round(s, 2), n] for s, n in chapters]}, indent=1))
print(f"\n{final} {t:.1f}s")
if chapters:
    yt = final.with_suffix(".chapters.txt")
    yt.write_text("".join(f"{stamp(s)} {n}\n" for s, n in chapters))
    print(f"chapters: {yt}")
    ends = [c[0] for c in chapters[1:]] + [t]
    for (s, n), e in zip(chapters, ends):
        if e - s < 10:
            print(f"  WARNING chapter \"{n}\" is {e - s:.1f}s; YouTube ignores every chapter when one is under 10 s")
print(f"next: check_video.py {final} --cap {C.get('hold_cap', 5)} --timeline {H / 'tmp/timeline.json'} --sheet {H / 'tmp/sheet.png'}")
