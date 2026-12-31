# 口播粗剪与精剪 · Koubo Cut

**一句话录了三遍，粗剪三遍都留，精剪优先用最后一遍完整的。** 如果你只重录了后半句，它会尝试把前半句接回来。每一刀都能查到原片时间。

这是[泽轩604](https://github.com/zexuanw958-svg)用于中文单人口播的 Agent Skill。可以交给 Codex、Claude Code 操作，也可以直接运行 Python 脚本。支持 **Windows x64 和 Apple 芯片 Mac**。

| 你想做的事 | 会拿到什么 |
| --- | --- |
| 只把长停顿剪短 | 粗剪视频、定位字幕、标出疑似重录的条次地图 |
| 从多遍录音里挑一遍 | 精剪视频、定位字幕、挑条记录、优先复听的接缝时间 |
| 先看看哪些地方会删 | 只生成方案和时间映射，可修改后再导出 |
| 在达芬奇里自己挑 | 把建议删除和需要复听的片段标色，审完读回再剪 |

### 一次实测

在 Windows 11 x64 和 Apple 芯片 Mac 上用同一组两段合成的普通话视频测试，画面为 640 × 360、30 帧。第二句分两条原片重录，后一次稍快。

| 原片 | 粗剪 | 精剪 |
| --- | --- | --- |
| 23.93 秒，第二句念了两遍 | 21.63 秒，两遍都在 | 14.60 秒，保留第二条原片里的那遍 |

两端都导出了 438 帧。另用一条 59.94 帧/秒的样片测试，两端均导出 858 帧。这是两组测试结果，换一份录音时，两个转写引擎的断句和切点可能不同。

在 Mac 的这次测试里，Whisper 第一次漏记了整句重录。人声检测发现 10.92–15.29 秒有人说话却没有文字，单独重听后补回了第二遍。挑条记录会标出这种位置，方便你检查。两次都念对了，哪一次更有感情仍要靠人听。

## 安装

先安装 [uv](https://docs.astral.sh/uv/) 和 [FFmpeg](https://ffmpeg.org/)。首次运行会准备 Python 3.12、依赖和语音识别模型。音视频和转写在本机处理，不用申请 API 密钥。

| 平台 | 本地转写 | 视频导出 | 安装准备 |
| --- | --- | --- | --- |
| Windows x64 | faster-whisper，CPU 推理，无需独立显卡 | H.264 + AAC | 在 PowerShell 运行下方两行命令 |
| Apple 芯片 Mac | MLX Whisper | HEVC + AAC | 装有 Homebrew 时运行 `brew install uv ffmpeg` |

```powershell
winget install --id astral-sh.uv --exact
winget install --id Gyan.FFmpeg --exact
```

安装后重新打开终端，用 `uv --version`、`ffmpeg -version` 和 `ffprobe -version` 检查三个命令。推荐 FFmpeg 7 或更高版本。Windows 版用 `libx264` 和文件形式的滤镜参数，Mac 版用 `hevc_videotoolbox`。

**给 Codex 或 Claude Code 的安装指令**，复制这一段即可。

> 请从 https://github.com/zexuanw958-svg/koubo-cut 安装 koubo-cut。仓库根目录就是 Skill 目录，请先读 SKILL.md，识别我的系统，检查 uv 和 FFmpeg 是否满足要求。已有同名目录就先告诉我，保留旧版。

也可以自己安装。已装 Git 时，在 PowerShell 或 Bash 中选下面一条命令。没有 Git 可[下载 ZIP](https://github.com/zexuanw958-svg/koubo-cut/archive/refs/heads/main.zip)，解压后将包含 `SKILL.md` 的文件夹命名为 `koubo-cut`，放到对应的 skills 目录。安装后重新打开会话。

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

在仓库根目录执行。原片单独放一个目录，按 `01.mp4`、`02.mp4` 排好顺序。给每版结果指定一个新目录或空目录。

### Windows PowerShell

把前两行改成自己的原片和输出位置。每行是一条完整命令，路径含中文或空格时保留引号。

```powershell
$SRC = "D:\口播原片"
$OUT = "D:\剪辑结果"

uv run --no-project --python 3.12 --with-requirements requirements.txt python -X utf8 scripts/run_rough_cut.py --src "$SRC" --work "$OUT/rough"
uv run --no-project --python 3.12 --with-requirements requirements.txt python -X utf8 scripts/run_fine_cut.py --src "$SRC" --rough "$OUT/rough/rough.mp4" --work "$OUT/fine"
```

### macOS 终端

```bash
SRC="$HOME/Desktop/口播原片"
OUT="$HOME/Desktop/口播剪辑"

uv run --no-project --python 3.12 --with-requirements requirements.txt \
  python -X utf8 scripts/run_rough_cut.py --src "$SRC" --work "$OUT/rough"
uv run --no-project --python 3.12 --with-requirements requirements.txt \
  python -X utf8 scripts/run_fine_cut.py --src "$SRC" \
  --rough "$OUT/rough/rough.mp4" --work "$OUT/fine"
```

### 查看结果

打开 `rough/rough.mp4` 和 `fine/fine.mp4`。定位字幕与视频同名，粗剪的 `条次地图.md` 和精剪的 `挑条记录.md` 分别记录重录位置、机器选择和复听建议。

先审方案时在第二条命令末尾加 `--skip-render`，用 `"$OUT/plan"` 保存方案。正式导出时另用新目录。详细用法见[修正表与参数](references/review.md)和[达芬奇标色审阅](references/resolve.md)。

- **粗剪**用人声检测找空档。默认把至少 2.5 秒的内部停顿缩至约 1.5 秒。片头、片尾的长空档各留约 0.75 秒。
- **精剪**用词级时间戳比较前后几遍口播，优先在停顿处下刀。精剪从相机原片取帧，避免拿粗剪视频再次压缩。Windows 导出 H.264，Mac 导出 HEVC，声音均为 AAC。
- **复听**先看挑条记录中标出的短句、句中拼接和电平跳变。刻意的重复、两三字的口头禅、相邻的英文专名、换措辞的重说都可能误判。SRT 用于定位，发布前请校对。

## 素材要求与边界

支持包含视频和声音的恒定帧率 SDR MP4 / MOV，读取目录顶层，使用第一条视频和第一条音轨。同一批原片要有不同的文件名主干，帧率、分辨率、方向、采样率与声道数一致，音画起点需对齐。建议先用一分钟的素材试剪。手机可变帧率、HDR、多机位、纯音频和多人对话暂不作为直接输入。

脚本保留原片。输出中包含转写、时间码和本地素材路径，分享前请按需挑选文件。达芬奇为可选项，脚本不会自动安装到达芬奇目录。

## 模型与离线使用

两端共用 [Silero VAD](https://github.com/snakers4/silero-vad) 检测人声。语音模型用对应平台的格式，不能把 Mac 的权重直接交给 Windows。

- Windows 使用 [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 和 [Large v3 Turbo 的 CTranslate2 模型](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo)。
- Mac 使用 [MLX Whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) 和 [Large v3 Turbo 的 MLX 模型](https://huggingface.co/mlx-community/whisper-large-v3-turbo)。

模型默认在首次运行时下载。已有完整的本地模型时，可在运行前为当前终端指定模型文件夹。Windows PowerShell 用 `$env:KOUBO_WHISPER_MODEL = "D:\模型\whisper-turbo"`，Mac 用 `export KOUBO_WHISPER_MODEL="$HOME/Models/whisper-turbo"`。指向直接包含 `config.json` 的目录。依赖包和 Python 也需提前准备好。

### Windows 离线装依赖

如果下载 Python 包过慢，在能联网的另一台 Windows x64 电脑上，从仓库根目录运行下方命令。把生成的 `wheels` 目录带到目标电脑的仓库根目录。不要复制另一台电脑的虚拟环境。

```powershell
uv run --no-project --python 3.12 --with pip python -m pip download --only-binary=:all: -r requirements.txt -d wheels
```

目标电脑提前装好 uv、Python 3.12、FFmpeg 并准备本地 CTranslate2 模型。在上面两条剪辑命令的 `uv run` 后面都加 `--offline --no-index --find-links ./wheels`。例如，已设置 `$SRC` 和 `$OUT` 时可这样粗剪。

```powershell
$env:KOUBO_WHISPER_MODEL = "D:\模型\whisper-turbo"
uv run --offline --no-index --find-links ./wheels --no-project --python 3.12 --with-requirements requirements.txt python -X utf8 scripts/run_rough_cut.py --src "$SRC" --work "$OUT/rough"
```

## 方法与检查

长词重听与标色审阅的思路参考[陈与小金的视频制作记录](https://github.com/chenyuxiaojin/cyxj-videos)。

```bash
uv run --no-project --python 3.12 --with numpy==2.3.5 python -m unittest discover -s tests -v
```

测试使用临时生成的时间轴和音频，不需要相机素材或下载语音模型。
