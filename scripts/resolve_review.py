#!/usr/bin/env python3
"""生成本地达芬奇审阅脚本，读取标色后的片段并生成精剪清单。

标色审阅的思路参考陈与小金。脚本只生成在工作目录中，安装和执行由使用者决定。
Pink / Tan 表示建议删除的人声和停顿，Yellow 表示需要复听，未标色为保留。
在单独的空项目里运行 Lua。没有 io 的脚本环境通过带标记的 Resolve 日志传递结果。
"""

import argparse
import json
import os
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any

from common import WINDOWS, check_review_name, files_in, new_workspace, sources
from timeline import frame_index, split_src

DELETE_COLORS = ("Pink", "Tan")
if WINDOWS:
    support = (
        Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        / "Blackmagic Design"
        / "DaVinci Resolve"
        / "Support"
    )
else:
    support = Path.home() / "Library" / "Application Support" / "Blackmagic Design" / "DaVinci Resolve"
RESOLVE_LOG = os.environ.get("RESOLVE_DEBUG_LOG") or str(support / "logs" / "ResolveDebug.txt")
TAG = "〔精剪审阅〕"


def fmt(t):
    m = int(t // 60)
    return f"{m:02d}:{t - m * 60:05.2f}"


def sec(s):
    m, x = s.split(":")
    return int(m) * 60 + float(x)


def load(path, default=None):
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else default


def lua_str(s):
    text = str(s)
    delim = "=="
    while f"]{delim}]" in text:
        delim += "="
    return f"[{delim}[{text}]{delim}]"


def resolve_log_errors(name, script):
    """达芬奇日志里「<script>-<name>.lua」最近一次运行之后的报错行(没有带标记的输出时取全部)。"""
    if not os.path.exists(RESOLVE_LOG):
        return []
    start, errs, run = 0, [], None
    for i, line in enumerate(open(RESOLVE_LOG, encoding="utf-8", errors="replace")):
        j = line.find(TAG)
        if j >= 0:
            parts = line[j + len(TAG) :].split("\t", 3)
            if len(parts) == 4 and parts[1] == name and parts[2] != run:
                run, start = parts[2], i
        elif f"{script}-{name}.lua:" in line:
            errs.append((i, line.strip()))
    return [t for i, t in errs if i >= start]


def recent_log(name: str, kinds: set[str]) -> dict[str, list[str]]:
    """同一次运行的片段、结束标记和报错要一起读，避免沿用上一轮。"""
    if not os.path.isfile(RESOLVE_LOG):
        return {}
    current = None
    data: dict[str, list[str]] = {}
    with open(RESOLVE_LOG, encoding="utf-8", errors="replace") as log:
        for line in log:
            _, marker, payload = line.partition(TAG)
            if not marker:
                continue
            parts = payload.rstrip("\r\n").split("\t", 3)
            if len(parts) != 4:
                continue
            kind, project, run, value = parts
            if project != name or kind not in kinds:
                continue
            if run != current:
                current, data = run, {}
            data.setdefault(kind, []).append(value)
    return data


# ---------------------------------------------------------------- build
def build(a):
    check_review_name(a.name)
    W = a.work
    out_dir = os.path.join(W, "达芬奇审阅")
    new_workspace(Path(a.src), Path(out_dir), [])
    segs = load(os.path.join(W, "segments.json"))
    decs = load(os.path.join(W, "decisions.json"), [])
    asr = load(os.path.join(W, "asr_words.repaired.json")) or load(os.path.join(W, "asr_words.json"), [])
    vad = (load(os.path.join(W, "vad_fine.json"), {}) or {}).get("fine", [])
    flags = load(os.path.join(W, "swallow_flags.json"), [])
    bounds = json.load(open(a.bounds, encoding="utf-8-sig"))
    if not segs:
        sys.exit(f"{W} 里没有 segments.json,先跑 run_fine_cut.py(可加 --skip-render)")
    FPS = float(sources(Path(a.src)).rate) if a.fps is None else a.fps
    T = bounds[-1]["timeline_end"]
    words = [
        (w["s"], w["e"], w["w"])
        for s in asr
        for w in s["words"]
        if w.get("s") is not None and w.get("e") is not None
    ]

    # 粗剪时间轴切成「机器保留的段」和「中间被删的部分」,按录制顺序排
    order = sorted(range(len(segs)), key=lambda i: segs[i]["in"])
    pts = sorted(
        set(
            [0.0, T]
            + [min(T, max(0.0, s["in"])) for s in segs]
            + [min(T, max(0.0, s["out"])) for s in segs]
        )
    )
    elem: list[tuple[float, float, int | None]] = []
    for t0, t1 in zip(pts, pts[1:]):
        if t1 - t0 < 1e-4:
            continue
        mid = (t0 + t1) / 2
        owner = next((i for i in order if segs[i]["in"] <= mid <= segs[i]["out"]), None)
        elem.append((t0, t1, owner))
    pieces: list[dict[str, Any]] = []
    for t0, t1, owner in elem:
        if pieces and pieces[-1]["seg"] == owner:
            pieces[-1]["t1"] = t1
        else:
            pieces.append({"t0": t0, "t1": t1, "seg": owner})

    def vad_overlap(t0, t1):
        return sum(max(0.0, min(t1, e) - max(t0, s)) for s, e in vad)

    def words_in(t0, t1):
        return "".join(w for s, e, w in words if t0 <= (s + e) / 2 <= t1).strip()

    dec_t = [(sec(d["t"]), sec(d["t_end"]), d) for d in decs]
    replaced_by = {}
    for d in decs:
        for u in d.get("replaced_units", []):
            replaced_by[u] = d

    def delete_reasons(t0, t1):
        rs = []
        for f in flags:
            if f["outcome"] != "只标记" and f.get("split_sec") and t0 - 0.3 <= f["sec"] <= t1 + 0.3:
                rs.append("吞掉的重说的前一遍(转写原本看不出重复,分段重转才露出来)")
        for d0, d1, d in dec_t:
            if min(t1, d1) - max(t0, d0) < 0.05:
                continue
            act = d["action"]
            if act.startswith("丢弃"):
                rs.append(act)
            elif act.startswith("标题"):
                rs.append("念出的章节标题(默认丢弃)")
            elif d["unit"] in replaced_by:
                rs.append(f"粗剪 {replaced_by[d['unit']]['t']} 重说了,留后一遍")
            else:
                rs.append("段内长停顿或句尾收紧")
        return list(OrderedDict.fromkeys(rs))

    seq_pos = {i: k for k, i in enumerate(order)}
    for p in pieces:
        t0, t1 = p["t0"], p["t1"]
        p["text"] = words_in(t0, t1)
        if p["seg"] is None:
            voiced = vad_overlap(t0, t1) >= 0.25 or bool(p["text"])
            p["color"] = "Pink" if voiced else "Tan"
            p["note"] = "；".join(delete_reasons(t0, t1)) if voiced else ""
        else:
            sg = segs[p["seg"]]
            notes = []
            if "title" in sg and sg.get("title"):
                notes.append("念出的章节标题(按 --keep-titles 保留)")
            if sg.get("in_kind") == "能量谷" or sg.get("out_kind") == "能量谷":
                notes.append("句中拼接点,听接缝顺不顺")
            if sg.get("tight"):
                notes.append("口吃硬切(两遍之间没停顿)")
            if sg.get("edit"):
                notes.append("复核修改 " + sg["edit"])
            for f in flags:
                if f["outcome"] == "只标记" and t0 <= f["sec"] <= t1:
                    notes.append(f"「{f['word']}」拉长 {f['dur']} 秒,可能吞了口吃或假起头,机器拆不开")
            if seq_pos[p["seg"]] != p["seg"]:
                notes.append(f"机器原本把这段排在第 {p['seg'] + 1} 段(这里按录制顺序摆)")
            p["color"] = "Yellow" if notes else ""
            p["note"] = "；".join(notes)

    # 原片区间 → 帧(相邻片段共用边界,同一取整,首尾相接)
    entries: list[dict[str, Any]] = []
    for k, p in enumerate(pieces):
        for clip, s, e in split_src(bounds, p["t0"], p["t1"]):
            fs, fe = frame_index(s, FPS), frame_index(e, FPS)
            if fe - fs < 1:
                continue
            entries.append(
                {
                    "clip": clip,
                    "s": fs,
                    "e": fe,
                    "color": p["color"],
                    "note": p["note"],
                    "piece": k,
                    "rough": f"{fmt(p['t0'])}–{fmt(p['t1'])}",
                    "text": p["text"][:60],
                }
            )
    clips = sorted(set(e["clip"] for e in entries))
    files = files_in(Path(a.src))
    if not set(clips).issubset(files):
        sys.exit("请核对原片目录和剪辑清单。")
    paths = {c: str(files[c].resolve()) for c in clips}

    plan = {"name": a.name, "fps": FPS, "paths": paths, "pieces": pieces, "entries": entries}
    json.dump(
        plan,
        open(os.path.join(out_dir, "review_plan.json"), "w", encoding="utf-8"),
        ensure_ascii=False,
        indent=1,
    )

    readback_path = os.path.abspath(os.path.join(out_dir, "readback.tsv"))
    log_path = os.path.abspath(os.path.join(out_dir, "build.log"))
    fps_str = f"{FPS:.3f}".rstrip("0").rstrip(".")
    if abs(FPS - 30000 / 1001) < 0.001:
        fps_str = "29.97"
    elif abs(FPS - 60000 / 1001) < 0.001:
        fps_str = "59.94"
    L = []
    L.append("-- 本文件由 resolve_review.py 生成，请保留原始剪辑计划。")
    L.append(f"local NAME = {lua_str(a.name)}")
    L.append(f"local PROJECT = {lua_str('精剪审阅-' + a.name)}")
    L.append(f"local TIMELINE = {lua_str('精剪染色-' + a.name)}")
    L.append(f'local FPS = "{fps_str}"')
    L.append(f"local LOG = {lua_str(log_path)}")
    L.append("local WINDOWS = " + ("true" if WINDOWS else "false"))
    L.append("local PATHS = {")
    for c in clips:
        L.append(f"  [ {lua_str(c)} ] = {lua_str(paths[c])},")
    L.append("}")
    L.append("local E = {")
    for e_row in entries:
        L.append(
            f"  {{c={lua_str(e_row['clip'])}, s={e_row['s']}, e={e_row['e']}, col={lua_str(e_row['color'])}, note={lua_str(e_row['note'])}}},"
        )
    L.append("}")
    L.append(LUA_BUILD)
    build_lua = os.path.join(out_dir, f"精剪染色-{a.name}.lua")
    open(build_lua, "w", encoding="utf-8").write("\n".join(L) + "\n")
    rb = [
        f"local NAME = {lua_str(a.name)}",
        f"local OUT = {lua_str(readback_path)}",
        f"local TIMELINE = {lua_str('精剪染色-' + a.name)}",
        LUA_READBACK,
    ]
    rb_lua = os.path.join(out_dir, f"精剪读回-{a.name}.lua")
    open(rb_lua, "w", encoding="utf-8").write("\n".join(rb) + "\n")

    n = {c: sum(1 for p in pieces if p["color"] == c) for c in ("", "Yellow", "Pink", "Tan")}
    dur = {
        c: sum(p["t1"] - p["t0"] for p in pieces if p["color"] == c)
        for c in ("", "Yellow", "Pink", "Tan")
    }
    print(
        f"时间线 {len(entries)} 个片段(粗剪 {fmt(T)}):保留 {n['']} 段 + 黄 {n['Yellow']} 段 = {fmt(dur[''] + dur['Yellow'])};"
        f"玫红 {n['Pink']} 段 {dur['Pink']:.1f}s;土黄 {n['Tan']} 段 {dur['Tan']:.1f}s"
    )
    print(f"脚本:{build_lua}\n      {rb_lua}")
    print("两个 Lua 文件仅保存在当前审阅目录。")


LUA_BUILD = r"""
-- 免费版没有 io:输出走 printerr(进 ResolveDebug.txt),有 io 时同时写文件
local RUN = tostring(os and os.time and os.time() or "") .. string.sub(tostring({}), -6)
local function emit(kind, s) if printerr then printerr("〔精剪审阅〕" .. kind .. "\t" .. NAME .. "\t" .. RUN .. "\t" .. s) end end
local resolve = resolve or (Resolve and Resolve()) or (bmd and bmd.scriptapp and bmd.scriptapp("Resolve"))
local LOGF = io and io.open(LOG, "w") or nil
local function log(f, ...) local s = string.format(f, ...); print(s); emit("LOG", s); if LOGF then LOGF:write(s, "\n"); LOGF:flush() end end
log("开始:%d 个片段", #E)
if not resolve then log("拿不到达芬奇对象"); return end
-- 不在脚本里新建/切换项目:从菜单跑的脚本调 CreateProject 会和达芬奇互相等死(整个脚本引擎僵住,只能强退)。
-- 审阅者先新建或打开一个项目(建议叫 PROJECT),脚本只在当前项目里建时间线。
local project = resolve:GetProjectManager():GetCurrentProject()
if not project then log("没有打开的项目:先在项目管理器里新建一个(建议叫「%s」)再点脚本", PROJECT); return end
log("项目「%s」", project:GetName())
-- GetSetting 返回的帧率可能是数字 59.94,也可能是字符串,按数值比
local function isFPS(x) return math.abs((tonumber(x) or 0) - tonumber(FPS)) < 0.005 end
if not isFPS(project:GetSetting("timelineFrameRate")) and project:GetTimelineCount() > 0 then
  log("请新建一个空项目或将时间线帧率设为 %s 后再运行", FPS)
  return
end
if not isFPS(project:GetSetting("timelineFrameRate")) then
  project:SetSetting("timelineFrameRate", FPS)
  project:SetSetting("timelinePlaybackFrameRate", FPS)
end
local mp = project:GetMediaPool()
local names = {}
for i = 1, project:GetTimelineCount() do local t = project:GetTimelineByIndex(i); if t then names[t:GetName()] = true end end
local base = TIMELINE; local k = 1
while names[TIMELINE] do k = k + 1; TIMELINE = base .. "-" .. k end
-- 达芬奇返回的列表里除了对象还可能有数字,遍历时只认对象
local function objs(t) local r = {} for _, x in pairs(t or {}) do if type(x) ~= "number" then r[#r + 1] = x end end return r end
local function pathKey(s)
  if not WINDOWS or not s then return s end
  return string.lower((string.gsub(s, "\\", "/")))
end
local byPath = {}
local root = mp:GetRootFolder()
for _, it in ipairs(objs(root and root:GetClipList())) do byPath[pathKey(it:GetClipProperty("File Path"))] = it end
local plist = {}
for c, p in pairs(PATHS) do if not byPath[pathKey(p)] then plist[#plist + 1] = p end end
if #plist > 0 then
  for _, it in ipairs(objs(mp:ImportMedia(plist))) do byPath[pathKey(it:GetClipProperty("File Path"))] = it end
end
local byClip = {}
for c, p in pairs(PATHS) do
  byClip[c] = byPath[pathKey(p)]
  if not byClip[c] then log("导入失败:%s", p); return end
end
local function make(adj, name)
  local tl = mp:CreateEmptyTimeline(name)
  if not tl then log("建不了时间线 %s", name); return nil end
  project:SetCurrentTimeline(tl)
  local infos = {}
  for i, e in ipairs(E) do
    infos[#infos + 1] = {mediaPoolItem = byClip[e.c], startFrame = e.s, endFrame = e.e - adj, trackIndex = 1}
  end
  mp:AppendToTimeline(infos)
  return tl
end
local function items(tl, kind)
  local arr = objs(tl:GetItemListInTrack(kind, 1))
  table.sort(arr, function(x, y) return x:GetStart() < y:GetStart() end)
  return arr
end
local function check(tl)
  local v = items(tl, "video"); local off = 0; local bad = 0
  if #v ~= #E then return false, string.format("片段数 %d,应为 %d", #v, #E) end
  for i, it in ipairs(v) do
    local d = math.floor(it:GetDuration() + 0.5) - (E[i].e - E[i].s)
    if d ~= 0 then bad = bad + 1; off = d end
  end
  if bad == 0 then return true, "时长逐段核对一致" end
  return false, string.format("%d 段时长差 %d 帧", bad, off), off, bad
end
local tl = make(0, TIMELINE)
if tl and not isFPS(tl:GetSetting("timelineFrameRate")) then
  -- 项目里已有别的帧率的东西时改不了项目帧率,试试只给这条时间线单独设
  tl:SetSetting("useCustomSettings", "1"); tl:SetSetting("timelineFrameRate", FPS)
  if not isFPS(tl:GetSetting("timelineFrameRate")) then
    log("时间线帧率是 %s,改不成 %s:换一个空项目再点脚本", tostring(tl:GetSetting("timelineFrameRate")), FPS)
    mp:DeleteTimelines({tl}); return
  end
end
if not tl then return end
local ok, msg, off, bad = check(tl)
log("第一次铺:%s", msg)
if not ok and off and bad == #E then
  -- 这一版达芬奇的 endFrame 含末帧:删掉重铺
  mp:DeleteTimelines({tl})
  tl = make(off, TIMELINE)
  ok, msg = check(tl)
  log("按 endFrame %+d 重铺:%s", -off, msg)
end
if not ok then log("时长对不上,先别审,请检查 build.log"); return end
local v = items(tl, "video"); local au = items(tl, "audio")
local rec = 0; local marks = 0
for i, e in ipairs(E) do
  if e.col ~= "" then
    v[i]:SetClipColor(e.col)
    if #au == #v then au[i]:SetClipColor(e.col) end
    local first = (i == 1) or E[i - 1].note ~= e.note or E[i - 1].col ~= e.col
    if e.note ~= "" and first and e.col ~= "Tan" then
      local label = (e.col == "Pink") and "建议删" or "请听"
      if tl:AddMarker(rec, e.col == "Pink" and "Pink" or "Yellow", label, e.note, 1) then marks = marks + 1 end
    end
  end
  rec = rec + (e.e - e.s)
end
log("完成:%d 个片段,%d 个标记。玫红/土黄 = 建议删,黄 = 保留但请听,无色 = 保留。", #v, marks)
if LOGF then LOGF:close() end
"""

LUA_READBACK = r"""
-- 免费版没有 io:输出走 printerr(进 ResolveDebug.txt),有 io 时同时写文件
local RUN = tostring(os and os.time and os.time() or "") .. string.sub(tostring({}), -6)
local function emit(kind, s) if printerr then printerr("〔精剪审阅〕" .. kind .. "\t" .. NAME .. "\t" .. RUN .. "\t" .. s) end end
local resolve = resolve or (Resolve and Resolve()) or (bmd and bmd.scriptapp and bmd.scriptapp("Resolve"))
local function say(s) print(s); emit("RBLOG", s) end
emit("RBLOG", "开始读回")
if not resolve then say("无法读取达芬奇项目"); return end
local project = resolve:GetProjectManager():GetCurrentProject()
if not project then say("请先打开标色审阅的项目"); return end
local tl = project:GetCurrentTimeline()
if not tl then say("没有打开的时间线"); return end
if string.sub(tl:GetName(), 1, #TIMELINE) ~= TIMELINE then say("当前时间线是「" .. tl:GetName() .. "」,不是「" .. TIMELINE .. "」;先切到审阅的那条再读回") ; return end
local fh = io and io.open(OUT, "w") or nil
local f = {write = function(self, s) emit("RB", (string.gsub(s, "\n$", ""))); if fh then fh:write(s) end end,
           close = function(self) if fh then fh:close() end end}
f:write("idx\tcolor\tpath\tleft_offset\tsrc_start\tduration\tstart\tend\n")
local n = 0
for track = 1, tl:GetTrackCount("video") do
  local arr = {}
  for _, it in pairs(tl:GetItemListInTrack("video", track) or {}) do if type(it) ~= "number" then arr[#arr + 1] = it end end
  table.sort(arr, function(x, y) return x:GetStart() < y:GetStart() end)
  for _, it in ipairs(arr) do
    local mpi = it:GetMediaPoolItem()
    local path = mpi and mpi:GetClipProperty("File Path") or ""
    local okS, ss = pcall(function() return it:GetSourceStartFrame() end)
    n = n + 1
    local r = function(x) return math.floor((x or 0) + 0.5) end
    f:write(string.format("%d\t%s\t%s\t%s\t%s\t%d\t%d\t%d\n", n, it:GetClipColor() or "", path,
      tostring(r(it:GetLeftOffset())), okS and ss and tostring(r(ss)) or "", r(it:GetDuration()), r(it:GetStart()), r(it:GetEnd())))
  end
end
f:close()
emit("RBEND", tostring(n))
say(string.format("读回 %d 个片段", n))
"""


# ---------------------------------------------------------------- readback
def readback(a):
    W = a.work
    out = Path(a.out) if a.out else Path(W) / "segments.reviewed.json"
    if out.suffix.lower() != ".json" or out.exists() or out.is_symlink():
        sys.exit("请用 --out 指定一个新的 .json 文件，保留原片和上一次读回结果。")
    if not out.parent.is_dir():
        sys.exit("新清单的上级目录不存在，请换一个输出位置。")
    d = os.path.join(W, "达芬奇审阅")
    plan = json.load(open(os.path.join(d, "review_plan.json"), encoding="utf-8"))
    FPS = plan["fps"]
    name_of = {os.path.normcase(os.path.realpath(v)): k for k, v in plan["paths"].items()}
    tsv = os.path.join(d, "readback.tsv")
    run = recent_log(plan["name"], {"RB", "RBEND", "RBLOG"})
    if run:
        got = run.get("RB", [])
        if not got or run.get("RBEND") != [str(len(got) - 1)]:
            detail = run.get("RBLOG", ["缺少片段结束标记"])[-1]
            sys.exit(f"最近一次读回不完整。{detail}。请确认时间线并重新运行精剪读回。")
    elif os.path.isfile(tsv):
        got = Path(tsv).read_text(encoding="utf-8-sig").splitlines()
    else:
        errs = resolve_log_errors(plan["name"], "精剪读回")
        sys.exit(errs[-1] if errs else f"请在达芬奇中运行「精剪读回-{plan['name']}」。")
    if not got or got[0] != "idx\tcolor\tpath\tleft_offset\tsrc_start\tduration\tstart\tend":
        sys.exit("读回表头不完整，请重新读回。")
    rows = []
    for line in got[1:]:
        if len(line.split("\t")) != 8:
            sys.exit("读回记录不完整，请重新读回。")
        idx, color, path, lo, ss, dur, st, en = line.split("\t")
        clip = name_of.get(os.path.normcase(os.path.realpath(path)))
        if clip is None:
            sys.exit("审阅时间线含计划以外的素材，请检查项目和素材路径。")
        rows.append(
            {
                "color": color,
                "clip": clip,
                "lo": int(float(lo)) if lo not in ("", "nil") else None,
                "ss": int(float(ss)) if ss not in ("", "nil") else None,
                "dur": int(dur),
                "start": int(st),
            }
        )
    # 片段的原片入点:读回里有两个字段,拿没动过的片段和计划对一下,看哪个字段对得上
    E = plan["entries"]
    key = "lo"
    if len(rows) == len(E):
        hits = {k: sum(1 for r, e in zip(rows, E) if r[k] == e["s"]) for k in ("lo", "ss")}
        key = max(hits, key=hits.__getitem__)
    for r in rows:
        r["s"] = r[key] if r[key] is not None else r["lo"]
        r["e"] = r["s"] + r["dur"]
    keep = [r for r in rows if r["color"] not in DELETE_COLORS]
    if not keep:
        sys.exit("没有保留的片段，请检查审阅颜色。")
    segs: list[dict[str, Any]] = []
    t = 0.0
    for r in keep:
        s, e = r["s"] / FPS, r["e"] / FPS
        if segs and segs[-1]["src"][-1][0] == r["clip"] and abs(segs[-1]["src"][-1][2] - s) < 0.5 / FPS:
            c, s0, _ = segs[-1]["src"][-1]
            segs[-1]["src"][-1] = (c, s0, e)
        else:
            segs.append({"src": [(r["clip"], s, e)], "text": ""})
    for sg in segs:
        n = sum(e - s for _, s, e in sg["src"])
        sg["v3_in"] = round(t, 3)
        t += n
        sg["v3_out"] = round(t, 3)
        sg["src"] = [(c, round(s, 4), round(e, 4)) for c, s, e in sg["src"]]
    suffix = f"-{out.stem}" if a.out else ""
    report = Path(d) / f"审阅改动{suffix}.md"
    if report.exists() or report.is_symlink():
        sys.exit("审阅报告已经存在，请用 --out 指定新的清单文件名。")
    with out.open("x", encoding="utf-8") as stream:
        json.dump(segs, stream, ensure_ascii=False, indent=1)

    # 审阅者改了机器哪些决定:按原片帧逐帧对比「计划保留」和「审完保留」
    def frames(items, pred):
        S: dict[str, set[int]] = {}
        for x in items:
            if pred(x):
                S.setdefault(x["clip"], set()).update(range(x["s"], x["e"]))
        return S

    plan_all = frames(E, lambda e: True)
    rev_keep = frames(rows, lambda r: r["color"] not in DELETE_COLORS)
    by_piece: OrderedDict[int, dict[str, Any]] = OrderedDict()
    for e in E:
        fr = set(range(e["s"], e["e"]))
        now = fr & rev_keep.get(e["clip"], set())
        g = by_piece.setdefault(e["piece"], {"e": e, "n": 0, "lost": 0, "gained": 0})
        g["n"] += len(fr)
        if e["color"] in DELETE_COLORS:
            g["gained"] += len(now)
        else:
            g["lost"] += len(fr) - len(now)
    changes = []
    for g in by_piece.values():
        e = g["e"]
        if g["lost"] >= 3:
            changes.append(("删了机器想留的", e, g["lost"], g["n"]))
        if g["gained"] >= 3:
            changes.append(("留下了机器建议删的", e, g["gained"], g["n"]))
    extra = sum(len(v - plan_all.get(c, set())) for c, v in rev_keep.items())
    M = [
        f"# 达芬奇审阅改动 · {plan['name']}",
        "",
        f"读回 {len(rows)} 个片段,保留 {len(keep)} 个 → 成片 {fmt(t)}(机器计划 "
        f"{fmt(sum(e['e'] - e['s'] for e in E if e['color'] not in DELETE_COLORS) / FPS)})。"
        f"渲染:`render_segments.py {os.path.basename(out)} <相机原片目录> <临时目录> <成片.mp4>`。",
        "",
    ]
    if not changes and not extra:
        M.append("审阅者没改机器的决定。")
    for kind, e, nf, total in changes:
        how = "整段" if nf >= total - 1 else f"{nf / FPS:.2f} 秒"
        M.append(
            f"- **{kind}**({how})· 粗剪 {e['rough']} · {e['color'] or '无色'}「{e['text']}」{('· 机器理由:' + e['note']) if e['note'] else ''}"
        )
    if extra:
        M.append(
            f"- 另有 {extra / FPS:.2f} 秒是粗剪里没有、审阅者从相机原片拉出来的(片段边拖过了粗剪删掉的长静音)。"
        )
    report.open("x", encoding="utf-8").write("\n".join(M) + "\n")
    print(
        f"保留 {len(keep)}/{len(rows)} 个片段 → {out}(成片 {fmt(t)});审阅者改动 {len(changes)} 处"
        + (f",另从原片多拉 {extra / FPS:.2f} 秒" if extra else "")
        + f",见 {report}"
    )


def show_log(a):
    d = os.path.join(a.work, "达芬奇审阅")
    name = json.load(open(os.path.join(d, "review_plan.json"), encoding="utf-8"))["name"]
    got = recent_log(name, {"LOG"}).get("LOG", [])
    errs = ["脚本报错:" + e for e in resolve_log_errors(name, "精剪染色")]
    if not got and not errs:
        sys.exit(
            f"达芬奇日志里没找到「精剪染色-{name}」的输出:脚本还没跑,或者还没跑完(看 {RESOLVE_LOG} 末尾)"
        )
    open(os.path.join(d, "build.log"), "w", encoding="utf-8").write("\n".join(got + errs) + "\n")
    print("\n".join(got + errs))
    if errs:
        sys.exit(1)


ap = argparse.ArgumentParser()
sub = ap.add_subparsers(dest="cmd", required=True)
b = sub.add_parser("build")
b.add_argument("--work", required=True)
b.add_argument("--bounds", required=True)
b.add_argument("--src", required=True)
b.add_argument("--name", required=True)
b.add_argument("--fps", type=float, default=None)
r = sub.add_parser("readback")
r.add_argument("--work", required=True)
r.add_argument("--out", default=None)
g = sub.add_parser("log")
g.add_argument("--work", required=True)
a = ap.parse_args()
{"build": build, "readback": readback, "log": show_log}[a.cmd](a)
