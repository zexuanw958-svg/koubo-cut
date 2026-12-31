# 修正挑条

一分钟的粗剪可能只剩半分钟精剪。修正表统一填写**粗剪播放时间**，不能用精剪进度条或相机原片的时间。先从 `挑条记录.md` 的分段表找到要改的行。

## 参数

| 用途 | 参数 |
| --- | --- |
| 长停顿阈值、上一句后和下一句前的留白 | 粗剪 `--min-gap 2.5 --keep-head 0.75 --keep-tail 0.75`，单位秒 |
| 提示模型识别专名 | 两步均可加 `--asr-prompt "以下是普通话口播，简体中文。词汇：相机、快门、光圈。"` |
| 参考口播稿确定章节 | 精剪 `--script 口播稿.md`，二级标题单独成行，至少四个有效字符。要留读出的标题加 `--keep-titles` |
| 归一化听错的专名 | 精剪 `--alias references/aliases.json`，按实际转写修改[示例](aliases.json)，只用于比较文本，不自动改字幕 |
| 句首和句尾留白 | 精剪 `--pre 0.05 --post 0.05`，在人声检测缓冲外额外留出的秒数 |
| 章节额外留白 | 精剪 `--long-gap 0`，单位秒 |
| 匹配门槛 | 精剪 `--min-dcov 0.4`，提高后覆盖较少，仍可能漏判，需复核 |
| 只输出决策 | 精剪 `--skip-render` |
| 关闭长词重听或降低并发 | 精剪 `--no-probe` 或 `--jobs 1` |
| 覆盖默认位置 | 粗剪可指定 `--out-video`、`--out-srt`、`--map`，精剪可指定 `--out-video`、`--out-srt`、`--report`。粗剪视频另存时，精剪用 `--bounds` 指向粗剪工作目录里的 `clip_bounds.json` |

## 选择前一遍

假设粗剪 00:10–00:13 是第一遍，00:15–00:18 是第二遍，机器只保留了第二遍并把它独立成段。把以下内容存为 `edits.json`。示例时间必须按实际分段替换。

```json
{
  "sort_by_time": true,
  "ops": [
    {"op": "drop", "at": "00:16.00", "why": "这一遍太急"},
    {"op": "add", "in": "00:10.00", "out": "00:13.00", "text": "第一遍的内容", "why": "第一遍语气更自然"}
  ]
}
```

`at` 取段内明确的一点，不能压在边界。`drop` 删除整段。如果同一段还包含下一句话，用 `set` 修整该段再补录，避免一并删去。

```json
{"ops":[{"op":"set","at":"00:16.00","in":"00:15.12","why":"避开起口杂声"}]}
```

`in` 和 `out` 可以分别修改，单位也可以是秒数。不要安排重叠、越界或短于一帧的区间。`sort_by_time` 会按录制顺序重排，有意调整段落顺序时不要打开。

```bash
uv run --no-project --python 3.12 --with-requirements requirements.txt python -X utf8 scripts/run_fine_cut.py --src "$SRC" --rough "$OUT/rough/rough.mp4" --work "$OUT/fine-v2" --edits "$OUT/edits.json"
```

上面的命令也可在 PowerShell 中运行。用 UTF-8 保存稿件、词表和修正表，支持带 BOM 的 UTF-8 文件。保留初次挑条时的提示词、稿件与别名等参数。原始方案记录在 `segments.machine.json`，本次应用的调整记录在 `edits_applied.json`。复核补回的原声以及它前后的接缝。
