# 口播粗剪与精剪 · Koubo Cut

**一句话录了三遍，粗剪三遍都留，精剪优先用最后一遍完整的。** 如果你只重录了后半句，它会尝试把前半句接回来。每一刀都能查到原片时间。

这是[泽轩604](https://github.com/zexuanw958-svg)用于中文单人口播的 Agent Skill。可以交给 Codex、Claude Code 操作，也可以直接运行 Python 脚本。适用 **Apple 芯片 Mac**。

| 你想做的事 | 会拿到什么 |
| --- | --- |
| 只把长停顿剪短 | 粗剪视频、定位字幕、标出疑似重录的条次地图 |
| 从多遍录音里挑一遍 | 精剪视频、定位字幕、挑条记录、优先复听的接缝时间 |
| 先看看哪些地方会删 | 只生成方案和时间映射，可修改后再导出 |
| 在达芬奇里自己挑 | 把建议删除和需要复听的片段标色，审完读回再剪 |

### 一次实测

用两段合成的普通话视频测试，画面为 640 × 360、30 帧。第二句分两条原片重录，后一次稍快。

| 原片 | 粗剪 | 精剪 |
| --- | --- | --- |
| 23.93 秒，第二句念了两遍 | 21.63 秒，两遍都在 | 14.60 秒，保留第二条原片里的那遍 |

这个例子里，Whisper 第一次漏记了整句重录。人声检测发现 10.92–15.29 秒有人说话却没有文字，单独重听后补回了第二遍。挑条记录会标出这种位置，方便你检查。两次都念对了，哪一次更有感情仍要靠人听。

## 安装

先准备好 [uv](https://docs.astral.sh/uv/) 和带 VideoToolbox 的 [FFmpeg](https://ffmpeg.org/)。如果已安装 Homebrew，可执行 `brew install uv ffmpeg`。脚本使用 Python 3.12、Silero VAD 和 MLX Whisper。首次运行会联网下载依赖和模型，之后可使用缓存。剪辑脚本在本机处理音视频，无需提供 API 密钥。

**给 Codex 或 Claude Code 的安装指令**，复制这一段即可。

> 请从 https://github.com/zexuanw958-svg/koubo-cut 安装 koubo-cut。仓库根目录就是 Skill 目录，请先读 SKILL.md，检查我的 Mac、uv 和 FFmpeg 是否满足要求。已有同名目录就先告诉我，保留旧版。

也可以自己安装，在下面两条命令中选一条。安装后重新打开会话。

```bash
# Codex
git clone https://github.com/zexuanw958-svg/koubo-cut.git "$HOME/.codex/skills/koubo-cut"

# Claude Code
git clone https://github.com/zexuanw958-svg/koubo-cut.git "$HOME/.claude/skills/koubo-cut"
```

## 装好以后怎么说

> 用 koubo-cut 粗剪桌面「口播原片」文件夹。只压缩长停顿，重录都留着，把有可能误剪的地方标出来。

> 接着做精剪。优先选最后一遍完整的，只补了半句话就接回去。先给我挑条记录，我看完再导出。

> 粗剪的 01:28 那一句我更喜欢第一遍。帮我听一下前后两遍，把我选的那遍放回去，然后从原片导出精剪。

## 直接运行

在仓库根目录执行。原片单独放一个目录，文件名按 `01.mp4`、`02.mp4` 排好。先改下面的原片和输出路径。工作目录必须是新目录或空目录。

```bash
SRC="$HOME/Desktop/口播原片"
OUT="$HOME/Desktop/口播剪辑"

# 保留全部重录
uv run --no-project --python 3.12 --with-requirements requirements.txt \
  python scripts/run_rough_cut.py --src "$SRC" --work "$OUT/rough"

# 复用粗剪时间轴，从原片导出精剪
uv run --no-project --python 3.12 --with-requirements requirements.txt \
  python scripts/run_fine_cut.py --src "$SRC" \
  --rough "$OUT/rough/rough.mp4" --work "$OUT/fine"
```

先审方案时在第二条命令末尾加 `--skip-render`，用 `"$OUT/plan"` 保存方案。正式导出时另用新目录。详细用法见[修正表与参数](references/review.md)和[达芬奇标色审阅](references/resolve.md)。

- **粗剪**用人声检测找空档。默认把至少 2.5 秒的内部停顿缩至约 1.5 秒。片头、片尾的长空档各留约 0.75 秒。
- **精剪**用词级时间戳比较前后几遍口播，优先在停顿处下刀。精剪从相机原片取帧，避免拿粗剪视频再次压缩。视频输出为 HEVC，声音为 AAC。
- **复听**先看挑条记录中标出的短句、句中拼接和电平跳变。刻意的重复、两三字的口头禅、相邻的英文专名、换措辞的重说都可能误判。SRT 用于定位，发布前请校对。

## 素材要求与边界

支持包含视频和声音的恒定帧率 SDR MP4 / MOV，读取目录顶层，使用第一条视频和第一条音轨。同一批原片要有不同的文件名主干，帧率、分辨率、方向、采样率与声道数一致，音画起点需对齐。建议先用一分钟的素材试剪。手机可变帧率、HDR、多机位、纯音频和多人对话暂不作为直接输入。

脚本保留原片。输出中包含转写、时间码和本地素材路径，分享前请按需挑选文件。达芬奇为可选项，脚本不会自动安装到达芬奇目录。

## 方法与检查

人声检测使用 [Silero VAD](https://github.com/snakers4/silero-vad)，转写使用 [MLX Whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) 和 [Whisper Large v3 Turbo 的 MLX 权重](https://huggingface.co/mlx-community/whisper-large-v3-turbo)。长词重听与标色审阅的思路参考[陈与小金的视频制作记录](https://github.com/chenyuxiaojin/cyxj-videos)。

```bash
uv run --no-project --python 3.12 --with numpy==2.3.5 python -m unittest discover -s tests -v
```

测试使用临时生成的时间轴和音频，不需要相机素材或下载语音模型。
