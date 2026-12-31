#!/usr/bin/env python3
"""精剪挑条:在粗剪时间轴上,按「重录的句子取最靠后、最完整的一遍;只重录了后半句就拼接」的规则,
从词级转写里重建最终口播,输出剪辑段(粗剪时间 + 原片时间)以及供复核的挑条记录。

用法: pick_takes.py <asr_words.json> <vad_fine.json> <wav16k> <clip_bounds.json> <out_dir> [--script 口播稿.md] [--alias 别名.json]
      clip_bounds.json 来自粗剪 build_cuts.py(粗剪时间轴 ↔ 原片时间);输出 segments.json(粗剪时间 + 原片时间)、decisions.json、intra_splits.json

核心算法(「后说的覆盖先说的」):
  1. 把转写按停顿切成「条」(词间停顿 ≥ split_gap);条内如果出现「说到一半从头再来」(同一 3 字组合在 40 字内重现),
     且重现点附近有人声检测到的停顿,就在那个停顿处再切一刀(允许切在 whisper 的一个"词"中间)。
  2. 维护一份「当前定稿」词序列。每来一条,在定稿尾部窗口里找锚点:
     - 句首锚点(定稿里某条的开头):开头允许各自有 ≤6 字的不同措辞,但要有 ≥8 字对得上、且大体沿对角线对齐;
     - 句中锚点(只重录后半句):新条开头必须严丝合缝接在定稿某处。
     找到锚点 → 定稿从锚点起丢掉换成这条(整句重录 / 后半句重录 / 重录后接着讲 / 放弃重来 都自然覆盖);
     若新条只是把某条的开头重说了一遍就停下(没有往后讲),则只换开头、保留后面。找不到锚点就追加。
  3. 讲者念出来的章节标题单独保护;说到一半放弃的短句、带「嗯/呃」收尾的弃句、两字以内的碎片直接丢弃。
  4. 定稿 → 连续段;进出点优先落在人声检测的停顿上并外扩留白,句中拼接点在 ±0.1 秒内找能量最低处;
     段内超过 1 秒的停顿也切开,统一收成标准气口。
"""

import argparse
import difflib
import json
import re
import sys
import wave
from collections import OrderedDict
from typing import Any

import numpy as np

from timeline import remap

ap = argparse.ArgumentParser()
ap.add_argument("asr")
ap.add_argument("vad")
ap.add_argument("wav")
ap.add_argument("bounds")
ap.add_argument("out")
ap.add_argument("--pre", type=float, default=0.05)
ap.add_argument("--post", type=float, default=0.05)
ap.add_argument("--long-gap", type=float, default=0.0)
ap.add_argument("--split-gap", type=float, default=0.5)
ap.add_argument("--max-inner-gap", type=float, default=1.0, help="段内停顿超过此值就切开重收气口")
ap.add_argument("--window", type=int, default=120)
ap.add_argument("--min-dcov", type=float, default=0.4)
ap.add_argument("--script", default=None, help="口播稿 markdown(可选):用于章节标题保护与短碎片过滤")
ap.add_argument(
    "--alias", default=None, help="专名别名表 JSON:[[正则, 规范名], ...],把 whisper 听错的专名归一"
)
ap.add_argument(
    "--keep-titles", action="store_true", help="保留讲者念出的章节标题(默认丢弃;标题仍作锚点窗口边界)"
)
a = ap.parse_args()

# ---------- 文本归一 ----------
ALIAS = [(r"(?i)deep\s*seek", "DEEPSEEK"), (r"(?i)mac", "MAC")]
if a.alias:
    ALIAS = [(pat, rep_) for pat, rep_ in json.load(open(a.alias, encoding="utf-8-sig"))] + ALIAS


def norm(t):
    t = t.strip()
    for pat, rep in ALIAS:
        t = re.sub(pat, rep, t)
    t = re.sub(r'[\s，。？！、,.?!:：;；"“”‘’()（）\-—…·%]', "", t)
    return t.lower()


FILLER = re.compile(r"(嗯|呃|啊|那个|这个)$")

# ---------- 读转写 / VAD / 音频 ----------
segs = json.load(open(a.asr, encoding="utf-8-sig"))
vad = json.load(open(a.vad, encoding="utf-8-sig"))
vfine = vad["fine"]
with wave.open(a.wav, "rb") as wav:
    SR = wav.getframerate()
    pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
FRAME = 0.02
nfr = int(len(pcm) / SR / FRAME)
rms = np.array(
    [
        np.sqrt(np.mean(pcm[int(i * FRAME * SR) : int((i + 1) * FRAME * SR)] ** 2) + 1e-12)
        for i in range(nfr)
    ]
)


def energy_min(t0, t1):
    i0, i1 = max(0, int(t0 / FRAME)), min(nfr - 1, int(t1 / FRAME))
    if i1 <= i0:
        return (t0 + t1) / 2
    k = i0 + int(np.argmin(rms[i0 : i1 + 1]))
    return (k + 0.5) * FRAME


raw = []
for si, sg in enumerate(segs):
    for w in sg["words"]:
        if w["s"] is None or w["e"] is None:
            continue
        raw.append(
            {"w": w["w"], "s": float(w["s"]), "e": float(w["e"]), "p": w.get("p") or 0.0, "seg": si}
        )
# 合并被 whisper 拆碎的拉丁 token(" Py"+"thon" → " Python")
words: list[dict[str, Any]] = []
for w in raw:
    if (
        words
        and re.fullmatch(r"[A-Za-z0-9\-]+", w["w"])
        and re.search(r"[A-Za-z0-9]$", words[-1]["w"])
        and words[-1]["seg"] == w["seg"]
        and w["s"] - words[-1]["e"] < 0.3
    ):
        words[-1]["w"] += w["w"]
        words[-1]["e"] = w["e"]
        words[-1]["p"] = min(words[-1]["p"], w["p"])
    else:
        words.append(dict(w))
for i in range(1, len(words)):
    if words[i]["s"] < words[i - 1]["e"] - 0.05:
        words[i]["s"] = words[i - 1]["e"]
    if words[i]["e"] < words[i]["s"]:
        words[i]["e"] = words[i]["s"] + 0.05
for w in words:
    w["n"] = norm(w["w"])

vstarts = [s for s, e in vfine]
vends = [e for s, e in vfine]


def vad_boundaries_in(t0, t1):
    return sorted(b for b in vends + vstarts if t0 <= b <= t1)


# ---------- 口播稿:章节标题 + 全文 ----------
md = open(a.script, encoding="utf-8-sig").read() if a.script else ""
if md.startswith("---"):
    parts_ = md.split("---", 2)
    md = parts_[2] if len(parts_) == 3 else md
script_sents = []
chapter_first = []
titles = []
pending_head = False
for line in md.splitlines():
    line = line.strip()
    if not line:
        continue
    if line.startswith("## "):
        t = re.sub(r"^\d+", "", norm(line[3:]))
        if len(t) >= 4 and t not in ("结尾",):
            titles.append(t)
        pending_head = True
        continue
    if line.startswith("### "):
        continue
    if line[0] in "#[|->":
        continue
    for s in re.split(r"(?<=[。？！])", line):
        s = norm(s)
        if len(s) >= 3:
            script_sents.append(s)
            if pending_head:
                chapter_first.append(s)
                pending_head = False
script_all = "".join(script_sents)


def title_match(txt):
    for t in titles:
        if difflib.SequenceMatcher(None, t, txt, autojunk=False).ratio() >= 0.8:
            return t
    return None


# ---------- 切条 ----------
units: list[list[dict[str, Any]]] = []
cur: list[dict[str, Any]] = []
for w in words:
    if cur and (w["s"] - cur[-1]["e"] >= a.split_gap):
        units.append(cur)
        cur = []
    cur.append(w)
if cur:
    units.append(cur)


def unit_text(u):
    return "".join(w["n"] for w in u)


def char_to_word(u):
    m = []
    for k, w in enumerate(u):
        m.extend([k] * len(w["n"]))
    return m


split_log: list[tuple[str, str, float, str]] = []


def _sim(x, y):
    return difflib.SequenceMatcher(None, x, y, autojunk=False).ratio()


def split_word_at(w, k, t):
    """把 whisper 词 w 在第 k 个归一字 / 时间 t 处拆成两个伪词"""
    w1 = dict(w)
    w2 = dict(w)
    n1 = w["n"][:k]
    # 原文按归一字比例切
    cut = max(1, min(len(w["w"]) - 1, round(len(w["w"]) * k / max(1, len(w["n"])))))
    w1["w"] = w["w"][:cut]
    w1["n"] = n1
    w1["e"] = t
    w2["w"] = w["w"][cut:]
    w2["n"] = w["n"][k:]
    w2["s"] = t
    return w1, w2


def intra_split(u):
    """条内「说到一半从头再来」:某 3 字组合在 40 字内重现,且重现后的内容和第一次说的真的相像(相似度 ≥ 0.6)。
    切点:优先落在 VAD 停顿上(按停顿时间重选切点词);没有停顿但重复跨度 ≥ 6 字时允许"紧切"(能量谷),并向前找真正的重来起点。"""
    out = []
    i = 0
    txt = unit_text(u)
    while i + 3 <= len(txt):
        g = txt[i : i + 3]
        j = txt.find(g, i + 3)
        if j < 0 or j > i + 40 or len(txt) - j < 5 or _sim(txt[i:j], txt[j : j + (j - i)]) < 0.6:
            i += 1
            continue
        cmap = char_to_word(u)
        span = j - i
        # 先看有没有 VAD 停顿在重现点附近
        wj = cmap[j]
        w = u[wj]
        k = j - cmap.index(wj)
        est = (
            (u[wj - 1]["e"] + w["s"]) / 2
            if k == 0 and wj > 0
            else w["s"] + (w["e"] - w["s"]) * (k / max(1, len(w["n"])))
        )
        bs = vad_boundaries_in(est - 0.3, est + 0.3)
        done = False
        if bs:
            b = min(bs, key=lambda x: abs(x - est))
            # 按停顿时间决定切点词:停顿之后开口的第一个词
            wj2 = next(
                (m for m in range(max(1, wj - 2), min(len(u), wj + 3)) if u[m]["e"] > b + 0.05), None
            )
            if wj2 is not None and wj2 >= 1:
                if u[wj2]["s"] >= b - 0.15 or len(u[wj2]["n"]) <= 1:
                    head, tail = u[:wj2], u[wj2:]
                    how = "词界"
                    done = True
                    tail[0] = dict(tail[0], s=max(tail[0]["s"], b))
                    head[-1] = dict(head[-1], e=min(head[-1]["e"], b))
                else:
                    kk = max(
                        1,
                        min(
                            len(u[wj2]["n"]) - 1,
                            round(
                                len(u[wj2]["n"])
                                * (b - u[wj2]["s"])
                                / max(0.01, u[wj2]["e"] - u[wj2]["s"])
                            ),
                        ),
                    )
                    w1, w2 = split_word_at(u[wj2], kk, b)
                    head, tail = u[:wj2] + [w1], [w2] + u[wj2 + 1 :]
                    how = "词中"
                    done = True
            if done:
                head[-1]["split_t"] = b
                tail[0]["split_t"] = b
        if not done and k == 0 and wj > 0 and (w["s"] - u[wj - 1]["e"]) >= 0.25:
            head, tail = u[:wj], u[wj:]
            how = "词界"
            done = True
        if not done and span >= 6 and _sim(txt[i:j], txt[j : j + (j - i)]) >= 0.7:
            # 紧切:向前找真正的重来起点(第二遍开头前面的 1-4 字若与第一遍开头前面的字相似,取最像的那个前移量)
            jj = j
            best_sim = 0.0
            for back in range(1, 5):
                j2 = j - back
                i2 = max(0, i - back)
                if j2 <= i + 2 or i2 >= i:
                    break
                sm_ = _sim(txt[i2:i], txt[j2:j])
                if sm_ >= 0.5 and sm_ > best_sim:
                    jj = j2
                    best_sim = sm_
            wj = cmap[jj]
            w = u[wj]
            k = jj - cmap.index(wj)
            if k == 0 and wj > 0:
                head, tail = u[:wj], u[wj:]
                junc = (u[wj - 1]["e"] + w["s"]) / 2
                near_b = vad_boundaries_in(junc - 0.35, junc + 0.35)
                t_cut = (
                    min(near_b, key=lambda x: abs(x - junc))
                    if near_b
                    else energy_min(u[wj - 1]["e"] - 0.2, w["s"] + 0.2)
                )
                head[-1] = dict(head[-1], e=min(head[-1]["e"], t_cut))
                tail[0] = dict(tail[0], s=max(tail[0]["s"], t_cut))
            elif k > 0:
                est = w["s"] + (w["e"] - w["s"]) * (k / max(1, len(w["n"])))
                t_cut = energy_min(est - 0.1, est + 0.1)
                w1, w2 = split_word_at(w, k, t_cut)
                head, tail = u[:wj] + [w1], [w2] + u[wj + 1 :]
            else:
                i += 1
                continue
            how = "紧切"
            done = True
            for w_ in tail:
                w_["tight"] = True
            head[-1]["fix_e"] = t_cut
            tail[0]["fix_s"] = t_cut
        if not done:
            i += 1
            continue
        if not head or not tail:
            i += 1
            continue
        for w_ in tail:
            w_["split_tail"] = True
        out.append(head)
        split_log.append((unit_text(head)[-14:], unit_text(tail)[:12], round(tail[0]["s"], 2), how))
        u = tail
        txt = unit_text(u)
        i = 0
    out.append(u)
    return [x for x in out if x]


units2 = []
for u in units:
    units2.extend(intra_split(u))
units = units2
# 重新编号词序(伪词插入后)
words = [w for u in units for w in u]
for i, w in enumerate(words):
    w["i"] = i
for ui, u in enumerate(units):
    for w in u:
        w["unit"] = ui


def in_vad(t):
    return any(s - 0.25 <= t <= e + 0.25 for s, e in vfine)


def is_noise(u):
    txt = unit_text(u)
    if not txt:
        return "空"
    if re.search(r"(.{1,4})(\1){4,}", txt) or (len(txt) > 12 and len(set(txt)) / len(txt) < 0.2):
        return "重复幻听"
    if not any(in_vad((w["s"] + w["e"]) / 2) for w in u):
        return "VAD无人声"
    ps = [w["p"] for w in u if w["p"]]
    if ps and sum(ps) / len(ps) < 0.35 and len(txt) <= 6:
        return "低置信短条"
    return None


def char_overlap(A, B):
    sa = set(A)
    return sum(1 for ch in sa if ch in B) / max(1, len(sa))


# ---------- 定稿重建 ----------
draft: list[dict[str, Any]] = []
decisions: list[dict[str, Any]] = []


def fmt(t):
    m = int(t // 60)
    s = t - m * 60
    return f"{m:02d}:{s:05.2f}"


def align(d, u, tol_a, tol_b, slack=6):
    """d,u 归一文本。返回 (matched, dcov, ucov, first_a, first_b, last_a_end, last_b_end) 或 None"""
    sm = difflib.SequenceMatcher(None, d, u, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size >= 2]
    if not blocks:
        return None
    first = blocks[0]
    if first.a > tol_a or first.b > tol_b:
        return None
    shift = first.a - first.b
    good = [b for b in blocks if abs((b.a - b.b) - shift) <= slack]
    matched = sum(b.size for b in good)
    if matched == 0:
        return None
    last = good[-1]
    return (
        matched,
        matched / len(d),
        matched / len(u),
        first.a,
        first.b,
        last.a + last.size,
        last.b + last.size,
    )


def find_anchor(win_words, utext):
    dtext = "".join(w["n"] for w in win_words)
    cpos = char_to_word(win_words)
    L = len(utext)
    cands = {}  # char pos → kind
    # 句首锚点
    for k, w in enumerate(win_words):
        if k == 0 or w["unit"] != win_words[k - 1]["unit"]:
            c = cpos.index(k) if k in cpos else None
            if c is not None:
                cands[c] = "unit"
    # 句中锚点(3 字组合定位,要求严丝合缝)
    for i in range(0, min(3, L - 2)):
        g = utext[i : i + 3]
        start = 0
        while True:
            j = dtext.find(g, start)
            if j < 0:
                break
            c = j - i
            if c >= 0 and c not in cands:
                cands[c] = "ngram"
            start = j + 1
    acc = []
    near = None
    for c, kind in sorted(cands.items()):
        d = dtext[c:]
        if len(d) < 2:
            continue
        if kind == "unit":
            r = align(d, utext, 6, 6)
            if not r:
                continue
            matched, dcov, ucov, fa, fb, la, lb = r
            if fa >= 3 and fb < 2:
                # 新条从这条中间某处接上,不是重说句首 → 按句中锚点处理
                c = c + fa
                d = dtext[c:]
                kind = "ngram"
                r = align(d, utext, 0, 2)
                if not r:
                    continue
                matched, dcov, ucov, fa, fb, la, lb = r
                ok = matched >= 5 and dcov >= a.min_dcov
            else:
                ok = (matched >= 8 and (dcov >= a.min_dcov or ucov >= 0.7)) or (
                    matched >= 5 and dcov >= a.min_dcov and fa <= 2 and fb <= 2
                )
        else:
            r = align(d, utext, 0, 2)
            if not r:
                continue
            matched, dcov, ucov, fa, fb, la, lb = r
            ok = matched >= 5 and dcov >= a.min_dcov
        # 短条精确重说 / 尾部口吃(定稿尾巴被新条开头整个重说一遍)
        if (
            not ok
            and matched >= 3
            and fa == 0
            and fb <= 1
            and ((ucov >= 0.95 and dcov >= 0.45) or dcov >= 0.9)
        ):
            ok = True
        tail_after = len(d) - la
        u_cont = L - lb
        if c >= len(cpos):
            continue
        rec = dict(
            c=c,
            kind=kind,
            matched=matched,
            dcov=round(dcov, 2),
            ucov=round(ucov, 2),
            tail_after=tail_after,
            u_cont=u_cont,
            la=la,
            word=cpos[c],
        )
        if ok:
            acc.append(rec)
        elif near is None or matched > near["matched"]:
            near = rec
    if acc:
        return min(acc, key=lambda x: x["c"]), None
    return None, near


for ui, u in enumerate(units):
    utext = unit_text(u)
    rec: OrderedDict[str, Any] = OrderedDict(
        unit=ui,
        t=fmt(u[0]["s"]),
        t_end=fmt(u[-1]["e"]),
        text="".join(w["w"] for w in u).strip(),
        n=len(utext),
    )
    noise = is_noise(u)
    if noise:
        rec["action"] = f"丢弃({noise})"
        decisions.append(rec)
        continue
    tm = title_match(utext)
    if tm:
        if draft and draft[-1].get("title") == tm:
            k = len(draft)
            while k > 0 and draft[k - 1].get("title") == tm:
                k -= 1
            draft = draft[:k]
        for w in u:
            w["title"] = tm
        draft = draft + list(u)
        rec["action"] = "保留(章节标题)" if a.keep_titles else "标题(默认丢弃,--keep-titles 可留)"
        decisions.append(rec)
        continue
    if (len(utext) <= 2 or (script_all and len(utext) <= 4 and utext not in script_all)) and not u[
        0
    ].get("split_tail"):
        rec["action"] = "丢弃(碎片)"
        decisions.append(rec)
        continue
    if len(utext) <= 12 and FILLER.search(utext):
        rec["action"] = "丢弃(弃句·语气词收尾)"
        decisions.append(rec)
        continue
    superseded = False
    if len(utext) <= 12:
        for nx in units[ui + 1 : ui + 3]:
            nxt = unit_text(nx)
            if nx[0]["s"] - u[-1]["e"] > 4.0:
                break
            if len(nxt) <= 2 or (script_all and len(nxt) <= 4 and nxt not in script_all):
                continue  # 跳过碎片
            if len(nxt) >= len(utext) and char_overlap(utext, nxt) >= 0.6 and not title_match(nxt):
                rec["action"] = "丢弃(弃句·下一条重说)"
                rec["next"] = "".join(w["w"] for w in nx).strip()[:30]
                superseded = True
            break
    if superseded:
        decisions.append(rec)
        continue
    # 窗口:最后一个受保护标题之后的尾部 window 字
    barrier = 0
    for k in range(len(draft) - 1, -1, -1):
        if draft[k].get("title"):
            barrier = k + 1
            break
    win_words = []
    n = 0
    for w in reversed(draft[barrier:]):
        win_words.append(w)
        n += len(w["n"])
        if n >= a.window:
            break
    win_words.reverse()
    anchor, near = find_anchor(win_words, utext) if win_words else (None, None)
    if anchor:
        k = anchor["word"]
        keep_upto = len(draft) - len(win_words) + k
        keep_tail = anchor["kind"] == "unit" and anchor["tail_after"] >= 6 and anchor["u_cont"] <= 2
        if keep_tail:
            cpos = char_to_word(win_words)
            la_abs = anchor["c"] + anchor["la"]  # 匹配结束处在窗口里的字位
            if la_abs >= len(cpos):
                la_word = len(win_words)
            else:
                la_word = cpos[la_abs]
                # 匹配结束落在词中间时,从下一个词开始保留
                if la_abs > 0 and cpos[la_abs - 1] == la_word:
                    la_word += 1
            tail_words = win_words[la_word:]
            dropped = draft[keep_upto : len(draft) - len(tail_words)]
            draft = draft[:keep_upto] + list(u) + tail_words
            rec["action"] = "换句首"
        else:
            dropped = draft[keep_upto:]
            draft = draft[:keep_upto] + list(u)
            rec["action"] = "覆盖"
        rec["replaces"] = "".join(w["w"] for w in dropped).strip()
        rec["replaced_units"] = sorted(set(w["unit"] for w in dropped))
        rec["kind"] = anchor["kind"]
        rec["dcov"] = anchor["dcov"]
        rec["ucov"] = anchor["ucov"]
        rec["tail_after"] = anchor["tail_after"]
    else:
        draft = draft + list(u)
        rec["action"] = "追加"
        if near:
            rec["near_miss"] = {k: near[k] for k in ("kind", "matched", "dcov", "ucov", "tail_after")}
    decisions.append(rec)


# ---------- 定稿 → 连续段 ----------
def vad_gap_between(t0, t1):
    """[t0,t1] 之间 VAD 看到的最长无人声空档"""
    best = 0.0
    prev_end = None
    for s_, e_ in vfine:
        if e_ < t0 or s_ > t1:
            continue
        if prev_end is not None:
            best = max(best, s_ - prev_end)
        prev_end = e_
    return best


if not draft:
    with open(f"{a.out}/decisions.json", "w", encoding="utf-8") as f:
        json.dump(decisions, f, ensure_ascii=False, indent=1)
    sys.exit("未识别出可保留的口播，已保留原片及粗剪。请检查音轨和 decisions.json。")
runs = []
cur = [draft[0]]
for w in draft[1:]:
    consecutive = w["i"] == cur[-1]["i"] + 1
    long_pause = (w["s"] - cur[-1]["e"]) >= a.max_inner_gap and vad_gap_between(
        cur[-1]["s"], w["e"]
    ) >= 0.6
    title_edge = w.get("title") != cur[-1].get("title")  # 标题词与正文词不进同一段,便于默认丢弃标题
    if consecutive and not long_pause and not title_edge:
        cur.append(w)
    else:
        runs.append(cur)
        cur = [w]
runs.append(cur)


def is_chapter_start(run):
    if run[0].get("title"):
        return True
    txt = "".join(w["n"] for w in run)[:24]
    return any(
        difflib.SequenceMatcher(None, h[:24], txt, autojunk=False).ratio() >= 0.6 for h in chapter_first
    )


segments: list[dict[str, Any]] = []
dropped_titles = []
for r in runs:
    if r[0].get("title") and not a.keep_titles:
        dropped_titles.append("".join(w["w"] for w in r).strip())
        continue
    first, last = r[0], r[-1]
    prev_w = words[first["i"] - 1] if first["i"] > 0 else None
    next_w = words[last["i"] + 1] if last["i"] + 1 < len(words) else None
    pre = a.pre + (a.long_gap if is_chapter_start(r) else 0.0)
    # 进点:找 first 词附近的 VAD 段起点
    lo_bound = first["s"] - 0.6
    if first.get("split_t") is not None:
        lo_bound = max(lo_bound, first["split_t"] - 0.05)
    vs_c = [s for s in vstarts if lo_bound <= s <= max(first["s"] + 0.05, first["e"] - 0.05)]
    if first.get("fix_s") is not None:
        in_t = first["fix_s"]
        in_kind = "紧切"
    elif vs_c and (prev_w is None or prev_w["e"] <= max(vs_c) + 0.1):
        vs = min(vs_c, key=lambda x: abs(x - first["s"]))
        lo = max([e for e in vends if e <= vs - 0.01] or [0.0])
        in_t = max(vs - pre, lo + 0.02, 0.0)
        in_kind = "VAD"
    else:
        lo = max((prev_w["e"] if prev_w else first["s"]) - 0.05, first["s"] - 0.3)
        in_t = energy_min(max(0.0, lo), first["s"] + 0.08)
        in_kind = "能量谷"
    # 出点:找 last 词附近的 VAD 段终点
    hi_bound = last["e"] + 0.6
    if last.get("split_t") is not None:
        hi_bound = min(hi_bound, last["split_t"] + 0.05)
    ve_c = [e for e in vends if min(last["s"] + 0.05, last["e"] - 0.05) <= e <= hi_bound]
    if last.get("fix_e") is not None:
        out_t = last["fix_e"]
        out_kind = "紧切"
    elif ve_c and (next_w is None or next_w["s"] >= min(ve_c) - 0.1):
        ve = min(ve_c, key=lambda x: abs(x - last["e"]))
        hi = min([s for s in vstarts if s >= ve + 0.01] or [1e9])
        out_t = min(ve + a.post, hi - 0.02)
        out_kind = "VAD"
    else:
        hi = min((next_w["s"] if next_w else last["e"]) + 0.05, last["e"] + 0.3)
        out_t = energy_min(last["e"] - 0.08, hi)
        out_kind = "能量谷"
    if out_t <= in_t + 0.05:
        out_t = max(last["e"], in_t + 0.1)
    if segments and first["i"] == segments[-1]["wi"][1] + 1 and in_t < segments[-1]["out"]:
        mid = (segments[-1]["out"] + in_t) / 2
        segments[-1]["out"] = round(mid, 3)
        in_t = mid
    segments.append(
        {
            "in": round(in_t, 3),
            "out": round(out_t, 3),
            "in_kind": in_kind,
            "out_kind": out_kind,
            "tight": bool(first.get("fix_s") is not None or last.get("fix_e") is not None),
            "wi": [first["i"], last["i"]],
            "text": "".join(w["w"] for w in r).strip(),
            "units": sorted(set(w["unit"] for w in r)),
            "chapter_start": is_chapter_start(r),
            "title": first.get("title"),
        }
    )

# ---------- 映射回原片 ----------
bounds = json.load(open(a.bounds, encoding="utf-8-sig"))
if not segments:
    sys.exit("只有章节标题，没有可用正文。需要保留标题时加 --keep-titles。")
remap(segments, bounds)

json.dump(segments, open(f"{a.out}/segments.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
json.dump(
    decisions, open(f"{a.out}/decisions.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1
)
json.dump(
    split_log, open(f"{a.out}/intra_splits.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1
)

cnt: dict[str, int] = {}
for d in decisions:
    cnt[d["action"].split("(")[0]] = cnt.get(d["action"].split("(")[0], 0) + 1
kept = sum(s["out"] - s["in"] for s in segments)
mono = all(segments[i]["in"] < segments[i + 1]["in"] for i in range(len(segments) - 1))
print(
    f"条数 {len(units)}(条内再切 {len(split_log)} 刀): " + ", ".join(f"{k} {v}" for k, v in cnt.items())
)
print(
    f"定稿 {len(draft)} 词 → {len(segments)} 段, 时长 {kept:.1f}s ({kept / 60:.1f}min) / 粗剪 {words[-1]['e']:.0f}s; 句中拼接点 {sum(1 for s in segments for k in ('in_kind', 'out_kind') if s[k] == '能量谷')} 处; 章节起点 {sum(1 for s in segments if s['chapter_start'])} 处; 时间单调={mono}"
)
print(
    "标题:",
    titles,
    "| 念出的标题段:",
    "保留(--keep-titles)" if a.keep_titles else f"默认丢弃 {len(dropped_titles)} 段 {dropped_titles}",
)
