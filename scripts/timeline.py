"""将粗剪时间映射到原片，对首尾切点做统一取整。"""

from typing import Any

from common import validate_span


def frame_index(seconds: float, fps: float) -> int:
    """与剪辑清单的微秒精度一致，避免跨文件相减在半帧处引入舍入分歧。"""
    return round(round(seconds, 6) * fps)


def split_src(bounds: list[dict[str, Any]], start: float, end: float) -> list[tuple[str, float, float]]:
    result = []
    for clip in bounds:
        cursor = clip["timeline_start"]
        for s, e in clip["keeps"]:
            stop = cursor + e - s
            lo, hi = max(start, cursor), min(end, stop)
            if hi - lo > 0.0005:
                result.append((clip["name"], s + lo - cursor, s + hi - cursor))
            cursor = stop
    return result


def remap(segments: list[dict[str, Any]], bounds: list[dict[str, Any]], *, manual: bool = False) -> None:
    if not bounds:
        raise SystemExit("粗剪时间轴为空。")
    limit = bounds[-1]["timeline_end"]
    elapsed = 0.0
    for seg in segments:
        if not manual:
            seg["in"] = max(0.0, seg["in"])
            seg["out"] = min(limit, seg["out"])
        validate_span(seg["in"], seg["out"], limit)
        parts = split_src(bounds, seg["in"], seg["out"])
        if not parts:
            raise SystemExit("本段没有对应的原片，检查粗剪时间和映射表。")
        seg["src"] = [(name, round(s, 6), round(e, 6)) for name, s, e in parts]
        seg["v3_in"] = round(elapsed, 4)
        elapsed += sum(e - s for _, s, e in parts)
        seg["v3_out"] = round(elapsed, 4)


def snap_plan(segments: list[dict[str, Any]], fps: float) -> None:
    """报告按真正渲染的帧计时，避免多次舍入让后面的切点漂移。"""
    cursor = 0
    for seg in segments:
        pieces = [(clip, frame_index(s, fps), frame_index(e, fps)) for clip, s, e in seg["src"]]
        seg["src"] = [(c, s / fps, e / fps) for c, s, e in pieces if e > s]
        if not seg["src"]:
            raise SystemExit("有一段短于单帧，需调整起止点。")
        seg["v3_in"] = cursor / fps
        cursor += sum(e - s for c, s, e in pieces if e > s)
        seg["v3_out"] = cursor / fps
