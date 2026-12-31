#!/usr/bin/env python3
"""吞掉的重说探针:找出 whisper 把「停顿 + 第二遍」塞进一个字时长里的地方,分段重新转写让第二遍露出来。

参考陈与小金关于 Whisper 合并相邻重录的观察。对长词内部的停顿分别重转，
只在出现重说证据且结尾、语速和原句相符时采纳，其他候选标记为需复听。
用法: swallow_probe.py <asr_words.json> <wav16k> <out_asr.json> <out_flags.json> [--prompt 专名提示词] [--min-word 1.2]

"""

import argparse
import difflib
import json
import re
import wave

import mlx_whisper
import numpy as np
import torch
from silero_vad import get_speech_timestamps, load_silero_vad

from common import MODEL, PROMPT

ap = argparse.ArgumentParser()
ap.add_argument("asr")
ap.add_argument("wav")
ap.add_argument("out_asr")
ap.add_argument("out_flags")
ap.add_argument("--prompt", default=PROMPT)
ap.add_argument("--min-word", type=float, default=1.2)
ap.add_argument("--only", default=None, help="调试:只查这些时间点附近的拉长词,逗号分隔 mm:ss")
ap.add_argument("--debug", action="store_true")
a = ap.parse_args()

SR = 16000
with wave.open(a.wav, "rb") as w:
    pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
DUR = len(pcm) / SR
vad_model = load_silero_vad()


def norm(t):
    return re.sub(r'[\s，。？！、,.?!:：;；"“”‘’()（）\-—…·%]', "", t).lower()


def fmt(t):
    m = int(t // 60)
    return f"{m:02d}:{t - m * 60:05.2f}"


def transcribe(t0, t1):
    t0 = max(0.0, t0)
    t1 = min(DUR, t1)
    if t1 - t0 < 0.25:
        return []
    clip = pcm[int(t0 * SR) : int(t1 * SR)]
    r = mlx_whisper.transcribe(
        clip,
        path_or_hf_repo=MODEL,
        language="zh",
        task="transcribe",
        word_timestamps=True,
        initial_prompt=a.prompt,
        condition_on_previous_text=False,
        verbose=None,
        temperature=0.0,
    )  # 只用贪心解码:回退到随机采样会让同一段每次转得不一样
    out = []
    for s in r["segments"]:
        for w in s.get("words", []):
            if w["start"] is None or w["end"] is None:
                continue
            out.append(
                {
                    "w": w["word"],
                    "s": round(t0 + w["start"], 3),
                    "e": round(t0 + w["end"], 3),
                    "p": w.get("probability"),
                }
            )
    return out


def micro_gaps(t0, t1):
    """t0–t1 内细档人声检测的停顿 [(gap_start, gap_end)],按停顿长度从大到小"""
    pad = 0.3
    w0 = max(0.0, t0 - pad)
    w1 = min(DUR, t1 + pad)
    ts = get_speech_timestamps(
        torch.from_numpy(pcm[int(w0 * SR) : int(w1 * SR)].copy()),
        vad_model,
        sampling_rate=SR,
        threshold=0.5,
        min_speech_duration_ms=80,
        min_silence_duration_ms=100,
        speech_pad_ms=30,
        return_seconds=True,
        time_resolution=3,
    )
    sp = [(w0 + x["start"], w0 + x["end"]) for x in ts]
    gaps = [(e0, s1) for (s0, e0), (s1, e1) in zip(sp, sp[1:]) if t0 + 0.08 < s1 < t1 - 0.08]
    return sorted(gaps, key=lambda g: g[0] - g[1])


FRAME = 0.02


def energy_valleys(t0, t1, k=2):
    i0, i1 = int((t0 + 0.12) / FRAME), int((t1 - 0.12) / FRAME)
    if i1 - i0 < 3:
        return []
    rms = np.array(
        [
            np.sqrt(np.mean(pcm[int(i * FRAME * SR) : int((i + 1) * FRAME * SR)] ** 2) + 1e-12)
            for i in range(i0, i1)
        ]
    )
    order = np.argsort(rms)
    picked: list[float] = []
    for j in order:
        t = float((i0 + j + 0.5) * FRAME)
        if all(abs(t - p) > 0.25 for p in picked):
            picked.append(t)
        if len(picked) >= k:
            break
    return picked


def words_text(ws):
    return "".join(w["w"] for w in ws)


def cjk(t):
    return "".join(ch for ch in t if "\u4e00" <= ch <= "\u9fff")


def judge(n0, p1, p2, old_dur):
    """两截重转能不能替换原转写。返回 (结论, 理由);结论 None 表示不采纳。
    只比汉字:重转时专名会按提示词写对,拉丁字母和原转写对不上不算错。"""
    c0, c1, c2 = cjk(n0), cjk(norm(words_text(p1))), cjk(norm(words_text(p2)))
    if not c2:
        return None, "后一截没转出字"
    if len(c1) + len(c2) < len(c0) - 1:
        return None, "比原转写少字"
    allc = c1 + c2
    if sum(ch in c0 for ch in allc) / len(allc) < 0.8:
        return None, "出现原文没有的字(疑似幻听)"
    if c0[-2:] != c2[-2:] and difflib.SequenceMatcher(None, c0[-4:], c2[-4:]).ratio() < 0.75:
        return None, "后一截结尾和原句对不上"
    for part in (p1, p2):  # 语速核对:一截音频里塞了超过每秒 9.5 个字,多半是 whisper 编的
        if part and len(cjk(norm(words_text(part)))) / max(0.3, part[-1]["e"] - part[0]["s"]) > 9.5:
            return None, "语速不可能(疑似幻听)"
    if max(w["e"] - w["s"] for w in p1 + p2) >= old_dur - 0.3:
        return None, "拉长词没拆开"
    if c1:
        hit = any(c2[i : i + 3] in c1 for i in range(0, max(1, min(6, len(c2) - 2)))) or c2[:2] in c1
        if not hit:
            return None, "后一截不是从前面某处重说"
    return ("露出重说" if len(c1) + len(c2) >= len(c0) + 2 else "修正时间"), ""


segs = json.load(open(a.asr))
flags = []
out_segs = []
for sg in segs:
    work = [sg]
    for _round in range(3):  # 一段里可能吞了不止一处,修完再查,最多三轮
        changed = False
        nxt = []
        for s in work:
            ws = s["words"]
            long_ws = [
                w
                for w in ws
                if w["s"] is not None and w["e"] is not None and w["e"] - w["s"] >= a.min_word
            ]
            if not long_ws or s.get("_probed"):
                nxt.append(s)
                continue
            w = max(long_ws, key=lambda x: x["e"] - x["s"])
            if a.only and not any(
                abs(w["s"] - (int(x.split(":")[0]) * 60 + float(x.split(":")[1]))) < 1.0
                for x in a.only.split(",")
            ):
                nxt.append(dict(s, _probed=True))
                continue
            n0 = norm(s["text"])
            rec = {
                "t": fmt(w["s"]),
                "sec": round(w["s"], 3),
                "word": w["w"].strip(),
                "dur": round(w["e"] - w["s"], 2),
                "text": s["text"][:60],
            }
            gaps = micro_gaps(w["s"], w["e"])
            cands = [g[1] for g in gaps[:3]] or energy_valleys(w["s"], w["e"])
            if a.debug:
                print(
                    f"  [{fmt(w['s'])}–{fmt(w['e'])}] 段 {fmt(s['start'])}–{fmt(s['end'])} 停顿 {[(fmt(x), fmt(y)) for x, y in gaps]} 候选 {[fmt(t) for t in cands]}"
                )
            done = None
            for t in cands:
                p1 = transcribe(s["start"] - 0.05, t)
                p2 = transcribe(t, s["end"] + 0.05)
                how, why = judge(n0, p1, p2, w["e"] - w["s"])
                if a.debug:
                    print(
                        f"    切 {fmt(t)}: 前「{words_text(p1).strip()}」 后「{words_text(p2).strip()}」 → {how or '不采纳'} {why}"
                    )
                if how:
                    done = (how, t, p1, p2)
                    break
            if not done:
                p = transcribe(s["start"] - 0.05, s["end"] + 0.05)
                how, why = judge(n0, [], p, w["e"] - w["s"]) if p else (None, "没转出字")
                if a.debug:
                    print(f"    整段重转:「{words_text(p).strip()}」 → {how or '不采纳'} {why}")
                if how == "露出重说":
                    done = ("整段重转", None, p, [])
            if done:
                how, t, p1, p2 = done
                rec.update(
                    outcome=how,
                    split=fmt(t) if t else None,
                    split_sec=round(t, 3) if t else None,
                    new_text=(words_text(p1) + (" ‖ " + words_text(p2) if p2 else "")).strip(),
                )
                for part in (p1, p2):
                    if part:
                        nxt.append(
                            {
                                "start": part[0]["s"],
                                "end": part[-1]["e"],
                                "text": words_text(part).strip(),
                                "words": part,
                                "probe": how,
                            }
                        )
                changed = True
            else:
                rec.update(outcome="只标记", new_text=None)
                nxt.append(dict(s, _probed=True))
            flags.append(rec)
            print(
                f"{rec['t']} 「{rec['word']}」{rec['dur']}s {rec['outcome']}: {s['text'][:30]}"
                + (f" → {rec['new_text'][:60]}" if rec.get("new_text") else ""),
                flush=True,
            )
        work = nxt
        if not changed:
            break
    out_segs.extend(work)
for s in out_segs:
    s.pop("_probed", None)
json.dump(out_segs, open(a.out_asr, "w"), ensure_ascii=False, indent=0)
json.dump(flags, open(a.out_flags, "w"), ensure_ascii=False, indent=1)
n_fix = sum(1 for f in flags if f["outcome"] != "只标记")
print(f"拉长词 {len(flags)} 处:重转改好 {n_fix} 处,只标记 {len(flags) - n_fix} 处 → {a.out_asr}")
