# Product Film · 产品导演与剪辑

用一个 Codex 技能，把录屏、实拍和旁白剪成产品演示、操作教程或旅行科普视频。用 **`$product-film`** 从分镜做到成片，也可以只改一个镜头。

> 用 $product-film 把这段录屏剪成 45 秒的产品演示。保留实际操作速度，只加速等待。先让我看最难读的那一镜，确认后交付 MP4、中文字幕和可编辑工程。

## 安装一次

只写脚本和分镜，克隆仓库即可。完整流程需要 Python 3.10+、Node.js 22.2+（含 npm）、FFmpeg 和 FFprobe。将它们加入 PATH。在 PowerShell 或终端运行以下命令。已有同名目录时先核对本地修改。

```sh
git clone https://github.com/2771096196/product-film.git "$HOME/.codex/skills/product-film"
cd "$HOME/.codex/skills/product-film"
python -X utf8 scripts/product_film.py setup
```

在素材目录新开 Codex 对话，输入 `$product-film` 和剪辑要求即可。macOS 或 Linux 如果使用 `python3`，替换命令里的 `python`。自定义了 `CODEX_HOME` 时，克隆到该目录下的 `skills/product-film`。

`setup` 检查本机工具，按[版本锁文件](runtime/package-lock.json)安装 npm 版 OpenFilm。无需全局安装，也无需逐个安装技能。下载中断后可重新运行 `setup`。首次渲染可能下载 Chromium。

## 曼波配音和视频换声

> 用 $product-film 把视频里的对白换成曼波，保留现场声。按新配音的实际时间出字幕，把建议回听的句子列给我。

可选的 Windows 本地流程，使用 [MamboVideo](https://github.com/2771096196/MamboVideo) 和 [MamboTTS](https://github.com/Tsukimisaka/MamboTTS)。先按[配音指南](references/mambo.md)准备模型并配置本机目录。只做配音、换声、转写或分离时，无需启动 OpenFilm。

```sh
python -X utf8 scripts/product_film.py mambo doctor
python -X utf8 scripts/product_film.py mambo say --text "先选择一段视频，再检查字幕和声音。" --verify --out voice-v1
python -X utf8 scripts/product_film.py mambo replace input.mp4 --out dubbed-v1
```

文字配音生成逐句 WAV、完整旁白、SRT 和时间轴。视频换声保留背景声，另交付 `dubbed.mp4`。只需要人声分离或转写时，可以独立使用 `mambo separate` 和 `mambo transcribe`。

已有剪辑单时，可用一条命令完成配音、剪辑、导出和字幕核对。

```sh
python -X utf8 scripts/product_film.py make edit.json --mambo lines.txt --verify --out delivery-mambo
```

支持逐句重配、发音稿与显示字幕分开、长停顿修剪。仓库仅包含接入代码和示例，音色权重、参考录音和识别模型由本机提供。

## 看看有没有新版

```sh
python -X utf8 scripts/product_film.py doctor
python -X utf8 scripts/product_film.py updates
```

`doctor` 在本地核对技能文件、依赖和当前引擎。`updates` 联网比较三个发布渠道。两条命令都保留现有安装。

| 渠道 | 本仓库核对的版本 |
| --- | --- |
| [GitHub 技能](https://github.com/openfilm/openfilm/tree/2407c6a23380218858031daca49f53d9bbd66928) | 0.6.0，16 份指南 |
| [npm 命令行](https://registry.npmjs.org/openfilm/latest) | 0.5.8，按锁文件安装 |
| [Windows 桌面客户端](https://github.com/openfilm/openfilm/releases/tag/v0.6.0) | 0.6.0，单独安装 |

检测到匹配的桌面版内置 CLI 时优先使用，其他情况下使用锁定的 npm 版。需要下载、核对安装包或指定引擎时，见[更新指南](references/updates.md)。

## 先试剪 9 秒

在仓库根目录运行一条命令。示例用 FFmpeg 的 `libx264` 生成测试画面，不读取个人素材。

```sh
python -X utf8 scripts/product_film.py demo --out demo-v1
```

打开 **`demo-v1/cut.mp4`**。前 4 秒展示全景，接着把 4 秒的等待压到 1 秒，最后 4 秒推近细节。[示例剪辑单](examples/demo.json)中有三个镜头和两条字幕。示例全程无声，审片会提示缺少音轨。

| 想继续做什么 | 打开哪个文件 |
| --- | --- |
| 在 Studio 里调整时间线 | `demo-v1/project/film.html` |
| 修改字幕或单独交付 | `demo-v1/project/captions.vtt`、`captions.srt` |
| 复核入出点、倍速和成片时码 | `demo-v1/project/edit.json`、`timeline.json` |
| 定位黑场、定格、静音或字幕问题 | `demo-v1/qa/contact.jpg`、`report.json` |

## 换成自己的素材

按[剪辑单说明](references/production.md)准备 `edit.json`。下列命令分别用于预检和出片，素材路径相对剪辑单填写。

```sh
python -X utf8 scripts/product_film.py check edit.json
python -X utf8 scripts/product_film.py make edit.json --out delivery-v1
```

需要声音时，在 `make` 后加 `--audio`，缺少音轨会判为错误。只想先看初剪，用 `build edit.json --out rough-v1`。已有工程可用 `python -X utf8 scripts/product_film.py openfilm open rough-v1` 打开，保留手工调整。输出请使用新目录。

**分享前检查原片。** 工程会把整个源文件复制到 `project/assets/`，包括未剪入成片的部分。交付工程前请核对原片、字幕和剪辑单备注。只交成片时可以单独发送 `cut.mp4`。

## 一个入口，16 份内置指南

| 模块 | 在剪辑中负责什么 |
| --- | --- |
| [OpenFilm](references/openfilm/openfilm.md) | 打开 Studio、检查引擎、访问命令 |
| [Canvas](references/openfilm/canvas.md) | 在画布上比较分镜和备选镜头 |
| [Media](references/openfilm/media.md) | 选取素材、准备声音和转写，外部服务按需配置 |
| [Film](references/openfilm/film.md) | 编排画面和字幕，处理图层、预览、渲染 |
| [Cut](references/openfilm/cut.md) | 调整时间线、入出点和运镜关键帧 |
| [Sound](references/openfilm/sound.md) | 测量响度、清理录音、平衡人声与背景音 |

另有剪映、DaVinci Resolve、Blender、浏览器、百度网盘、Box、Asana、企业微信、Shopify 和爱奇艺号的[使用指南](references/methods.md)。外部应用及账号按需配置，具体命令以当前引擎支持情况为准。

[编导与素材](references/story.md) · [镜头与录屏](references/shots.md) · [声音与审片](references/finishing.md) · [川西摄影案例](references/mountains.md) · [方法来源](references/methods.md)

## 来源与许可

Product Film 是独立项目。仓库收录 [OpenFilm](https://github.com/openfilm/openfilm) 的入口和 15 份模块指南，保留[上游来源与改动](references/openfilm/NOTICE.md)及对应的 [MIT 许可证](references/openfilm/LICENSE)。引擎和桌面安装包由上游分发。
