"""粗剪视频的词级时间戳。"""

import sys
from pathlib import Path

from common import PROMPT, save_json
from transcribe import recognize

words = recognize(Path(sys.argv[1]), sys.argv[3] if len(sys.argv) > 3 else PROMPT)
save_json(Path(sys.argv[2]), words)
print(f"转写 {len(words)} 段，共 {sum(len(s['words']) for s in words)} 个词。")
