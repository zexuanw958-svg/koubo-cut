#!/usr/bin/env python3
"""粗剪单人口播。只缩短长时间无人声的部分，保留每次重录。"""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from common import PROMPT, audio16, new_workspace, require_tools, save_json, sources, step


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", required=True, type=Path, help="只放原始 MP4 / MOV 的目录")
    ap.add_argument("--work", required=True, type=Path, help="新的粗剪结果目录")
    ap.add_argument("--out-video", type=Path, help="默认写入工作目录下的 rough.mp4")
    ap.add_argument("--out-srt", type=Path, help="默认写入工作目录下的 rough.srt")
    ap.add_argument("--map", type=Path, help="条次地图路径")
    ap.add_argument("--asr-prompt", default=PROMPT, help="普通话识别提示，可附专名")
    ap.add_argument("--min-gap", type=float, default=2.5)
    ap.add_argument("--keep-head", type=float, default=0.75)
    ap.add_argument("--keep-tail", type=float, default=0.75)
    a = ap.parse_args()
    require_tools()
    src, work = a.src.resolve(), a.work.resolve()
    media = sources(src)
    video = (a.out_video or work / "rough.mp4").resolve()
    srt = (a.out_srt or work / "rough.srt").resolve()
    take_map = (a.map or work / "条次地图.md").resolve()
    if (
        video.suffix.lower() != ".mp4"
        or srt.suffix.lower() != ".srt"
        or take_map.suffix.lower() != ".md"
    ):
        ap.error("请分别使用 .mp4、.srt 和 .md 输出文件。")
    if a.min_gap <= 0 or min(a.keep_head, a.keep_tail) < 0:
        ap.error("停顿阈值必须为正，留白不可为负。")
    new_workspace(src, work, [video, srt, srt.with_suffix(".segments.json"), take_map])
    save_json(work / "sources.json", media.manifest())
    print(f"原片 {len(media.files)} 条，帧率 {media.rate}。")
    vad = work / "speech.json"
    transcripts = work / "原片转写"
    with TemporaryDirectory(dir=work, prefix="tmp-") as tmp:
        temp = Path(tmp)
        waves = temp / "wav"
        waves.mkdir()
        files = []
        for name, path in media.files.items():
            wav = waves / f"{name}.wav"
            audio16(path, wav)
            files.append(wav)
        step("vad.py", vad, *files)
        step("vad_to_clips.py", vad, src, work / "clips.json")
        step(
            "build_cuts.py",
            work / "clips.json",
            work,
            "--min-gap",
            a.min_gap,
            "--keep-head",
            a.keep_head,
            "--keep-tail",
            a.keep_tail,
        )
        step("render_cut.py", work / "cuts.json", src, temp / "render", video)
        audio16(video, temp / "rough.wav")
        step("transcribe.py", waves, transcripts, temp / "rough.wav", srt, "--prompt", a.asr_prompt)
        step("take_map.py", work / "cuts.json", transcripts, take_map)
    print(f"粗剪 {video}\n定位字幕 {srt}\n条次地图 {take_map}\n精剪所需映射 {work / 'clip_bounds.json'}")


if __name__ == "__main__":
    main()
