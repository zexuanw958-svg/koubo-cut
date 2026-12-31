"""检查实际导出文件拼接点两侧各 10 ms 的电平。结果用于排复听顺序。"""

from __future__ import annotations

import math
import sys
import wave
from pathlib import Path

import numpy as np

from common import load_json, save_json, timestamp


def scan(frames: list[dict], wav: Path) -> list[dict]:
    cuts = []
    cursor = 0
    with wave.open(str(wav), "rb") as audio:
        sr = audio.getframerate()
        if (audio.getsampwidth(), audio.getnchannels()) != (2, 1):
            raise SystemExit("切点检查需要单声道 PCM 16 位音频。")
        window = round(0.010 * sr)
        for prev, following in zip(frames, frames[1:]):
            cursor += prev["count"]
            if prev["name"] == following["name"] and prev["start"] + prev["count"] == following["start"]:
                continue
            seconds = cursor / prev["fps"]
            sample = round(seconds * sr)
            if not 0 < sample < audio.getnframes():
                raise SystemExit("拼接点超出成片声音范围。")
            left = min(window, sample)
            audio.setpos(sample - left)
            samples = np.frombuffer(audio.readframes(left + window), dtype="<i2").astype(float) / 32768.0
            rms = [
                max(0.001, math.sqrt(float(np.mean(x * x)))) for x in (samples[:left], samples[left:])
            ]
            cuts.append(
                {
                    "time": timestamp(seconds),
                    "ratio": round(max(rms) / min(rms), 2),
                    "step": round(abs(float(samples[left] - samples[left - 1])), 5),
                }
            )
    return sorted(cuts, key=lambda c: c["ratio"], reverse=True)


if __name__ == "__main__":
    frames, wav, out = map(Path, sys.argv[1:4])
    hits = scan(load_json(frames), wav)
    save_json(out, hits)
    print(f"检查 {len(hits)} 处拼接。电平变化只作复听提示。")
