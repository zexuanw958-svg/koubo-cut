# 在达芬奇复核

精剪工作目录中有一个 `达芬奇审阅` 文件夹。`review_plan.json` 记录原片路径、时间和颜色。两个 Lua 文件包含本机路径，只在本机使用。普通精剪不依赖达芬奇。

1. 使用唯一的 `--review-name` 区分项目。把两个 Lua 文件手动放到 Mac 用户目录下的 `~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/`，然后重新打开「工作区 → 脚本」菜单。
2. 新建单独的空项目，选择与原片相同的时间线帧率和分辨率。运行「精剪染色-项目名」。脚本会导入原片，在当前项目中新建时间线。按录制顺序显示完整粗剪内容，机器有调序的地方会标记。
3. 玫红表示建议去掉的人声，土黄表示建议收短的停顿。黄色建议复听，未标色默认保留。要保留建议删除的段，清除该段颜色。可改颜色、拖边或删除片段。保持单视频轨、常速、同一批原片，读回只处理片段取舍与切点，不能还原调色、音效、变速和转场。
4. 选中刚审完的时间线，运行对应的「精剪读回-项目名」。在重启达芬奇前执行下面的读取命令。脚本使用达芬奇本机日志中带项目标记的输出，若脚本环境支持直接写文件也可使用 `readback.tsv`。

```bash
FINE="$OUT/fine"
python3 scripts/resolve_review.py log --work "$FINE"
python3 scripts/resolve_review.py readback --work "$FINE"
python3 scripts/render_segments.py "$FINE/segments.reviewed.json" \
  "$SRC" "$OUT/review-parts" "$OUT/reviewed.mp4"
```

以上命令用 Python 3.12，必要时把 `python3` 换成 `uv run --no-project --python 3.12 python`。读回默认写到精剪工作目录的 `segments.reviewed.json`。再次读回时加 `--out "$FINE/segments.reviewed-v2.json"`，渲染命令也用新清单。每次导出请给渲染片段和影片换新位置。读回时核对 `达芬奇审阅/审阅改动.md` 的片段数和时长。机器版字幕不再对应新时间轴，如需字幕请重新转写。

生成脚本和读回清单可以离线检查。不同达芬奇版本的脚本菜单与帧边界可能不同，先用短片核对时间线时长，遇到帧数不符请暂停并查看 `build.log`。
