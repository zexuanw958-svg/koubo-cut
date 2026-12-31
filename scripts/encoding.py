"""帧对齐与拼接，视频在每道工序中只编码一次。"""

from fractions import Fraction
from pathlib import Path

from common import probe, run_ffmpeg

VIDEO = [
    "-c:v",
    "hevc_videotoolbox",
    "-prio_speed",
    "1",
    "-b:v",
    "40M",
    "-profile:v",
    "main",
    "-pix_fmt",
    "yuv420p",
    "-tag:v",
    "hvc1",
    "-color_primaries",
    "bt709",
    "-color_trc",
    "bt709",
    "-colorspace",
    "bt709",
]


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
        "hvc1",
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
