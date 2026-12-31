#!/usr/bin/env python3
"""把原片转写(raw 时间)映射到粗剪时间轴,输出条次地图 markdown。
用法: take_map.py <cuts.json> <audio_dir> <out.md> [标题]
"""

import difflib
import json
import os
import re
import sys

cuts, adir, out = sys.argv[1:4]
title = (
    sys.argv[4] if len(sys.argv) > 4 else os.path.splitext(os.path.basename(out))[0]
)  # 默认用输出文件名,如「条次地图」
clips = json.load(open(cuts, encoding="utf-8-sig"))


def fmt(t):
    m = int(t // 60)
    s = t - m * 60
    return f"{m:02d}:{s:05.2f}"


# 时间轴映射: raw t → 粗剪 t (None = 被剪掉)
timeline = 0.0
maps = {}
bounds = {}
for c in clips:
    segs = []
    acc = timeline
    for s, e in c["keeps"]:
        segs.append((s, e, acc))
        acc += e - s
    maps[c["name"]] = segs
    bounds[c["name"]] = (timeline, acc)
    timeline = acc


def to_cut(name, t):
    for s, e, off in maps[name]:
        if s - 0.3 <= t <= e + 0.3:
            return off + min(max(t - s, 0), e - s)
    return None


def norm(x):
    return "".join(ch for ch in x if ch.strip() and ch not in "，。？！、,.?!")


lines = [
    f"# {title}",
    "",
    "> 时间对应**粗剪**。转写来自 whisper large-v3-turbo,专名会听错,只用来定位,发布前请校对。「(已剪)」是被剪掉区域里转写出的字,用来反查有没有误伤口播(静音里常有 whisper 幻听)。",
    "> 「≈重录」= 与前 6 条里某条文字相似度 ≥ 0.6,大概率是同一句的重录,请对照前后两次录音选择。",
    "",
]
lines.append("## 原片 → 粗剪时间轴")
lines.append("")
lines.append("| 原片 | 粗剪起 | 粗剪止 | 时长 |")
lines.append("|---|---|---|---|")
for c in clips:
    b = bounds[c["name"]]
    lines.append(f"| {c['name']} | {fmt(b[0])} | {fmt(b[1])} | {fmt(b[1] - b[0])} |")
lines.append("")
recent: list[str] = []
for c in clips:
    n = c["name"]
    segs = json.load(open(f"{adir}/{n}.segments.json", encoding="utf-8-sig"))
    lines.append(f"## {n}(粗剪 {fmt(bounds[n][0])} – {fmt(bounds[n][1])})")
    lines.append("")
    if c.get("unconfirmed"):
        lines.extend(["**未检出人声，整条保留，请复听。**", ""])
    repeats = 0
    noise = 0
    for sg in segs:
        txt = sg["text"].strip()
        if not txt:
            continue
        cs = to_cut(n, sg["start"])
        ts = fmt(cs) if cs is not None else "(已剪)"
        nt = norm(txt)
        if re.search(r"(.{1,4})(\1){4,}", nt) or (len(nt) > 12 and len(set(nt)) / len(nt) < 0.2):
            noise += 1
            lines.append(f"- `{ts}` _(噪声/幻听,忽略)_")
            continue
        best = max((difflib.SequenceMatcher(None, r, nt).ratio() for r in recent), default=0)
        tag = " **≈重录**" if best >= 0.6 and len(nt) >= 4 else ""
        if tag:
            repeats += 1
        if sg.get("recovered"):
            tag += " **补转，请复听**"
        lines.append(f"- `{ts}` {txt}{tag}")
        recent = (recent + [nt])[-6:]
    lines.append("")
    lines.append(f"_{n}:{len(segs)} 条转写,其中 {repeats} 条疑似重录,{noise} 条噪声。_")
    lines.append("")
open(out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
print(f"written {out}")
