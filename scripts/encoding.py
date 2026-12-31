"""帧对齐与拼接，视频在每道工序中只编码一次。"""

from fractions import Fraction
from pathlib import Path

from common import VIDEO_ENCODER, VIDEO_TAG, WINDOWS, probe, run_ffmpeg

# Windows 使用不依赖显卡驱动的 H.264。每个并行任务限制编码线程，避免 4K 片段耗尽内存。
VIDEO = ["-c:v", VIDEO_ENCODER]
if WINDOWS:
    VIDEO += ["-preset", "fast", "-crf", "18", "-threads:v", "4"]
else:
    VIDEO += ["-prio_speed", "1", "-b:v", "40M", "-profile:v", "main"]
VIDEO += [
    "-pix_fmt",
    "yuv420p",
    "-tag:v",
    VIDEO_TAG,
    "-color_primaries",
    "bt709",
    "-color_trc",
    "bt709",
    "-colorspace",
    "bt709",
]


def select_frames(intervals: list[tuple[int, int]]) -> str:
    """构造平衡的帧区间判断，长列表也不会产生数百层的加法表达式。"""
    if not intervals or any(s < 0 or e <= s for s, e in intervals):
        raise SystemExit("粗剪保留区间不能为空，且必须从非负帧开始。")
    if any(a[1] > b[0] for a, b in zip(intervals, intervals[1:])):
        raise SystemExit("粗剪区间重叠或顺序有误，请重新生成粗剪方案。")

    def tree(lo: int, hi: int) -> str:
        if hi - lo == 1:
            start, end = intervals[lo]
            return f"between(n,{start},{end - 1})"
        mid = (lo + hi) // 2
        return f"if(lt(n,{intervals[mid][0]}),{tree(lo, mid)},{tree(mid, hi)})"

    return tree(0, len(intervals))


def filter_graph(graph: str, folder: Path, index: int) -> list[str]:
    # Windows 的进程命令行有长度上限。大段口播可能有数百个保留区间。
    if WINDOWS or len(graph) > 24000:
        path = folder.resolve() / f"cuts_{index:05}.ffgraph"
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(graph)
        return ["-/filter_complex", str(path)]
    return ["-filter_complex", graph]


def check(path: Path, frames: int, rate: Fraction, *, final: bool = False) -> None:
    info = probe(path)
    video, audio = info["video"], info["audio"]
    actual = int(video.get("nb_frames", 0))
    drift = abs(float(audio["duration"]) - frames / float(rate))
    if actual != frames or abs(float(video["duration"]) - frames / float(rate)) >= 0.002:
        raise SystemExit(f"{path.name} 帧数或时间轴异常，预期 {frames} 帧，实际 {actual} 帧。")
    if drift > (max(0.025, 1024 / int(audio["sample_rate"])) if final else 0.002):
        raise SystemExit(f"{path.name} 音画时长差 {drift:.4f} 秒，请检查原片的声轨。")


def join(directory: Path, parts: list[tuple[Path, int]], rate: Fraction, output: Path) -> None:
    if not parts:
        raise SystemExit("没有可供渲染的片段，请检查挑条记录。")
    # 片名只用内部序号。按清单位置解析相对路径，目录名中可以有空格和单引号。
    manifest = directory / "concat.txt"
    listing = "".join(f"file '{p.name}'\nduration {n / float(rate):.9f}\n" for p, n in parts)
    manifest.write_text(listing, encoding="utf-8")
    run_ffmpeg(
        "-f",
        "concat",
        "-i",
        manifest.resolve(),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-map_metadata",
        "-1",
        "-c:v",
        "copy",
        "-tag:v",
        VIDEO_TAG,
        "-c:a",
        "aac",
        "-b:a",
        "320k",
        "-movflags",
        "+faststart",
        output.resolve(),
    )
    total = sum(n for _, n in parts)
    check(output, total, rate, final=True)
    print(f"{output}  {total} 帧，{total / float(rate):.3f} 秒")
