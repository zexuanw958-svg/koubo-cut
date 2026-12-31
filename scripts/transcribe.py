"""原片、粗剪、精剪共用本地 Whisper 转写，长时间戳按毫秒进位。"""

import argparse
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

from common import PROMPT, WINDOWS, model_location, save_json, write_srt
from speech import SR, audio_samples, regions, uncovered


@lru_cache(maxsize=1)
def windows_model():
    from faster_whisper import WhisperModel

    return WhisperModel(
        model_location(), device="cpu", compute_type="int8", cpu_threads=min(os.cpu_count() or 4, 8)
    )


def decode(audio: np.ndarray, prompt: str) -> list[dict]:
    if WINDOWS:
        # 两个后端只在此处转换格式，后续挑条、补转和复核使用同一套时间轴。
        segments, _ = windows_model().transcribe(
            audio,
            language="zh",
            task="transcribe",
            word_timestamps=True,
            initial_prompt=prompt,
            beam_size=1,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=False,
        )
        return [
            {
                "start": float(seg.start),
                "end": float(seg.end),
                "text": seg.text.strip(),
                "words": [
                    {"w": w.word, "s": float(w.start), "e": float(w.end), "p": float(w.probability)}
                    for w in seg.words or []
                    if w.start is not None and w.end is not None
                ],
            }
            for seg in segments
        ]
    import mlx_whisper

    r = mlx_whisper.transcribe(
        audio,
        path_or_hf_repo=model_location(),
        language="zh",
        task="transcribe",
        word_timestamps=True,
        initial_prompt=prompt,
        temperature=0.0,
        condition_on_previous_text=False,
        verbose=None,
    )
    return [
        {
            "start": s["start"],
            "end": s["end"],
            "text": s["text"].strip(),
            "words": [
                {"w": w["word"], "s": w["start"], "e": w["end"], "p": w.get("probability")}
                for w in s.get("words", [])
            ],
        }
        for s in r["segments"]
    ]


def recognize(audio: Path, prompt: str) -> list[dict]:
    pcm = audio_samples(audio)
    result = decode(pcm, prompt)
    for start, end in uncovered(regions(pcm), result):
        # 两次读法相近时 Whisper 有时跳过整条。只把原先完全没有词的区间送去重听。
        for seg in decode(pcm[round(start * SR) : round(end * SR)], prompt):
            text = seg["text"]
            if not seg["words"] or not text or text == prompt.strip():
                continue
            if len(text) > max(12, (end - start) * 12):
                continue
            seg["start"] = min(start + seg["start"], end)
            seg["end"] = min(start + seg["end"], end)
            for word in seg["words"]:
                for k in ("s", "e"):
                    if word[k] is not None:
                        word[k] = round(min(start + word[k], end), 4)
            if seg["end"] > seg["start"]:
                seg["recovered"] = True
                result.append(seg)
                print(f"补转原先没有时间戳的人声 {start:.2f}–{end:.2f} 秒，请复听。")
    return sorted(result, key=lambda seg: seg["start"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav_dir", type=Path)
    parser.add_argument("transcripts", type=Path)
    parser.add_argument("rough_wav", type=Path)
    parser.add_argument("srt", type=Path)
    parser.add_argument("--prompt", default=PROMPT)
    args = parser.parse_args()
    args.transcripts.mkdir(parents=True, exist_ok=True)
    for audio in sorted(args.wav_dir.glob("*.wav")):
        segs = recognize(audio, args.prompt)
        save_json(args.transcripts / f"{audio.stem}.segments.json", segs)
        write_srt(args.transcripts / f"{audio.stem}.srt", segs)
        print(f"{audio.stem}  转写 {len(segs)} 段", flush=True)
    rough = recognize(args.rough_wav, args.prompt)
    write_srt(args.srt, rough)
    save_json(args.srt.with_suffix(".segments.json"), rough)
