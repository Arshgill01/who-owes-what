"""Frames + marks (from record.py) -> one H.264 clip per scene, then the assembled silent cut.

    python3 encode.py <out_dir> takes/desk takes/wb takes/cards
"""
import json, subprocess, sys
from pathlib import Path

FPS = 30
OUT = Path(sys.argv[1]); (OUT / "scenes").mkdir(parents=True, exist_ok=True)
VF = f"fps={FPS},scale=2560:1440:flags=lanczos,format=yuv420p"
X264 = ["-c:v", "libx264", "-preset", "slow", "-crf", "14", "-profile:v", "high", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]


def clip(take: Path, name: str, a: float, b: float) -> Path:
    tl = json.loads((take / "timeline.json").read_text())
    frames = tl["frames"]
    seq = [(max(t, a), f) for t, f in frames if t < b]
    # the frame showing at `a` is the last one at or before it
    before = [x for x in seq if x[0] <= a]
    seq = ([before[-1]] if before else []) + [x for x in seq if x[0] > a]
    if not seq:
        raise SystemExit(f"no frames for {name}")
    lines = []
    for i, (t, f) in enumerate(seq):
        nxt = seq[i + 1][0] if i + 1 < len(seq) else b
        lines += [f"file '{(take / f).resolve()}'", f"duration {max(nxt - t, 0.001):.4f}"]
    lines.append(f"file '{(take / seq[-1][1]).resolve()}'")
    lst = OUT / f"{name}.txt"; lst.write_text("\n".join(lines) + "\n")
    dst = OUT / "scenes" / f"{name}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-vf", VF, *X264, "-t", f"{b - a:.3f}", str(dst)], check=True)
    lst.unlink()
    return dst


made = {}
for take in map(Path, sys.argv[2:]):
    marks = json.loads((take / "timeline.json").read_text())["marks"]
    for (name, a), (_, b) in zip(marks, marks[1:]):
        if name.startswith("__"):
            continue
        # card take: a scene ends where the recorder paused, i.e. at the next mark
        made[name] = clip(take, name, a, b)
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(made[name])], capture_output=True, text=True).stdout)
        print(f"{name:16s} {d:6.1f}s")

order = sorted(made)
lst = OUT / "all.txt"; lst.write_text("".join(f"file '{made[n].resolve()}'\n" for n in order))
final = OUT / "WhoOwesWhat_v3_silent.mp4"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(final)], check=True)
lst.unlink()
d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(final)], capture_output=True, text=True).stdout)
print(f"\nassembled: {final}  {d:.1f}s  ({final.stat().st_size / 1e6:.0f} MB)")
