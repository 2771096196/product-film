# 本地曼波配音与换声

先确定要保留什么。有定稿就按定稿合成。已有视频要换对白时，先听原片，区分对白、现场声和配乐。只要字幕时直接转写。用户指定曼波时使用本地音色，不要按相近的英文名称选择云服务。

## 第一次使用

本机需要 Windows、Python 3.10+、FFmpeg、FFprobe，以及已安装的 [MamboVideo](https://github.com/2771096196/MamboVideo) 与 [MamboTTS](https://github.com/Tsukimisaka/MamboTTS)。首次部署请按 [MamboVideo 安装说明](https://github.com/2771096196/MamboVideo#readme) 准备两者、GPT-SoVITS、音色权重、参考录音和所需 Whisper 模型。仅使用有权使用的声音和素材。测试采用 MamboVideo [dbdd521](https://github.com/2771096196/MamboVideo/commit/dbdd5219a157b390309aca2c15fc257af2f90f53)。

下面的 PowerShell 命令在素材目录运行。将路径改为本机已确认的工具目录。两个工具在同一父目录时可省略 `--tts`。

```powershell
$pf = Join-Path $HOME '.codex/skills/product-film/scripts/product_film.py'
python -X utf8 "$pf" mambo configure --home "D:\MamboSuite\MamboVideo" --tts "D:\MamboSuite\MamboTTS"
python -X utf8 "$pf" mambo doctor
```

配置只存到本机 `~/.config/product-film/mambo.json`。更换路径可加 `--replace`，环境变量 `MAMBO_VIDEO_HOME` 和 `MAMBO_TTS_HOME` 优先。模型及参考录音沿用上游的本机配置。入口使用工具自己的 Python 环境，不向系统 Python 安装语音依赖。

`mambo doctor` 检查文件、可用识别模型和本机 9880 端口。默认识别模型为 `large-v3-turbo`，也可以指定 `--model medium` 或 `--model small`。缺少模型时先在原工具中准备好，日常配音不会自动下载。若端口被占用，等当前任务结束。不要关掉别人的服务。

## 从文案配音

```powershell
python -X utf8 "$pf" mambo say --text "先选择一段视频，再检查字幕和声音。" --out voice-test
python -X utf8 "$pf" mambo say --script lines.json --verify --out voice-v1
```

TXT 每个非空行一句。反复修改时建议用 [JSON 分句稿](../examples/mambo-lines.json)，每句给一个稳定编号。发音稿和屏幕字幕可以分开。

```json
[
  {"id":"Start","text":"先看画面。","at":0.2},
  {"id":"Detail","text":"放大 1.6 倍。","spoken":"放大一点六倍。","speed":0.95}
]
```

- `id` 以英文字母开头，后接字母、数字、下划线或连字符。省略时按顺序自动编号。`text` 是单行字幕，`spoken` 是发音稿，省略时读字幕。
- `at` 为整片的起始秒数，未填写时第一句从零开始，后续按上一句实际结束时间加间隔排列。默认间隔 0.22 秒，用 `--gap` 调整。指定时间与前一句冲突会报错，不截字。
- `--speed` 设置默认合成语速，单句的 `speed` 可以覆盖。默认 1.0，范围 0.5 至 2。原始录音在 `raw/`，默认缩短过长的静音，`--keep-pauses` 保留原始停顿。
- `clips/` 是逐句音频，`voice.wav` 是对齐后的整轨。`voice.json` 保存逐句时间、峰值、均方根电平和字幕。只使用分句稿中列出的镜头，旧录音不会自动拼入。
- `--verify` 使用本机 Whisper 逐句回读，差异记入 `readback.json`。它能提示漏字和读音疑点，仍要回听地名、数字、多音字和过短句子。即使回读不同，音轨仍会保存，便于局部重配。

### 只重录一句

```powershell
python -X utf8 "$pf" mambo say --script lines.json --reuse voice-v1 --retake Detail --verify --out voice-v2
```

沿用相同编号、发音稿和语速的录音。只换显示文字、位置或句间停顿也能复用。改过的发音稿重新合成，必要时用 `--retake` 明确指定重录编号。参考配置或模型有变化时重新配音。回听新旧句的衔接，别覆盖上一版。

## 把旁白放上时间线

```powershell
python -X utf8 "$pf" check edit.json --voice voice-v2/voice.json
python -X utf8 "$pf" build edit.json --voice voice-v2/voice.json --out rough-mambo
python -X utf8 "$pf" make edit.json --voice voice-v2/voice.json --out delivery-v2
```

`--voice` 会加入一条配音轨和对应字幕。保留原素材音量，已有对白时先把对应镜头音量设为 0，或将分离出的背景声放到独立轨。不要重复加入同一配音。旁白超过画面时长或字幕重叠时，调整画面留白、发音稿或时间后再导出。

新片也可以直接运行 `make edit.json --mambo lines.json --verify --out delivery-v1`。旁白放在 `narration/`，工程、成片和审片报告分别在 `project/`、`cut.mp4` 和 `qa/`。根据[剪辑单格式](production.md)和[字幕验收](finishing.md)检查结果。

## 换掉视频对白或只提取音轨

```powershell
python -X utf8 "$pf" mambo replace input.mp4 --background-volume 0.7 --voice-volume 1 --out dubbed-v1
python -X utf8 "$pf" mambo separate input.mp4 --out stems-v1
python -X utf8 "$pf" mambo transcribe input.mp4 --model small --out asr-v1
```

- `replace` 调用 MamboVideo，依次执行 UVR5 分离、Faster-Whisper 识别、GPT-SoVITS 合成、自然语速对齐和回混。输出 `dubbed.mp4`、`captions.srt`、`timing.json`、`voice.json` 和 `qa/`。保留 `work/` 才能引用分离轨和配音轨。长句可能推迟下一句，若超出片尾会留下时码和分段音频，请留足画面后再试。
- `separate` 输出 `stems/vocals.wav` 和 `stems/background.wav`。重叠人声、噪声较重的片段要听分离残留。
- `transcribe` 只输出转写与字幕，不合成语音。`lines.json` 可校对后作为发音稿。换声和转写默认中文，`--language auto` 可自动判断识别语言，配音仍使用中文模型。

每次使用新的输出目录。只分享约定的成片和字幕。工作目录含原声、文稿、日志和本机路径，请勿直接公开。
