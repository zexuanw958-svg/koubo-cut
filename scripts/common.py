"""Shared paths, input checks and time conversions for the two editing stages."""

from __future__ import annotations

import json
import math
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"
if WINDOWS:
    # Windows 的重定向输出可能仍使用传统代码页，统一用 UTF-8 传递中文报告与错误。
    for _stream in (sys.stdout, sys.stderr):
        if _stream is not None and not _stream.isatty() and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
VIDEO_ENCODER = "libx264" if WINDOWS else "hevc_videotoolbox"
VIDEO_TAG = "avc1" if WINDOWS else "hvc1"
MODEL = (
    "mobiuslabsgmbh/faster-whisper-large-v3-turbo" if WINDOWS else "mlx-community/whisper-large-v3-turbo"
)
PROMPT = "以下是普通话口播，简体中文。"


def model_location() -> str:
    """可选的离线模型目录。未指定时由对应后端下载或复用缓存。"""
    override = os.environ.get("KOUBO_WHISPER_MODEL")
    if not override:
        return MODEL
    path = Path(override).expanduser().resolve()
    files = (
        ("config.json", "model.bin", "tokenizer.json")
        if WINDOWS
        else ("config.json", "weights.safetensors")
    )
    if not all((path / item).is_file() for item in files):
        raise SystemExit(f"KOUBO_WHISPER_MODEL 需指向本平台完整模型目录，请检查 {path}。")
    return str(path)


def check_review_name(name: str) -> None:
    # 两个 Lua 文件的后缀直接采用审阅名称，避免转写完成后才报文件名错误。
    forbidden = "/\\" + ('<>:"|?*' if WINDOWS else "")
    if not name.strip() or any(ord(c) < 32 or c in forbidden for c in name):
        raise SystemExit("审阅名含文件名禁用字符，请用 --review-name 指定普通名称，如 口播复审。")
    filename = f"精剪染色-{name}.lua"
    units = len(filename.encode("utf-16-le")) // 2 if WINDOWS else len(filename.encode("utf-8"))
    if units > 255:
        raise SystemExit("审阅文件名过长，请用 --review-name 指定较短的名字。")


def display_path(file: Path, directory: Path) -> str:
    """报告和导出文件在不同 Windows 盘符时没有相对路径。"""
    if file.drive.casefold() != directory.drive.casefold():
        return str(file)
    return os.path.relpath(file, directory)


def step(script: str, *args: object) -> None:
    print(f"\n· {script}", flush=True)
    try:
        subprocess.run([sys.executable, "-X", "utf8", str(HERE / script), *map(str, args)], check=True)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"{script} 没有完成，请检查上方提示。已生成的文件保留在工作目录。") from exc


def run_ffmpeg(*args: object) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", *map(str, args)],
        check=True,
    )


def audio16(source: Path, target: Path) -> None:
    run_ffmpeg(
        "-i",
        source.resolve(),
        "-map",
        "0:a:0",
        "-ac",
        1,
        "-ar",
        16000,
        "-c:a",
        "pcm_s16le",
        target.resolve(),
    )


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def probe(path: Path) -> dict[str, Any]:
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-of",
            "json",
            "-show_entries",
            "stream=codec_type,width,height,nb_frames,r_frame_rate,avg_frame_rate,"
            "start_time,duration,sample_rate,channels,color_transfer:stream_side_data=rotation",
            str(path.resolve()),
        ]
    )
    streams = json.loads(raw)["streams"]
    video = next((v for v in streams if v["codec_type"] == "video"), None)
    audio = next((v for v in streams if v["codec_type"] == "audio"), None)
    if not video or not audio:
        raise SystemExit(f"{path.name} 需同时含视频和音轨。")
    return {"video": video, "audio": audio}


def rate_of(video: dict[str, Any]) -> Fraction:
    try:
        rate = Fraction(video["r_frame_rate"])
        avg = Fraction(video["avg_frame_rate"])
    except (ValueError, KeyError, ZeroDivisionError) as exc:
        raise SystemExit("无法确定帧率，请先转为恒定帧率视频。") from exc
    if rate <= 0 or abs(rate - avg) > 0.001:
        raise SystemExit(f"检测到不同的标称帧率与平均帧率（{rate} / {avg}），请先转为恒定帧率。")
    return rate


@dataclass(frozen=True)
class Sources:
    files: dict[str, Path]
    rate: Fraction
    frames: dict[str, int]
    signature: tuple[int, ...]

    def manifest(self) -> dict[str, Any]:
        return {
            "fps": str(self.rate),
            "format": list(self.signature),
            "clips": [
                {"name": path.name, "bytes": path.stat().st_size, "frames": self.frames[stem]}
                for stem, path in self.files.items()
            ],
        }


def files_in(directory: Path) -> dict[str, Path]:
    if not directory.is_dir():
        raise SystemExit(f"找不到原片目录 {directory}")
    paths = sorted(
        p
        for p in directory.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in {".mp4", ".mov"}
    )
    if not paths:
        raise SystemExit(f"{directory} 下没有可读的 MP4 或 MOV 原片。")
    stems = [p.stem.casefold() for p in paths]
    if len(stems) != len(set(stems)):
        raise SystemExit("原片有同名文件，请先给不同素材取不同的文件名，扩展名不参与区分。")
    if any(any(c in p.name for c in "\t\r\n") for p in paths):
        raise SystemExit("请先去掉原片文件名里的制表符和换行。")
    return {p.stem: p.absolute() for p in sorted(paths, key=lambda p: p.stem)}


def sources(directory: Path) -> Sources:
    files = files_in(directory)
    frames: dict[str, int] = {}
    formats: set[tuple[int, ...]] = set()
    rates: set[Fraction] = set()
    for name, path in files.items():
        info = probe(path)
        v, a = info["video"], info["audio"]
        rate = rate_of(v)
        if "start_time" in v and "start_time" in a:
            offset = abs(float(a["start_time"]) - float(v["start_time"]))
            if offset > max(0.025, 1 / float(rate)):
                raise SystemExit(f"{path.name} 音画起点相差 {offset:.3f} 秒，请先对齐音画再剪。")

        if v.get("color_transfer") in {"smpte2084", "arib-std-b67"}:
            raise SystemExit(f"{path.name} 是 HDR，请先转换成 SDR。")
        rotation = next(
            (int(x["rotation"]) % 360 for x in v.get("side_data_list", []) if "rotation" in x), 0
        )
        signature = (
            int(v["width"]),
            int(v["height"]),
            rotation,
            int(a["sample_rate"]),
            int(a["channels"]),
        )
        formats.add(signature)
        rates.add(rate)
        frames[name] = int(v["nb_frames"]) if v.get("nb_frames") else round(float(v["duration"]) * rate)
        if frames[name] < 1:
            raise SystemExit(f"{path.name} 没有可用的视频帧。")
        if a.get("duration") and abs(float(a["duration"]) - frames[name] / float(rate)) > 0.12:
            raise SystemExit(f"{path.name} 的音视频时长相差超过 0.12 秒，请先检查源文件。")
    if len(rates) != 1 or len(formats) != 1:
        raise SystemExit("同一批原片需使用相同的帧率、分辨率、旋转方向、采样率和声道数。")
    return Sources(files, rates.pop(), frames, formats.pop())


def require_tools() -> None:
    arch = platform.machine().lower()
    if not (
        (sys.platform == "darwin" and arch == "arm64")
        or (WINDOWS and arch in {"amd64", "x86_64"} and sys.maxsize > 2**32)
    ):
        raise SystemExit("请使用 Apple 芯片 Mac 或 Windows x64，对应原生 64 位 Python 3.12。")
    model_location()
    for program in ("ffmpeg", "ffprobe"):
        if not shutil.which(program):
            raise SystemExit(f"未找到 {program}。请安装 FFmpeg 并确认它可从终端启动。")
    encoders = subprocess.check_output(
        ["ffmpeg", "-hide_banner", "-encoders"], encoding="utf-8", errors="replace"
    )
    if VIDEO_ENCODER not in encoders.split():
        raise SystemExit(f"当前 FFmpeg 未提供 {VIDEO_ENCODER} 编码器。请安装带此编码器的 FFmpeg。")


def new_workspace(src: Path, work: Path, targets: list[Path]) -> None:
    root, raw = work.resolve(), src.resolve()
    if root == raw or raw in root.parents:
        raise SystemExit("请把工作目录放在原片目录外，避免把输出误当作原片。")
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise SystemExit(f"工作目录非空，请换用一个新目录，如 {root.name}-v2。")
    paths = [p.resolve() for p in targets]
    if len(set(paths)) != len(paths):
        raise SystemExit("不同输出文件不可共用一个路径。")
    for p in paths:
        if p == raw or raw in p.parents or p.exists() or p == root:
            raise SystemExit(f"拒绝覆盖原片或已有文件，请换一个输出位置 {p}")
    root.mkdir(parents=True, exist_ok=True)
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)


def timestamp(seconds: float) -> str:
    total = max(0, round(seconds * 1000))
    hours, rest = divmod(total, 3600000)
    minutes, rest = divmod(rest, 60000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02},{millis:03}"


def write_srt(path: Path, segments: list[dict[str, Any]]) -> None:
    with path.open("x", encoding="utf-8") as output:
        n = 0
        for seg in segments:
            text = seg["text"].strip()
            if not text or seg["end"] <= seg["start"]:
                continue
            n += 1
            output.write(f"{n}\n{timestamp(seg['start'])} --> {timestamp(seg['end'])}\n{text}\n\n")


def validate_span(start: float, end: float, duration: float) -> None:
    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end <= duration + 0.001):
        raise SystemExit(f"剪辑区间 {start}–{end} 秒不在 0–{duration:.3f} 秒的有效范围内。")
