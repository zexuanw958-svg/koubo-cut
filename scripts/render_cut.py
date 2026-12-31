"""粗剪保留每条原片一次解码。音频和视频使用相同的帧边界。"""

import sys
from pathlib import Path

from common import load_json, new_workspace, run_ffmpeg, sources
from encoding import VIDEO, check, join
from timeline import frame_index

cuts, src, work, output = map(Path, sys.argv[1:5])
if output.suffix.lower() != ".mp4":
    raise SystemExit("请指定新的 MP4 输出文件。")
new_workspace(src, work, [output])
media = sources(src)
fps = float(media.rate)
parts = []
for i, clip in enumerate(load_json(cuts)):
    intervals = [(frame_index(s, fps), frame_index(e, fps)) for s, e in clip["keeps"]]
    n = sum(e - s for s, e in intervals)
    k = len(intervals)
    if n <= 0 or any(e <= s for s, e in intervals):
        raise SystemExit(f"{clip['name']} 存在空区间。")
    sel = "+".join(f"gte(n,{s})*lt(n,{e})" for s, e in intervals)
    fc = [f"[0:v:0]select='{sel}',setpts=N/FRAME_RATE/TB[v]"]
    fc.append(
        f"[0:a:0]asetpts=PTS-STARTPTS,apad=pad_dur=0.15,asplit={k}"
        + "".join(f"[s{j}]" for j in range(k))
    )
    for j, (s, e) in enumerate(intervals):
        fc.append(f"[s{j}]atrim=start={s / fps:.9f}:end={e / fps:.9f},asetpts=PTS-STARTPTS[t{j}]")
    fc.append("".join(f"[t{j}]" for j in range(k)) + f"concat=n={k}:v=0:a=1[a]")
    part = work / f"part_{i:05}.mov"
    run_ffmpeg(
        "-i",
        media.files[clip["name"]],
        "-filter_complex",
        ";".join(fc),
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-map_metadata",
        "-1",
        *VIDEO,
        "-c:a",
        "pcm_s16le",
        part.resolve(),
    )
    check(part, n, media.rate)
    parts.append((part, n))
join(work, parts, media.rate, output)
