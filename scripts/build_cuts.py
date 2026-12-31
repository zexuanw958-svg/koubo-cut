"""单独保留短停顿，压缩长停顿。剪辑清单与后续渲染共用帧边界。"""

import argparse
import math
from fractions import Fraction
from pathlib import Path

from common import load_json, save_json
from timeline import frame_index


def keeps_for(duration, gaps, rate, min_gap, head, tail):
    intervals = []
    cursor = 0.0
    for s, e in sorted(gaps):
        if e - s + 1e-9 < min_gap:
            continue
        if s <= 0.05 and e >= duration - 0.05:
            continue  # 整条未检出声音时交给人判断。
        left = 0.0 if s <= 0.05 else s + head
        right = duration if e >= duration - 0.05 else e - tail
        if right - left < 0.2:
            continue
        if left > cursor:
            intervals.append((cursor, left))
        cursor = right
    if cursor < duration:
        intervals.append((cursor, duration))
    grid = [(frame_index(s, rate), frame_index(e, rate)) for s, e in intervals]
    return [(s / rate, e / rate) for s, e in grid if e > s]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clips", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--min-gap", type=float, default=2.5)
    parser.add_argument("--keep-head", type=float, default=0.75)
    parser.add_argument("--keep-tail", type=float, default=0.75)
    a = parser.parse_args()
    if (
        not all(math.isfinite(x) and x >= 0 for x in (a.min_gap, a.keep_head, a.keep_tail))
        or a.min_gap <= 0
    ):
        parser.error("停顿阈值必须为正，留白不可为负。")
    clips = load_json(a.clips)
    cursor, total = 0.0, 0.0
    bounds, report = [], []
    for clip in clips:
        duration = clip["dur"]
        rate = float(Fraction(clip["fps"]))
        kept = keeps_for(duration, clip["silences"], rate, a.min_gap, a.keep_head, a.keep_tail)
        if not kept:
            raise SystemExit(f"{clip['name']} 没有可用的保留区间，请复核原片。")
        clip["keeps"] = kept
        length = sum(e - s for s, e in kept)
        bounds.append(
            {
                "name": clip["name"],
                "timeline_start": cursor,
                "timeline_end": cursor + length,
                "keeps": kept,
            }
        )
        cursor += length
        total += duration
        extra = "，未检出人声，整条保留待复核" if clip.get("unconfirmed") else ""
        report.append(f"{clip['name']}  {duration:.2f} 秒 → {length:.2f} 秒，保留 {len(kept)} 段{extra}")
    report.append(f"共 {total:.2f} 秒 → 粗剪 {cursor:.2f} 秒，剪去 {total - cursor:.2f} 秒")
    save_json(a.out_dir / "cuts.json", clips)
    save_json(a.out_dir / "clip_bounds.json", bounds)
    (a.out_dir / "cuts_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))


if __name__ == "__main__":
    main()
