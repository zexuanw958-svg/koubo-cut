#!/usr/bin/env python3
"""精剪人工复核:在机器挑条(segments.json)之上按修正表改段,再重算原片区间和精剪时间。
机器只认文字,换说法的重说、整段重来、无停顿的短口吃常常漏判;
复核时照粗剪时间写一份修正表,跑完挑条后自动套上,不用手改 segments.json。

用法: apply_edits.py <segments.json> <clip_bounds.json> <edits.json>

修正表(时间都是粗剪时间轴,写 "mm:ss.xx" 或秒数):
{"sort_by_time": true,    可选:改完按粗剪时间排序(口播按录制先后,一般就是正确顺序;机器「换句首」偶尔会排乱)
 "ops": [
  {"op": "drop", "at": "01:57.80", "why": "..."},                          丢掉粗剪时间 at 所在的那段
  {"op": "set",  "at": "00:13.00", "in": "00:15.35", "text": "...", "why": "..."},   改那段的进点/出点(in/out 可只给一个)
  {"op": "add",  "in": "03:45.72", "out": "03:48.25", "text": "...", "why": "..."}   补一段(按粗剪时间插到合适位置)
 ]}

机器版先备份成 segments.machine.json(已有就不覆盖,重跑时从机器版重新套);每个被动过的段带 edit 字段,
套用清单写进同目录 edits_applied.json,take_report.py 会把它列进《挑条记录》。
"""

import json
import os
import shutil
import sys

from timeline import remap

seg_path, bounds_path, edits_path = sys.argv[1:4]
d = os.path.dirname(os.path.abspath(seg_path))
machine = os.path.join(d, "segments.machine.json")
if not os.path.exists(machine):
    shutil.copy(seg_path, machine)
segs = json.load(open(machine, encoding="utf-8-sig"))
bounds = json.load(open(bounds_path, encoding="utf-8-sig"))
E = json.load(open(edits_path, encoding="utf-8-sig"))


def sec(t):
    if isinstance(t, (int, float)):
        return float(t)
    m, s = t.split(":")
    return int(m) * 60 + float(s)


def fmt(t):
    m = int(t // 60)
    return f"{m:02d}:{t - m * 60:05.2f}"


def find(at):
    hit = [i for i, s in enumerate(segs) if s["in"] - 0.01 <= at <= s["out"] + 0.01]
    if len(hit) != 1:
        sys.exit(f"修正表:粗剪 {fmt(at)} 落在 {len(hit)} 段里,要正好一段")
    return hit[0]


applied = []
for op in E["ops"]:
    kind = op["op"]
    why = op.get("why", "")
    if kind == "drop":
        i = find(sec(op["at"]))
        s = segs.pop(i)
        applied.append(
            {"op": "丢段", "range": f"{fmt(s['in'])}–{fmt(s['out'])}", "text": s["text"], "why": why}
        )
    elif kind == "set":
        i = find(sec(op["at"]))
        s = segs[i]
        old = f"{fmt(s['in'])}–{fmt(s['out'])}"
        if "in" in op:
            s["in"] = round(sec(op["in"]), 3)
            s["in_kind"] = "人工"
        if "out" in op:
            s["out"] = round(sec(op["out"]), 3)
            s["out_kind"] = "人工"
        if s["out"] <= s["in"]:
            sys.exit(f"修正表:{old} 改完出点不晚于进点")
        if "text" in op:
            s["text"] = op["text"]
        s["edit"] = why
        s["tight"] = False
        applied.append(
            {
                "op": "改进出点",
                "range": f"{old} → {fmt(s['in'])}–{fmt(s['out'])}",
                "text": s["text"],
                "why": why,
            }
        )
    elif kind == "add":
        t_in, t_out = round(sec(op["in"]), 3), round(sec(op["out"]), 3)
        new = {
            "in": t_in,
            "out": t_out,
            "in_kind": "人工",
            "out_kind": "人工",
            "tight": False,
            "wi": [-1, -1],
            "text": op.get("text", ""),
            "units": [],
            "chapter_start": False,
            "title": None,
            "edit": why,
        }
        k = next((j for j, s in enumerate(segs) if s["in"] > t_in), len(segs))
        segs.insert(k, new)
        applied.append(
            {"op": "补段", "range": f"{fmt(t_in)}–{fmt(t_out)}", "text": new["text"], "why": why}
        )
    else:
        sys.exit(f"修正表:不认识的 op {kind}")
if E.get("sort_by_time"):
    segs.sort(key=lambda s: s["in"])
if not segs:
    sys.exit("修正表没有留下任何片段。请核对丢段操作。")
ordered = sorted(segs, key=lambda x: x["in"])
for a_, b_ in zip(ordered, ordered[1:]):
    if b_["in"] < a_["out"] and b_["in"] >= a_["in"]:
        sys.exit(f"修正表:{fmt(a_['in'])}–{fmt(a_['out'])} 和 {fmt(b_['in'])}–{fmt(b_['out'])} 重叠")

remap(segs, bounds, manual=True)
t = segs[-1]["v3_out"]
json.dump(segs, open(seg_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
json.dump(
    applied,
    open(os.path.join(d, "edits_applied.json"), "w", encoding="utf-8"),
    ensure_ascii=False,
    indent=1,
)
print(f"修正表:套用 {len(applied)} 处 → {len(segs)} 段, 时长 {t:.1f}s ({t / 60:.1f}min)")
