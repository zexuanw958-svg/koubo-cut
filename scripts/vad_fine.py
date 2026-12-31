"""精剪的长、短两档人声间隔。"""

import sys
from pathlib import Path

from common import save_json
from speech import audio_samples, regions

pcm = audio_samples(Path(sys.argv[1]))
save_json(Path(sys.argv[2]), {"fine": regions(pcm), "coarse": regions(pcm, silence=600)})
