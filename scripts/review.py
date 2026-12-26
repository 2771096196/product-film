"""Read-only review of a local film. Python 3.10+, FFmpeg and ffprobe on PATH.

Exit 0 includes creative review suggestions, 1 indicates a delivery fault and
2 indicates a usage, input or tooling failure. No external services are used.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from fractions import Fraction


def seconds(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def local_path(name, *, output=False):
    path = Path(name).expanduser().absolute()
    if "://" in name or str(path).startswith(("//", "\\\\")):
        raise ValueError("请使用本机文件路径。")
    if output:
        if os.path.lexists(path):
            raise ValueError("输出目录已存在，请换一个新目录。")
    elif not path.is_file():
        raise ValueError(f"找不到本机文件 {path.name}")
    return path


def run(tool, source, *args):
    binary = shutil.which(tool)
    if not binary:
        raise RuntimeError(f"在 PATH 中找不到 {tool}")
    opts = ["-nostdin", "-nostats", "-xerror", "-n"] if tool == "ffmpeg" else ["-v", "error"]
    env = {**os.environ, "LC_ALL": "C", "AV_LOG_FORCE_NOCOLOR": "1"}
    env.pop("FFREPORT", None)
    result = subprocess.run(
        [binary, "-hide_banner", *opts, "-protocol_whitelist", "file", "-i", str(source), *args],
        stdin=subprocess.DEVNULL, capture_output=True, env=env,
    )
    log = result.stderr.decode("utf-8", "replace")
    if result.returncode:
        raise RuntimeError(f"{tool} 执行失败。{log.strip()[-700:].replace(str(source), source.name)}")
    return result.stdout, log


def probe(source):
    data, _ = run(
        "ffprobe", source, "-of", "json", "-show_entries",
        "format=format_name,duration,size,bit_rate:"
        "stream=index,codec_type,codec_name,width,height,pix_fmt,avg_frame_rate,r_frame_rate,"
        "start_time,duration,channels,channel_layout,sample_rate,nb_frames,bit_rate:"
        "stream_disposition=default,attached_pic:stream_side_data=rotation",
    )
    info = json.loads(data)
    streams = [s for s in info.get("streams", []) if s.get("codec_type") in ("video", "audio")]

    def primary(kind):
        tracks = [s for s in streams if s["codec_type"] == kind
                  and not s.get("disposition", {}).get("attached_pic")]
        return max(tracks, key=lambda s: s.get("disposition", {}).get("default", 0), default=None)

    return info.get("format", {}), streams, primary("video"), primary("audio")


def interval_log(log, kind, duration):
    # Detectors may report a start with no end for a hold through the last frame.
    intervals = []
    start = None
    for event, stamp in re.findall(rf"\b{kind}_(start|end):\s*([-+.\deE]+)", log):
        if event == "start":
            start = max(0.0, float(stamp))
        elif start is not None:
            # AAC decoders can emit a few milliseconds of padding after the track.
            intervals.append((start, min(duration, float(stamp))))
            start = None
    if start is not None:
        intervals.append((start, duration))
    return [{"start": round(a, 3), "end": round(b, 3)} for a, b in intervals if b > a]


def video_review(source, stream, duration, out, report):
    # Feed the detectors every decoded frame. Only the JPEG branch is sampled.
    grid = "4x3" if stream["width"] >= stream["height"] else "6x2"
    graph = (
        f"[0:{stream['index']}]setpts=PTS-STARTPTS,"
        "blackdetect=d=0.25:pic_th=0.98:pix_th=0.10,freezedetect=n=-60dB:d=2,"
        "split=2[check][thumbs];"
        f"[thumbs]fps=12/{duration:.9f},"
        "scale=w='max(2,2*trunc(min(360,320*dar)/2))':h='max(2,2*trunc(min(320,360/dar)/2))',"
        f"setsar=1,tile={grid}:padding=3:margin=3:color=0x17202b[sheet]"
    )
    jpg, log = run(
        "ffmpeg", source, "-filter_complex", graph, "-map", "[check]", "-f", "null", "-",
        "-map", "[sheet]", "-frames:v", "1", "-c:v", "mjpeg", "-q:v", "3",
        "-f", "image2pipe", "pipe:1",
    )
    if not jpg.startswith(b"\xff\xd8") or not jpg.endswith(b"\xff\xd9"):
        raise RuntimeError("没有得到完整的抽帧图，请检查视频能否解码。")
    with (out / "contact.jpg").open("xb") as file:
        file.write(jpg)
    report["contact"] = {"file": "contact.jpg", "grid": grid, "order": "row-major"}
    for kind in ("black", "freeze"):
        report["candidates"][kind] = interval_log(log, kind, duration)


def audio_review(source, stream, duration, report):
    _, log = run(
        "ffmpeg", source, "-map", f"0:{stream['index']}", "-af",
        "asetpts=PTS-STARTPTS,silencedetect=n=-45dB:d=1,ebur128=peak=true:framelog=verbose",
        "-f", "null", "-",
    )
    report["candidates"]["silence"] = interval_log(log, "silence", duration)

    def metric(label):
        hits = re.findall(rf"^\s*{label}:\s+([+\-\d.]+|-?inf)\s", log, re.M)
        if not hits:
            raise RuntimeError(f"无法读取 EBU R128 的 {label} 测量结果。")
        value = float(hits[-1])
        return value if math.isfinite(value) else None

    loudness, peak = metric("I"), metric("Peak")
    report["audio"] = {
        "stream_index": stream["index"], "integrated_lufs": loudness,
        "loudness_range_lu": metric("LRA"), "true_peak_dbtp": peak,
    }
    if peak is None or loudness is None or loudness <= -70:
        report["warnings"].append("请回听音轨，未测到有效响度。")
    elif peak > -1:
        report["warnings"].append("真峰值高于 -1 dBTP，请回听音量较大的片段。")


STAMP = r"(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{3})"
TIMING = re.compile(rf"{STAMP}[ \t]*-->[ \t]*{STAMP}(?:[ \t]+X1:.*)?")


def srt_review(path, duration, report):
    def millis(parts):
        h, m, s, ms = map(int, parts)
        return ((h * 60 + m) * 60 + s) * 1000 + ms

    data = path.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError:
        encoding = "gb18030"
        text = data.decode(encoding)
    errors, cues = report["errors"], []
    for n, block in enumerate(re.split(r"\n[ \t]*\n+", text.replace("\r\n", "\n").strip()), 1):
        lines = block.strip().splitlines()
        if lines and lines[0].strip().isdigit():
            lines.pop(0)
        match = TIMING.fullmatch(lines[0].strip()) if lines else None
        if not match or len(lines) < 2 or any("-->" in line for line in lines[1:]):
            errors.append(f"第 {n} 段字幕的时间、正文或分隔空行有误。")
            continue
        start, end = millis(match.groups()[:4]), millis(match.groups()[4:])
        if end <= start:
            errors.append(f"第 {n} 段字幕结束时间须晚于开始时间。")
        if end > round(duration * 1000):
            errors.append(f"第 {n} 段字幕到 {end / 1000:.3f} 秒，超出画面时长 {duration:.3f} 秒。")
        if cues and start < cues[-1][0]:
            errors.append(f"第 {n} 段字幕起始时间早于上一段。")
        cues.append((start, end, n))
    last_end, last_id = -1, None
    for start, end, n in sorted(cues):
        if start < last_end:
            errors.append(f"字幕第 {last_id} 和第 {n} 段重叠，始于 {start / 1000:.3f} 秒。")
        if end > last_end:
            last_end, last_id = end, n
    report["srt"] = {"file": path.name, "encoding": encoding, "cues": len(cues)}


def review(args, source, out, srt, report):
    fmt, streams, video, audio = probe(source)
    report.update(format=fmt, streams=streams)
    if args.audio and not audio:
        report["errors"].append("要求有声音，但文件没有音轨。")
    elif not audio:
        report["warnings"].append("文件没有音轨。")
    if not video:
        report["errors"].append("没有可播放的视频轨。")
        return
    duration = seconds(video.get("duration")) or seconds(fmt.get("duration"))
    if not duration:
        report["errors"].append("无法确定画面时长。")
        return
    report.update(duration_seconds=duration, video_stream_index=video["index"])
    if args.expected is not None:
        try:
            frame = float(1 / Fraction(video["avg_frame_rate"]))
        except (ValueError, KeyError, ZeroDivisionError):
            frame = 0
        delta, tolerance = round(duration - args.expected, 6), max(0.1, frame)
        report.update(delta_seconds=delta, tolerance_seconds=tolerance)
        if abs(delta) > tolerance:
            direction = "长" if delta > 0 else "短"
            report["errors"].append(f"画面比目标时长{direction} {abs(delta):.3f} 秒，超出容差。")
    if srt:
        srt_review(srt, duration, report)
    video_review(source, video, duration, out, report)
    if audio:
        audio_review(source, audio, seconds(audio.get("duration")) or duration, report)
    for kind, label in (("black", "黑场"), ("freeze", "定格"), ("silence", "静音")):
        hits = report["candidates"].get(kind, [])
        if hits:
            report["warnings"].append(f"发现 {len(hits)} 段疑似{label}，请按时间复看。")


def main():
    if os.name == "nt":
        for output in (sys.stdout, sys.stderr):
            if not output.isatty() and hasattr(output, "reconfigure"):
                output.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="本机检查成片，生成 report.json 和 contact.jpg。")
    parser.add_argument("file", metavar="FILE")
    parser.add_argument("--out", required=True, metavar="NEW_DIRECTORY", help="必须为新目录")
    parser.add_argument("--expected", metavar="SECONDS", type=float, help="目标画面时长（秒）")
    parser.add_argument("--audio", action="store_true", help="缺少音轨按错误处理")
    parser.add_argument("--srt", metavar="FILE", help="独立 SRT 字幕文件")
    args = parser.parse_args()
    if args.expected is not None and not seconds(args.expected):
        parser.error("--expected 必须是正数。")
    try:
        source = local_path(args.file)
        srt = local_path(args.srt) if args.srt else None
        out = local_path(args.out, output=True)
        out.mkdir(parents=True, exist_ok=False)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    report = {
        "file": source.name, "audio_required": args.audio, "expected_seconds": args.expected,
        "audio": None, "srt": None, "contact": None, "candidates": {}, "errors": [], "warnings": [],
    }
    try:
        review(args, source, out, srt, report)
        code = int(bool(report["errors"]))
    except (OSError, ValueError, RuntimeError) as error:
        report["errors"].append(str(error))
        code = 2
    report["exit_code"] = code
    report["status"] = ("warn" if report["warnings"] else "pass", "fail", "error")[code]
    try:
        with (out / "report.json").open("x", encoding="utf-8") as file:
            json.dump(report, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
    except OSError as error:
        parser.error(str(error))
    print(f"{report['status']}  {out / 'report.json'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
