---
name: koubo-cut
description: 在 Windows x64 或 Apple 芯片 Mac 上本地粗剪、精剪中文单人口播视频。用于剪掉长时间无人声、保留或挑选重录、拼接补录的后半句、生成定位字幕与挑条记录，或准备达芬奇标色审阅。适合明确要求剪口播原片的任务。
---

# 口播粗剪与精剪

用户只要粗剪就保留每次重录。要精剪时，先取得粗剪视频及其时间映射，再回原片剪。要看方案或只想挑条时止于审阅，不渲染。保留原片和已有版本，精剪是交给用户微调的候选稿。

## 开工

- 确认原片目录和拍摄顺序。扫描该目录顶层的 MP4 和 MOV，按不含扩展名的文件名排序。不同机位、规格混合、仅音频、多人对话和背景音乐占主导的素材先说明限制。不要把成片、试拍或多机位素材当成同一组连续口播。
- 需要 Windows x64 或 Apple 芯片 Mac、相应架构的 Python 3.12、`uv`、`ffmpeg` 和 `ffprobe`。Windows 使用 CPU 版 faster-whisper 与 libx264，Mac 使用 MLX Whisper 与 hevc_videotoolbox。首次运行要下载 Python 依赖和 Whisper 模型。处理在本机进行。不要把素材或转写交给外部转写服务。
- 将 `K` 设为本文件所在目录的绝对路径，`SRC` 为原片目录，`OUT` 为原片目录外的剪辑项目目录。每版用新的空工作目录。下方命令可在 PowerShell 和 Bash 中执行，保留双引号。Windows 变量写法和离线模型用法见 [安装说明](README.md#安装)。

## 粗剪

```sh
uv run --no-project --python 3.12 --with-requirements "$K/requirements.txt" python -X utf8 "$K/scripts/run_rough_cut.py" --src "$SRC" --work "$OUT/rough"
```

默认通过人声检测缩短至少 2.5 秒的空档。内部空档在两边各留 0.75 秒，短停顿和重复口播保留。整条没检出人声时保留原片并提示复核。检查 `cuts_report.txt` 和 `条次地图.md`，优先复听「已剪」「补转」与未检出人声的地方。交付 `rough.mp4` 和 `rough.srt`，保留同目录 `clip_bounds.json`、`sources.json` 和原片转写。

## 精剪

复用已有粗剪时，先核对同批原片和对应映射。用户提供了口播稿就加 `--script`，提供了专名就用 `--asr-prompt` 或 `--alias`。稿件以 `## ` 开始的独立章节标题默认去除，用户要留时加 `--keep-titles`。

```sh
uv run --no-project --python 3.12 --with-requirements "$K/requirements.txt" python -X utf8 "$K/scripts/run_fine_cut.py" --src "$SRC" --rough "$OUT/rough/rough.mp4" --work "$OUT/plan" --skip-render
```

对照粗剪条次地图和 `挑条记录.md`，检查整句重录、只补了半句、假起头、漏字、语义被截断和不合意的章节标题。优先选后一次完整重录。对照录音判断语气，听不准的地方保留并列时间点。用[修正表说明](references/review.md)在粗剪时间轴上修正，避免直接改机器输出。

用户要求导出时沿用上述参数，移除 `--skip-render`，将 `--work` 换成 `"$OUT/fine"`。有修正表时加入 `--edits "$OUT/edits.json"`。检查最终分段与复核选择一致。需要在达芬奇审阅时看[标色审阅](references/resolve.md)，默认仅生成 Lua 文件。

## 交付前

确认能从头到尾解码并核对时长、帧率、首尾、快切和拼接声。按 `pop_scan.json` 的电平差排序优先复听，它只提示位置。交付 `fine.mp4`、`fine.srt`、`挑条记录.md` 和需人判断的时间点。字幕用于定位，专有名词需校对。不要擅自发布、改写原片或把候选稿当成定版。
