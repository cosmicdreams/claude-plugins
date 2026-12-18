# Builds the video from slides/, clips/ and audio/: a 1 s poster segment (frame 0 is the
# thumbnail), then one segment per beat with its own narration, re-encoded and joined.
# A clip shorter than its narration holds its last frame; a longer one plays faster, up to
# max_speed. Every segment is mono at 48 kHz, so the join never moves the voice to one ear.
# Writes tmp/timeline.json (the still spans check_video.py should allow). Usage: python3 -I compose.py
import json, pathlib, subprocess

H = pathlib.Path(__file__).parent
C = json.loads((H / "beats.json").read_text())
off = json.loads((H / "clips/offsets.json").read_text()) if (H / "clips/offsets.json").exists() else {}
LEAD, TAIL, POSTER, FPS = 0.35, 0.8, 1.0, 30
MAX_SPEED = C.get("max_speed", 1.5)
V = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS), "-pix_fmt", "yuv420p"]
A = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "1"]


def ff(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


def dur(p):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]))


seg = H / "tmp" / "seg"
seg.mkdir(parents=True, exist_ok=True)
ff("-loop", "1", "-framerate", str(FPS), "-t", f"{POSTER}", "-i", str(H / "slides/poster.png"),
   "-f", "lavfi", "-t", f"{POSTER}", "-i", "anullsrc=r=48000:cl=mono", *V, *A, "-shortest", str(seg / "poster.mp4"))
parts, allow, t = [seg / "poster.mp4"], [[0, POSTER]], POSTER
for i, b in enumerate(C["beats"]):
    wav, out = H / "audio" / f"{i:02d}.wav", seg / f"{i:02d}.mp4"
    a = dur(wav)
    if b["kind"] == "slide":
        d = LEAD + a + TAIL + 0.4
        inp = ["-loop", "1", "-framerate", str(FPS), "-t", f"{d:.3f}", "-i", str(H / "slides" / f"{b['id']}.png")]
        vf = ("" if i == 0 else "fade=t=in:st=0:d=0.4,") + f"fade=t=out:st={d - 0.4:.3f}:d=0.4,format=yuv420p"
    else:
        src = H / "clips" / f"{b['id']}.webm"
        L = dur(src) - off.get(b["id"], 0)
        target = LEAD + a + TAIL
        f = min(MAX_SPEED, L / target) if L > target else 1.0
        L /= f
        d = max(target, L)
        inp = ["-ss", f"{off.get(b['id'], 0):.3f}", "-i", str(src)]
        vf = f"setpts=PTS/{f:.4f},tpad=stop_mode=clone:stop_duration={max(0, d - L) + 0.5:.3f},fps={FPS},format=yuv420p"
    ff(*inp, "-i", str(wav), "-filter_complex", f"[0:v]{vf}[v];[1:a]adelay={int(LEAD * 1000)}:all=1,apad[a]",
       "-map", "[v]", "-map", "[a]", "-t", f"{d:.3f}", *V, *A, str(out))
    if b["kind"] == "slide" or b.get("hold"):
        allow.append([round(t, 2), round(t + d, 2)])
    parts.append(out)
    t += d
    print(b["id"], f"{d:.1f}s", end="  ", flush=True)

(seg / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
ff("-f", "concat", "-safe", "0", "-i", str(seg / "list.txt"), *V, *A, "-movflags", "+faststart", str(seg / "joined.mp4"))
# The poster also goes in as cover art, for players that show that instead of frame 0.
final = (H / C.get("output", "../demo.mp4")).resolve()
ff("-i", str(seg / "joined.mp4"), "-i", str(H / "slides/poster.png"), "-map", "0", "-map", "1", "-c", "copy",
   "-c:v:1", "png", "-disposition:v:1", "attached_pic", "-movflags", "+faststart", str(final))
(H / "tmp/timeline.json").write_text(json.dumps({"duration": round(t, 2), "allow": allow}, indent=1))
print(f"\n{final} {t:.1f}s\nnext: check_video.py {final} --cap {C.get('hold_cap', 5)} --timeline {H / 'tmp/timeline.json'} --sheet {H / 'tmp/sheet.png'}")
