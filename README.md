# Product Film · 产品导演与剪辑

一个面向 Codex 的中文视频剪辑技能。把录屏、实拍和旁白整理成分镜与剪辑单，生成可编辑的 [OpenFilm](https://github.com/openfilm/openfilm) 工程，导出后再检查成片和字幕。

适合产品演示、操作教程和旅行科普。只想改一处时，可以指定镜头或时间段，保留其他已确认的内容。

## 在 Codex 中使用

将仓库克隆到本机技能目录。已安装同名技能时，请先核对已有版本，避免覆盖本地修改。

```sh
git clone https://github.com/2771096196/product-film.git "$HOME/.codex/skills/product-film"
```

在包含素材的项目里新开一个 Codex 对话，试试这条指令。

> 用 $product-film 把录屏和旁白剪成 45 秒的功能演示。保留实际操作速度，只压缩等待段。先给我看最难读的那一镜，确认后再交付可编辑工程和中文字幕。

只写脚本或分镜时，可以直接使用 [编导指南](references/story.md)。要生成工程或检查视频，请准备 Python 3.10+、FFmpeg 和 FFprobe。两个 Python 脚本只用标准库。预览和渲染需另装 OpenFilm。

## 用测试画面做一次初剪

在仓库根目录运行以下命令。FFmpeg 会在本地生成 12 秒无声测试画面，无需下载素材。示例需要支持 `libx264` 的 FFmpeg。

```sh
ffmpeg -n -f lavfi -i "testsrc2=size=640x360:rate=30:duration=12" -c:v libx264 -pix_fmt yuv420p examples/demo.mp4
python -X utf8 scripts/assemble.py check examples/demo.json
python -X utf8 scripts/assemble.py build examples/demo.json --out rough-v1
```

[示例剪辑单](examples/demo.json)把中间 4 秒的模拟等待加速到 1 秒，最后推近画面细节。生成的工程长 **9 秒**，包含三个镜头和两条字幕。

| 文件 | 用途 |
| --- | --- |
| `rough-v1/film.html` | 在 OpenFilm 中预览和继续剪辑 |
| `rough-v1/edit.json`、`rough-v1/timeline.json` | 核对素材、入出点、倍速和成片时码 |
| `rough-v1/captions.vtt`、`rough-v1/captions.srt` | 编辑字幕轨或交付独立字幕 |

## 导出并检查

装好 OpenFilm 后，在工程目录导出视频，再回到仓库根目录运行检查。

```sh
cd rough-v1
openfilm film render --fps 30 --out ../cut-v1.mp4
cd ..
python -X utf8 scripts/review.py cut-v1.mp4 --expected 9 --srt rough-v1/captions.srt --out qa-v1
```

查看 `qa-v1/contact.jpg` 的 12 格抽帧和 `qa-v1/report.json` 的时码提示。示例没有音轨，出现无声提示属正常。检查需要声音的成片时加上 `--audio`。重复运行时，为初剪和检查指定新的输出目录。

**分享前检查素材。** 初剪工程会把整份源文件复制到 `assets/`，未剪入的画面也会保留。请检查原片、声音、字幕和剪辑单里的备注，再决定交付哪些文件。

## 剪辑参考

- [镜头与录屏](references/shots.md) · 选择运镜、还原点击位置、适配横竖屏
- [剪辑单与命令](references/production.md) · 使用自己的素材、添加旁白和关键帧
- [声音、字幕与验收](references/finishing.md) · 读懂检查结果并复看片段
- [川西雪山摄影案例](references/mountains.md) · 对比早晚光线，区分模拟结果与实拍
- [方法来源](references/methods.md) · 了解 OpenMontage、Video Shotcraft、Drama Skills 等方法的分工

本仓库是独立的 Codex 技能，包含[技能说明](SKILL.md)、参考文档和本地脚本。OpenFilm 及其官方技能由各自的上游项目提供。
