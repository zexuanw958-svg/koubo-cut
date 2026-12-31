#!/usr/bin/env python3
"""精剪口播，按文字和停顿选择重录，回到相机原片取材。"""

import argparse
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from common import (
    PROMPT,
    audio16,
    load_json,
    new_workspace,
    probe,
    rate_of,
    require_tools,
    run_ffmpeg,
    save_json,
    sources,
    step,
)
from timeline import snap_plan


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rough", required=True, type=Path, help="粗剪视频文件")
    ap.add_argument("--src", required=True, type=Path, help="粗剪使用的同一批原片")
    ap.add_argument("--bounds", type=Path, help="默认取粗剪视频旁的 clip_bounds.json")
    ap.add_argument("--work", required=True, type=Path, help="新的精剪结果目录")
    ap.add_argument("--out-video", type=Path, help="默认写入工作目录下的 fine.mp4")
    ap.add_argument("--out-srt", type=Path, help="默认写入工作目录下的 fine.srt")
    ap.add_argument("--report", type=Path)
    ap.add_argument("--title", default="精剪挑条记录")
    ap.add_argument("--script", type=Path, help="包含二级标题的 Markdown 口播稿")
    ap.add_argument("--alias", type=Path, help="专名别名表 JSON")
    ap.add_argument("--edits", type=Path, help="粗剪时间轴上的复核修正表 JSON")
    ap.add_argument("--asr-prompt", default=PROMPT)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument(
        "--skip-render", action="store_true", help="只出挑条记录和时间轴，不生成精剪视频或字幕"
    )
    ap.add_argument("--pre", type=float, default=0.05)
    ap.add_argument("--post", type=float, default=0.05)
    ap.add_argument("--long-gap", type=float, default=0.0)
    ap.add_argument("--min-dcov", type=float, default=0.4)
    ap.add_argument("--keep-titles", action="store_true", help="保留匹配到的口播章节标题")
    ap.add_argument("--no-probe", action="store_true", help="跳过长词重说探针")
    ap.add_argument("--review-name", help="达芬奇审阅脚本名称后缀，默认取工作目录名")
    a = ap.parse_args()
    if (
        a.jobs <= 0
        or not 0 <= a.min_dcov <= 1
        or not all(math.isfinite(v) and v >= 0 for v in (a.pre, a.post, a.long_gap))
    ):
        ap.error("请检查并行数、相似度和停顿参数。")
    require_tools()
    src, work, rough = a.src.resolve(), a.work.resolve(), a.rough.resolve()
    bounds = (a.bounds or rough.with_name("clip_bounds.json")).resolve()
    for file in (rough, bounds, a.script, a.alias, a.edits):
        if file is not None and not file.is_file():
            ap.error(f"找不到 {file}。请检查原片、粗剪和参数路径。")
    media = sources(src)
    mapping = load_json(bounds)
    manifest = bounds.with_name("sources.json")
    if manifest.exists() and media.manifest() != load_json(manifest):
        ap.error("原片名称、大小、帧数或格式与粗剪记录不符。请使用同一批原片。")
    if not mapping or [clip["name"] for clip in mapping] != list(media.files):
        ap.error("原片列表与 clip_bounds.json 不符。")
    rough_info = probe(rough)["video"]
    duration = float(rough_info["duration"])
    if rate_of(rough_info) != media.rate or abs(duration - mapping[-1]["timeline_end"]) > 1.0 / float(
        media.rate
    ):
        ap.error("粗剪帧率或时长与时间映射不符。请使用粗剪直接导出的版本。")
    video = (a.out_video or work / "fine.mp4").resolve()
    subtitles = (a.out_srt or work / "fine.srt").resolve()
    report = (a.report or work / "挑条记录.md").resolve()
    if (video.suffix.lower(), subtitles.suffix.lower(), report.suffix.lower()) != (
        ".mp4",
        ".srt",
        ".md",
    ):
        ap.error("请分别使用 .mp4、.srt 和 .md 输出文件。")
    name = a.review_name or work.name
    if not name.strip() or any(c in name for c in "/\\\r\n\t"):
        ap.error("达芬奇审阅名称请用普通文件名。")
    new_workspace(src, work, [video, subtitles, report])
    save_json(
        work / "settings.json",
        {
            k: getattr(a, k)
            for k in ("pre", "post", "long_gap", "min_dcov", "keep_titles", "no_probe", "skip_render")
        },
    )
    vad, words = work / "vad_fine.json", work / "asr_words.json"
    kept, decisions = work / "segments.json", work / "decisions.json"
    with TemporaryDirectory(dir=work, prefix="tmp-") as tmp:
        temp = Path(tmp)
        wav = temp / "rough.wav"
        audio16(rough, wav)
        step("vad_fine.py", wav, vad)
        step("asr_words.py", wav, words, a.asr_prompt)
        if not a.no_probe:
            repaired = work / "asr_words.repaired.json"
            step(
                "swallow_probe.py",
                words,
                wav,
                repaired,
                work / "swallow_flags.json",
                "--prompt",
                a.asr_prompt,
            )
            words = repaired
        extra = []
        if a.keep_titles:
            extra.append("--keep-titles")
        if a.script:
            extra.extend(["--script", str(a.script.resolve())])
        if a.alias:
            extra.extend(["--alias", str(a.alias.resolve())])
        step(
            "pick_takes.py",
            words,
            vad,
            wav,
            bounds,
            work,
            "--pre",
            a.pre,
            "--post",
            a.post,
            "--long-gap",
            a.long_gap,
            "--min-dcov",
            a.min_dcov,
            *extra,
        )
        if a.edits:
            step("apply_edits.py", kept, bounds, a.edits.resolve())
        plan = load_json(kept)
        snap_plan(plan, float(media.rate))
        save_json(kept, plan)
        step(
            "resolve_review.py",
            "build",
            "--work",
            work,
            "--bounds",
            bounds,
            "--src",
            src,
            "--name",
            name,
            "--fps",
            float(media.rate),
        )
        report_args = [
            kept,
            decisions,
            report,
            work / "挑条决策全录.txt",
            "--title",
            a.title,
            "--video",
            os.path.relpath(video, report.parent),
            "--srt",
            os.path.relpath(subtitles, report.parent),
            "--v2-dur",
            duration,
            "--review-name",
            name,
        ]
        step("take_report.py", *report_args, "--plan-only")
        if a.skip_render:
            print(f"已生成挑条方案 {report}，没有渲染成片。")
            return
        render = temp / "render"
        step("render_segments.py", kept, src, render, video, "--jobs", a.jobs)
        samples = temp / "check.wav"
        run_ffmpeg("-i", video, "-map", "0:a:0", "-ac", 1, "-ar", 48000, "-c:a", "pcm_s16le", samples)
        step("pop_scan.py", render / "frames.json", samples, work / "pop_scan.json")
        audio16(video, temp / "fine.wav")
        step("srt.py", temp / "fine.wav", subtitles, a.asr_prompt)
        step("take_report.py", *report_args)
    print(f"精剪 {video}\n定位字幕 {subtitles}\n挑条记录 {report}")


if __name__ == "__main__":
    main()
