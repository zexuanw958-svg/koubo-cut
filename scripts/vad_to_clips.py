"""Convert speech regions to non-speech intervals using each source's video duration."""

import sys
from pathlib import Path

from common import load_json, save_json, sources

vad, directory, target = map(Path, sys.argv[1:4])
speech = load_json(vad)
media = sources(directory)
clips = []
for name, file in media.files.items():
    dur = media.frames[name] / float(media.rate)
    gaps = []
    current = 0.0
    if not speech[name]:
        print(f"提示：{file.name} 未检出人声，保留整条供复核。")
    else:
        for start, end in speech[name]:
            if start > current:
                gaps.append([current, min(start, dur)])
            current = max(current, end)
        if current < dur:
            gaps.append([current, dur])
    clips.append(
        {
            "name": name,
            "dur": dur,
            "fps": str(media.rate),
            "silences": gaps,
            "unconfirmed": not bool(speech[name]),
        }
    )
save_json(target, clips)
