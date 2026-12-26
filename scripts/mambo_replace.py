"""Run MamboVideo's local pipeline synchronously with the MamboTTS Python."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import wave


def probe(path, ffprobe):
    cmd = [str(ffprobe), "-v", "error", "-protocol_whitelist", "file",
           "-show_entries", "stream=codec_type:stream_disposition=attached_pic",
           "-of", "json", str(path)]
    proc = subprocess.run(cmd, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise ValueError(f"无法读取 {path.name}，请检查文件和编码。")
    streams = json.loads(proc.stdout).get("streams", [])
    kinds = {s["codec_type"] for s in streams if not s.get("disposition", {}).get("attached_pic")}
    if not {"audio", "video"} <= kinds:
        raise ValueError(f"{path.name} 必须同时包含画面和音轨。")


def stamp(seconds):
    minutes, ms = divmod(round(seconds * 1000), 60_000)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{ms // 1000:02},{ms % 1000:03}"


def write_timing(job, out):
    """Reconstruct natural-speed placement from the actual fitted clips, not ASR end times."""
    transcript = json.loads((job / "transcript.json").read_text("utf8"))
    voice = job / "mambo_voice_timeline.wav"
    with wave.open(str(voice), "rb") as track:
        rate, limit = track.getframerate(), track.getnframes()
    rows, cues, cursor = [], [], 0
    clips = sorted(enumerate(transcript["segments"], 1), key=lambda pair: pair[1]["start"])
    for index, segment in clips:
        text = " ".join(segment["text"].split())
        start, end = float(segment["start"]), float(segment["end"])
        if not text or min(limit / rate, end) <= max(0, start):
            continue
        path = job / "segments" / f"{index:04d}_fitted.wav"
        with wave.open(str(path), "rb") as clip:
            if clip.getframerate() != rate:
                raise ValueError(f"配音片段 {index} 的采样率与配音轨不一致。")
            first = max(cursor, round(start * rate))
            cursor = first + clip.getnframes()
        # MamboVideo appends 80 ms of silence to every fitted clip.
        last = cursor - round(0.08 * rate)
        rows.append({"id": f"Mambo{index:04d}", "text": text, "spoken": text,
                     "source_start": start, "source_end": end, "src": path.relative_to(out).as_posix(),
                     "at": first / rate, "start": first / rate, "end": last / rate,
                     "duration": (last - first) / rate})
        cues.append(f"{len(rows)}\n{stamp(first / rate)} --> {stamp(last / rate)}\n{text}\n")
    if not rows:
        raise ValueError("没有可交付的配音片段。")
    overrun = max(0.0, rows[-1]["end"] - limit / rate)
    timing = {"language": transcript.get("language"), "duration": limit / rate,
              "work": job.relative_to(out).as_posix(), "overrun_seconds": overrun, "segments": rows}
    with (out / "timing.json").open("x", encoding="utf8") as f:
        json.dump(timing, f, ensure_ascii=False, indent=2, allow_nan=False)
    if overrun > 0:
        raise ValueError(f"配音超出片尾 {overrun:.3f} 秒，已保留分段音频和时码。请延长画面后重试。")
    with (out / "captions.srt").open("x", encoding="utf8") as f:
        f.write("\n".join(cues))
    manifest = {
        "duration": limit / rate,
        "audio": [{"id": "MamboVoice", "src": voice.relative_to(out).as_posix(), "at": 0}],
        "captions": [[row["start"], row["end"], row["text"]] for row in rows],
        "lines": rows,
    }
    with (out / "voice.json").open("x", encoding="utf8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2, allow_nan=False)


def replace(args):
    home, source, out = (p.expanduser().resolve() for p in (args.home, args.source, args.out))
    if not (home / "mambo_video.py").is_file() or not (home / "project_paths.py").is_file():
        raise ValueError("--home 需要指向已安装的 MamboVideo 源码目录。")
    if not source.is_file() or str(source).startswith(("//", "\\\\")):
        raise ValueError("请提供本机视频文件。")
    if not 0 <= args.background_volume <= 2 or not 0 < args.voice_volume <= 2:
        raise ValueError("音量应在 0 到 2 之间，配音音量需大于 0。")
    work, final = out / "work", out / "dubbed.mp4"
    if any(os.path.lexists(p) for p in (work, final, out / "captions.srt", out / "timing.json", out / "voice.json")):
        raise ValueError("目标位置已有文件，请选择新的输出目录。")
    os.environ.update(MAMBO_VIDEO_WORK_HOME=str(work), MAMBO_API_URL="http://127.0.0.1:9880",
                      NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1",
                      HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", TRANSFORMERS_OFFLINE="1",
                      PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    sys.path.insert(0, str(home))
    from project_paths import ASR_MODELS, FFPROBE, GSV_ROOT
    from mambo_video import PipelineWorker

    model = ASR_MODELS / ("faster-whisper-" + args.model)
    for name in ("model.bin", "config.json", "tokenizer.json"):
        if not (model / name).is_file():
            raise ValueError(f"请先准备本地识别模型 {model.name}，缺少 {name}。")
    if not (GSV_ROOT / "tools/uvr5/uvr5_weights/HP2_all_vocals.pth").is_file():
        raise ValueError("缺少 UVR5 人声分离模型 HP2_all_vocals.pth。")
    probe(source, FFPROBE)
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 9880)) == 0:
            raise RuntimeError("本机 9880 端口正在使用，请等配音引擎空闲后重试。")
    work.mkdir(parents=True)
    pending = work / "render.mp4"
    worker = PipelineWorker(input_video=source, output_video=pending, asr_model=args.model,
                            language=args.language, keep_background=args.background_volume > 0,
                            background_volume=args.background_volume, voice_volume=args.voice_volume,
                            keep_work=True)
    result = []
    worker.progress_changed.connect(lambda n, step: print(f"{n}% {step}", flush=True))
    worker.completed.connect(lambda ok, path, message: result.append((ok, message)))
    with (work / "pipeline.log").open("x", encoding="utf8") as log:
        def record(line):
            # Another job may have started during separation or recognition.
            # The worker announces reuse before sending the first line of speech.
            if "直接复用" in line and not worker.engine_owned:
                worker.cancel()
                line = "9880 端口已被其他任务占用，已取消本次配音。"
            print(line, file=log, flush=True)

        worker.log_message.connect(record)
        try:
            worker.run()
        except KeyboardInterrupt:
            worker.cancel()
            raise
    if not result or not result[0][0]:
        detail = result[0][1].splitlines()[0] if result and result[0][1] else "换声未完成。"
        raise RuntimeError(f"{detail} 详情见 {work / 'pipeline.log'}")
    probe(pending, FFPROBE)
    write_timing(worker.work_dir, out)
    # The upstream encoder uses -y, so only give it a fresh staging path.
    if os.name == "nt":
        pending.rename(final)  # Windows refuses to replace an existing destination.
    else:
        os.link(pending, final)
        pending.unlink()
    print("已生成", final)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--home", type=Path, required=True, help="MamboVideo 目录")
    cli.add_argument("--source", type=Path, required=True, help="带对白的视频")
    cli.add_argument("--out", type=Path, required=True, help="新输出目录")
    cli.add_argument("--model", choices=("small", "medium", "large-v3-turbo"), default="large-v3-turbo")
    cli.add_argument("--language", choices=("zh", "auto"), default="zh")
    cli.add_argument("--background-volume", type=float, default=1.0)
    cli.add_argument("--voice-volume", type=float, default=1.0)
    try:
        replace(cli.parse_args())
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, wave.Error, subprocess.TimeoutExpired) as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
