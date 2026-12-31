"""精剪从原片重新取帧。音频提前解码，再按实际切点修剪。"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import load_json, new_workspace, run_ffmpeg, save_json, sources, validate_span
from encoding import VIDEO, check, join
from timeline import frame_index

ap = argparse.ArgumentParser(description=__doc__)
for key in ("segments", "src_dir", "work", "out"):
    ap.add_argument(key, type=Path)
ap.add_argument("--jobs", type=int, default=3)
a = ap.parse_args()
if a.jobs < 1:
    ap.error("--jobs 至少为 1。")
if a.out.suffix.lower() != ".mp4":
    raise SystemExit("请指定新的 MP4 输出文件。")
new_workspace(a.src_dir, a.work, [a.out])
media = sources(a.src_dir)
fps = float(media.rate)
parts: list[tuple[int, str, int, int]] = []
for segment in load_json(a.segments):
    for clip, start, end in segment["src"]:
        if clip not in media.files:
            raise SystemExit(f"找不到计划中的原片 {clip}。请核实原片目录。")
        validate_span(start, end, media.frames[clip] / fps)
        first, last = frame_index(start, fps), frame_index(end, fps)
        if last > first:
            parts.append((len(parts), clip, first, last - first))


def render(part):
    i, clip, start, n = part
    source = media.files[clip]
    dur = n / fps
    at = start / fps
    lead = min(at, 0.5)
    target = a.work / f"part_{i:05}.mov"
    # 从略早的时间解码，避免微秒舍入使第一帧恰好落在 seek 之前。
    run_ffmpeg(
        "-ss",
        f"{max(0, at - 0.0001):.9f}",
        "-i",
        source,
        "-ss",
        f"{at - lead:.9f}",
        "-i",
        source,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-map_metadata",
        "-1",
        *VIDEO,
        "-vf",
        f"trim=end_frame={n},setpts=PTS-STARTPTS",
        "-c:a",
        "pcm_s16le",
        "-af",
        f"apad=pad_dur=0.15,atrim=start={lead:.9f}:end={lead + dur:.9f},asetpts=PTS-STARTPTS",
        target.resolve(),
    )
    check(target, n, media.rate)
    return target, n


with ThreadPoolExecutor(max_workers=a.jobs) as pool:
    rendered = list(pool.map(render, parts))
join(a.work, rendered, media.rate, a.out)
save_json(
    a.work / "frames.json",
    [{"name": clip, "start": start, "count": n, "fps": fps} for _, clip, start, n in parts],
)
