"""Read-only review of a local film. Python 3.10+, FFmpeg and ffprobe on PATH.

Exit 0 includes creative review suggestions, 1 indicates a delivery fault and
2 indicates a usage, input or tooling failure. No external services are used.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
from html import unescape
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
VTT_STAMP = r"(?:(\d{2,}):)?([0-5]\d):([0-5]\d)\.(\d{3})"
VTT_TIMING = re.compile(rf"{VTT_STAMP}[ \t]+-->[ \t]+{VTT_STAMP}(?:[ \t]+[\w-]+:[^\s]+)*")
INLINE = re.compile(
    r"</?(?:c|b|i|u|v|lang|ruby|rt|font)(?:\.[^\s<>]+)*(?:[ \t][^<>]*)?>"
    rf"|<{VTT_STAMP}>", re.IGNORECASE
)
TOLERANCE_MS = 2


def millis(parts):
    h, m, s, ms = (int(field or 0) for field in parts)
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def plain(text):
    return " ".join(text.split())


def srt_review(path, duration, report):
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
        cues.append((start, end, n, plain(" ".join(lines[1:]))))
    last_end, last_id = -1, None
    for start, end, n, _ in sorted(cues):
        if start < last_end:
            errors.append(f"字幕第 {last_id} 和第 {n} 段重叠，始于 {start / 1000:.3f} 秒。")
        if end > last_end:
            last_end, last_id = end, n
    report["srt"] = {"file": path.name, "encoding": encoding, "cues": len(cues)}
    # Keep caption text in memory only, never include it in report.json.
    return [(start, end, text) for start, end, _, text in cues]


def same_time(a, b):
    return abs(a[0] - b[0]) <= TOLERANCE_MS and abs(a[1] - b[1]) <= TOLERANCE_MS


def same_text(srt, expected):
    return srt == expected or plain(unescape(INLINE.sub("", srt))) == expected


def vtt_review(path, srt, report):
    errors, cues = report["errors"], []
    text = path.read_text("utf-8-sig")
    blocks = re.split(r"\n[ \t]*\n+", text.strip())
    header = blocks[0].splitlines()
    if not header or not re.fullmatch(r"WEBVTT(?:[ \t].*)?", header[0]) or "-->" in blocks[0]:
        errors.append("WebVTT 文件头有误或缺少分隔空行。")
    for block in blocks[1:]:
        lines = block.strip().splitlines()
        if not lines or re.fullmatch(r"NOTE(?:[ \t].*)?", lines[0]):
            continue
        if lines[0].strip() in ("STYLE", "REGION") and "-->" not in block:
            continue
        if "-->" not in lines[0]:
            lines.pop(0)  # Optional cue identifier.
        match = VTT_TIMING.fullmatch(lines[0].strip()) if lines else None
        n = len(cues) + 1
        if not match or len(lines) < 2 or "-->" in "\n".join(lines[1:]):
            errors.append(f"WebVTT 第 {n} 条的时码、正文或分隔空行有误。")
            continue
        start, end = millis(match.groups()[:4]), millis(match.groups()[4:])
        body = plain(unescape(INLINE.sub("", " ".join(lines[1:]))))
        if end <= start or not body:
            errors.append(f"WebVTT 第 {n} 条的时长或正文无效。")
        cues.append((start, end, body))
    report["vtt"] = {"file": path.name, "cues": len(cues), "tolerance_ms": TOLERANCE_MS}
    if len(cues) != len(srt):
        errors.append(f"字幕条数不一致，WebVTT 有 {len(cues)} 条，SRT 有 {len(srt)} 条。")
    for n, (expected, actual) in enumerate(zip(cues, srt), 1):
        if not same_time(actual, expected):
            errors.append(f"WebVTT 与 SRT 第 {n} 条的时码不一致。")
        if not same_text(actual[2], expected[2]):
            errors.append(f"WebVTT 与 SRT 第 {n} 条的正文不一致。")


def voice_review(path, srt, report):
    """Match voice captions once each, allowing unrelated titles in the SRT."""
    errors = report["errors"]
    data = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(data, dict):
        errors.append("配音清单应为 JSON 对象。")
        return
    rows = data.get("captions") or data.get("lines") or data.get("segments")
    if not isinstance(rows, list) or not rows:
        errors.append("配音清单中没有可核对的字幕。")
        return
    starts = [cue[0] for cue in srt]
    texts = {cue[2] for cue in srt}
    used = set()
    for n, row in enumerate(rows, 1):
        if isinstance(row, dict):
            # 'spoken' can contain pronunciation hints that should never appear on screen.
            row = [row.get("at", row.get("start")), row.get("end"), row.get("text")]
        if not isinstance(row, list) or len(row) < 3 or not isinstance(row[2], str) or not plain(row[2]):
            errors.append(f"配音清单第 {n} 句缺少有效字幕。")
            continue
        if not all(type(t) in (float, int) and 0 <= t < 1e10 for t in row[:2]):
            errors.append(f"配音清单第 {n} 句的时间无效。")
            continue
        start, end = (round(t * 1000) for t in row[:2])
        if end <= start:
            errors.append(f"配音清单第 {n} 句的结束时间须晚于开始时间。")
            continue
        text = plain(row[2])
        first = bisect_left(starts, start - TOLERANCE_MS)
        last = bisect_left(starts, start + TOLERANCE_MS + 1)
        candidates = [i for i in range(first, last) if i not in used and same_time(srt[i], (start, end))]
        match = next((i for i in candidates if same_text(srt[i][2], text)), None)
        if match is not None:
            used.add(match)
        elif candidates:
            errors.append(f"第 {n} 句配音与 SRT 在 {start / 1000:.3f} 秒的正文不一致。")
        elif text in texts:
            errors.append(f"第 {n} 句配音与 SRT 的时码不一致，预期从 {start / 1000:.3f} 秒开始。")
        else:
            errors.append(f"SRT 缺少第 {n} 句配音字幕，预期从 {start / 1000:.3f} 秒开始。")
    report["voice_json"] = {"file": path.name, "cues": len(rows), "matched": len(used),
                            "tolerance_ms": TOLERANCE_MS}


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
        cues = srt_review(srt, duration, report)
        if getattr(args, "vtt", None):
            vtt_review(args.vtt, cues, report)
        if getattr(args, "voice_json", None):
            voice_review(args.voice_json, cues, report)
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
    parser.add_argument("--vtt", metavar="FILE", help="与 --srt 核对 WebVTT 条数、时码和正文")
    parser.add_argument("--voice-json", metavar="FILE", help="核对 --srt 是否包含配音清单中的每句字幕")
    args = parser.parse_args()
    if (args.vtt or args.voice_json) and not args.srt:
        parser.error("--vtt 和 --voice-json 均需搭配 --srt 使用。")
    if args.expected is not None and not seconds(args.expected):
        parser.error("--expected 必须是正数。")
    try:
        source = local_path(args.file)
        srt = local_path(args.srt) if args.srt else None
        args.vtt = local_path(args.vtt) if args.vtt else None
        args.voice_json = local_path(args.voice_json) if args.voice_json else None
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
