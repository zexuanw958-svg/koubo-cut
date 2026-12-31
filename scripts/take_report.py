#!/usr/bin/env python3
"""把 pick_takes.py 的输出整理成便于复核的《挑条记录》markdown + 逐条决策 txt。
用法: take_report.py <segments.json> <decisions.json> <out.md> <out_decisions.txt> --title "..." --video 成片相对路径 --srt 字幕相对路径 --v2-dur 秒数 [--plan-only]
"""

import argparse
import difflib
import json
import os
import re

ap = argparse.ArgumentParser()
ap.add_argument("segments")
ap.add_argument("decisions")
ap.add_argument("out_md")
ap.add_argument("out_txt")
ap.add_argument("--title", default="精剪挑条记录")
ap.add_argument("--video", default="精剪.mp4")
ap.add_argument("--srt", default="精剪-SRT字幕.srt")
ap.add_argument("--v2-dur", type=float, default=0.0)
ap.add_argument("--plan-only", action="store_true")
ap.add_argument(
    "--review-name", default=None, help="达芬奇染色审阅脚本的名字后缀(resolve_review.py build --name)"
)
a = ap.parse_args()
segs = json.load(open(a.segments, encoding="utf-8-sig"))
dec = json.load(open(a.decisions, encoding="utf-8-sig"))
_ep = os.path.join(os.path.dirname(os.path.abspath(a.segments)), "edits_applied.json")
edits = (
    json.load(open(_ep, encoding="utf-8"))
    if os.path.exists(_ep) and os.path.exists(_ep.replace("edits_applied", "segments.machine"))
    else []
)
_sp = os.path.join(os.path.dirname(os.path.abspath(a.segments)), "swallow_flags.json")
swallow = json.load(open(_sp, encoding="utf-8")) if os.path.exists(_sp) else []


def fmt(t):
    m = int(t // 60)
    s = t - m * 60
    return f"{m:02d}:{s:05.2f}"


def clean(t):
    return t.replace("|", "｜").replace(chr(10), " ").strip()


def norm(t):
    return re.sub(r'[\s，。？！、,.?!:：;；"“”‘’()（）\-—…·%]', "", t).lower()


def has_stutter(t):
    n = norm(t)
    for i in range(len(n) - 2):
        g = n[i : i + 3]
        j = n.find(g, i + 3)
        if (
            4 <= j - i <= 20
            and difflib.SequenceMatcher(None, n[i:j], n[j : j + (j - i)], autojunk=False).ratio() >= 0.6
        ):
            return True
    return False


# 逐条决策 txt
L = []
for d in dec:
    extra = ""
    if d["action"] in ("覆盖", "换句首"):
        extra = f"  ← 顶掉[{d.get('replaces', '')[:46]}] {d.get('kind', '')} d={d.get('dcov')} u={d.get('ucov')} tail={d.get('tail_after')}"
    elif "near_miss" in d:
        extra = f"  (近似未采纳 {d['near_miss']})"
    elif "next" in d:
        extra = f"  → 下一条[{d['next']}]"
    L.append(f"{d['unit']:3d} {d['t']} {d['action']:<12} {d['text'][:46]}{extra}")
open(a.out_txt, "w", encoding="utf-8").write("\n".join(L) + "\n")

rows = []
for i, s in enumerate(segs):
    note = []
    if s.get("title"):
        note.append("念出的章节标题")
    elif s.get("chapter_start"):
        note.append("章节起点")
    if s.get("tight"):
        note.append("紧拼接(无停顿口吃处硬切)")
    if s.get("edit"):
        note.append("复核：" + s["edit"])
    if s["in_kind"] == "能量谷":
        note.append("进点在句中")
    if s["out_kind"] == "能量谷":
        note.append("出点在句中")
    src = "+".join(f"{c} {fmt(x)}–{fmt(y)}" for c, x, y in s["src"])
    rows.append(
        (i, fmt(s["v3_in"]), f"{fmt(s['in'])}–{fmt(s['out'])}", src, clean(s["text"]), "，".join(note))
    )
cnt: dict[str, int] = {}
for d in dec:
    k = d["action"].split("(")[0]
    cnt[k] = cnt.get(k, 0) + 1
kept = segs[-1]["v3_out"]
splices = [r for r in rows if "句中" in r[5] or "紧拼接" in r[5]]
M = []
M.append(f"# {a.title}")
M.append("")
base = os.path.dirname(os.path.abspath(a.segments))
with open(os.path.join(base, "settings.json"), encoding="utf-8") as cfg:
    settings = json.load(cfg)
if a.plan_only:
    M.append("这是挑条方案，尚未生成精剪视频和字幕。")
else:
    M.append(f"从原片直接导出了 {a.video}，定位字幕在 {a.srt}。")
M.append("")
M.append(f"粗剪 {fmt(a.v2_dur)} → 精剪 {fmt(kept)}，共 {len(segs)} 段。")
M.append(
    f"识别 {len(dec)} 条，覆盖 {cnt.get('覆盖', 0)} 次，换句首 {cnt.get('换句首', 0)} 次，丢弃 {cnt.get('丢弃', 0)} 条。详细记录见工作目录的《挑条决策全录.txt》。"
)
M.append("")
M.append("## 一、优先复听的位置")
M.append("")
checks = os.path.join(base, "pop_scan.json")
if not a.plan_only and os.path.isfile(checks):
    scan = json.load(open(checks, encoding="utf-8"))
    M.append(
        f"实测 {len(scan)} 个拼接点。按切点前后 10 毫秒的电平变化排序，优先回听下列位置。倍数大也可能是正常起音。"
    )
    M.extend(f"- 精剪 {hit['time']} 前后电平相差 {hit['ratio']} 倍" for hit in scan[:5])
    M.append("")
recovered = json.load(open(os.path.join(base, "asr_words.json"), encoding="utf-8"))
for item in recovered:
    if item.get("recovered"):
        M.append(f"- 粗剪 {fmt(item['start'])} 补转「{item['text'][:40]}」，请核对原声。")
M.append("")
if edits:
    M.append(f"已按修正表调整 {len(edits)} 处。初始方案保留在 segments.machine.json。")
    M.append("")
    for e in edits:
        M.append(f"- **{e['op']}** 粗剪 {e['range']}「{clean(e['text'])[:30]}」：{e['why']}")
    M.append("")


def where(t):  # 粗剪时间 → 精剪时间(落在被丢掉的段里就说明)
    for sg in segs:
        if sg["in"] - 0.05 <= t <= sg["out"] + 0.05:
            return f"精剪 {fmt(sg['v3_in'] + max(0.0, t - sg['in']))}"
    return "这段已丢掉"


if swallow:
    fixed = [f for f in swallow if f["outcome"] != "只标记"]
    marked = [f for f in swallow if f["outcome"] == "只标记"]
    M.append(
        f"**吞掉的重说**：whisper 会把「停顿 + 重说的第二遍」塞进一个字的时长里，转写里看不出重复。机器找到 {len(swallow)} 个拉长到 1.2 秒以上的词，分段重新转写后改好 {len(fixed)} 处，另有 {len(marked)} 处需复听。"
    )
    M.append("")
    for f in fixed:
        M.append(
            f"- 已改 · 粗剪 {f['t']}（{where(f['sec'] + f['dur'])}）「{f['word']}」拉长 {f['dur']} 秒 → 重转出「{clean(f['new_text'])[:50]}」"
        )
    for f in marked:
        M.append(
            f"- **请听** · 粗剪 {f['t']}（{where(f['sec'])}）「{clean(f['text'])[:30]}」：「{f['word']}」拉长 {f['dur']} 秒，可能吞了口吃或假起头，机器拆不开，也可能只是说话时故意停顿或英文专名念得慢"
        )
    M.append("")
M.append("文字相似的两遍可能语气不同。请优先核对短句、重说和句中接缝。")
M.append("")
n_flag = 0
for i, s in enumerate(segs):
    t = clean(s["text"])
    if s.get("title"):
        M.append(
            f"- **{fmt(s['v3_in'])}** 「{t}」：读出的章节标题，按 --keep-titles 保留，请确认是否保留。"
        )
        n_flag += 1
for d in dec:
    if d["action"].startswith("标题"):
        M.append(
            f"- **粗剪 {d['t']}** 「{clean(d['text'])}」：读出的章节标题，默认已丢弃，要留就加 `--keep-titles` 重跑。"
        )
        n_flag += 1
for i, s in enumerate(segs):
    t = clean(s["text"])
    if has_stutter(s["text"]) and not s.get("tight"):
        M.append(
            f"- **{fmt(s['v3_in'])}** 「{t[:40]}…」：句内口吃/重来，两遍之间没有停顿，机器没敢切，原样保留。"
        )
        n_flag += 1
    elif len(norm(s["text"])) <= 6 and not s.get("title"):
        M.append(f"- **{fmt(s['v3_in'])}** 「{t}」：很短的独立段，可能是弃句或半句，请确认要不要。")
        n_flag += 1
if splices:
    M.append(f"- **{len(splices)} 段涉及句中拼接**。请复听下表中标注句中进出点或紧拼接的位置。")
M.append("- 所有专名在转写里都可能写错，表里的文字只用来定位，请以原声为准。")
M.append("")
M.append("## 二、分段表（精剪时间 → 粗剪时间 → 原片时间）")
M.append("")
M.append("| # | 精剪起点 | 粗剪区间 | 原片区间 | 转写文字 | 备注 |")
M.append("|---|---|---|---|---|---|")
for r in rows:
    M.append(f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} |")
M.append("")
M.append("## 三、选择依据")
M.append("")
M.append("重录时优先保留靠后、完整的说法。只补录半句时尝试衔接前半句。两次都完整时，请自行比较语气。")
M.append(
    f"本次句首、句尾各外扩 {settings['pre']} 秒、{settings['post']} 秒，章节起点额外留 {settings['long_gap']} 秒。"
)
M.append(
    "保留匹配到的章节标题。"
    if settings["keep_titles"]
    else "若提供口播稿，默认去除匹配到的独立章节标题。"
)
M.append(
    "已跳过长词探针。"
    if settings["no_probe"]
    else "长词会尝试拆开重听。过短的口吃、连续重说和换一种措辞的整段重录仍可能漏判。"
)
if a.review_name:
    M.extend(
        [
            "",
            "## 四、可选的达芬奇审阅",
            "",
            f"工作目录中的「达芬奇审阅」下已生成「精剪染色-{a.review_name}」和「精剪读回-{a.review_name}」两个 Lua 文件，未自动安装。玫红和土黄建议删除，黄色建议复听，无色保留。",
        ]
    )
open(a.out_md, "w", encoding="utf-8").write("\n".join(M) + "\n")
print(f"report: {len(segs)} 段, {len(splices)} 处句中拼接, {n_flag} 处提醒 → {a.out_md}")
