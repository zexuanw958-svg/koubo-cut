"""16 kHz PCM 与 Silero 人声区间。在同一进程复用检测模型。"""

import wave
from functools import lru_cache
from pathlib import Path

import numpy as np

SR = 16000


def audio_samples(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (SR, 1, 2):
            raise SystemExit(f"{path.name} 需为 16 kHz 单声道 16 位 PCM。")
        if wav.getnframes() < 1:
            raise SystemExit(f"{path.name} 没有可读的音频样本。")
        return np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768.0


@lru_cache(maxsize=1)
def model():
    from silero_vad import load_silero_vad

    return load_silero_vad()


def regions(
    pcm: np.ndarray, silence: int = 300, pad: int = 150, minimum: int = 200
) -> list[list[float]]:
    import torch
    from silero_vad import get_speech_timestamps

    timestamps = get_speech_timestamps(
        torch.from_numpy(pcm),
        model(),
        sampling_rate=SR,
        threshold=0.5,
        min_speech_duration_ms=minimum,
        min_silence_duration_ms=silence,
        speech_pad_ms=pad,
        return_seconds=True,
        time_resolution=3,
    )
    return [[float(t["start"]), float(t["end"])] for t in timestamps]


def uncovered(speech: list[list[float]], segments: list[dict]) -> list[tuple[float, float]]:
    """只补整段没有时间戳的人声。已有长词跨过停顿时留给重说探针处理。"""
    spans = sorted(
        (w["s"], w["e"])
        for seg in segments
        for w in seg.get("words", [])
        if w.get("s") is not None and w.get("e") is not None
    )
    holes = []
    j = 0
    for start, end in speech:
        while j < len(spans) and spans[j][1] <= start:
            j += 1
        if end - start >= 0.7 and (j == len(spans) or spans[j][0] >= end):
            holes.append((start, end))
    return holes
