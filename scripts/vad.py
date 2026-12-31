"""粗剪按原片分别检测人声。"""

import sys
from pathlib import Path

from common import save_json
from speech import audio_samples, regions

out = {}
for arg in sys.argv[2:]:
    path = Path(arg)
    out[path.stem] = regions(audio_samples(path), pad=200, minimum=250)
    print(f"{path.stem}  检出 {len(out[path.stem])} 段人声。")
save_json(Path(sys.argv[1]), out)
