"""对精剪成片重新转写，得到精剪时间轴的定位字幕。"""

import sys
from pathlib import Path

from common import PROMPT, write_srt
from transcribe import recognize

segments = recognize(Path(sys.argv[1]), sys.argv[3] if len(sys.argv) > 3 else PROMPT)
write_srt(Path(sys.argv[2]), segments)
print(f"精剪定位字幕 {len(segments)} 条。")
