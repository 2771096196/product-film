"""Turn per-line local TTS recordings into a sample-aligned voice track and captions."""
from __future__ import annotations

from array import array
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import wave


def _read(path: Path) -> tuple[int, array]:
    try:
        with wave.open(str(path), "rb") as wav:
            if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getcomptype() != "NONE":
                raise ValueError(f"{path.name} 需要 16 位单声道 PCM WAV。")
            rate, count = wav.getframerate(), wav.getnframes()
            data = wav.readframes(count)
    except (wave.Error, EOFError) as exc:
        raise ValueError(f"{path.name} 的 WAV 文件头无效。") from exc
    if not count or len(data) != 2 * count:
        raise ValueError(f"{path.name} 为空或录音不完整。")
    samples = array("h", data)
    if sys.byteorder != "little":
        samples.byteswap()
    if max(samples) == min(samples):
        raise ValueError(f"{path.name} 只有静音或恒定电平，请重新合成这句。")
    return rate, samples


def _tighten(samples: array, rate: int) -> array:
    """Drop only the middle of long quiet gaps. Never stretch speech or pad a short pause."""
    step = max(1, round(rate * 0.005))
    peak = max(max(samples), -min(samples))
    threshold = min(48, peak * 0.01)
    first, last = None, 0
    kept = array("h")
    left = 0
    for start in range(0, len(samples), step):
        block = samples[start:start + step]
        if max(max(block), -min(block)) <= threshold:
            continue
        if first is None:
            first = start
            left = max(0, first - round(rate * 0.06))
        elif start - last >= round(rate * 0.30):
            kept.extend(samples[left:last + round(rate * 0.10)])
            left = start - round(rate * 0.08)
        last = start + len(block)
    kept.extend(samples[left:last + round(rate * 0.15)])
    return kept


def _stamp(t: float) -> str:
    seconds, ms = divmod(round(t * 1000), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def _seconds(value, label):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{label} 需要非负秒数。")
    return value


def build_tracks(out: Path, lines: list[dict], gap: float = 0.22, tighten: bool = True) -> dict:
    """Read raw/<id>.wav in script order. Publish the manifest only after all clips pass."""
    out = Path(out)
    _seconds(gap, "句间间隔")
    if not lines:
        raise ValueError("请至少提供一句旁白。")
    for name in ("clips", "voice.wav", "captions.srt", "voice.json"):
        if os.path.lexists(out / name):
            raise FileExistsError(f"{name} 已存在，请更换输出目录。")
    rows, captions, srt = [], [], []
    ids = set()
    cursor = 0
    with tempfile.TemporaryDirectory(dir=out, prefix=".voice-") as temp:
        work = Path(temp)
        (work / "clips").mkdir()
        with wave.open(str(work / "voice.wav"), "wb") as track:
            # Set a valid format before validation so closing the WAV cannot mask input errors.
            track.setparams((1, 2, 32000, 0, "NONE", ""))
            for index, line in enumerate(lines, 1):
                uid, text = line["id"], line["text"]
                if (not isinstance(uid, str) or not re.fullmatch(r"[\w-]+", uid)
                        or uid.casefold() in ids
                        or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[1-9¹²³]", uid, re.I)):
                    raise ValueError(f"第 {index} 句编号无效或重复，请使用独立的文件名。")
                ids.add(uid.casefold())
                if not isinstance(text, str) or not text.strip() or text.splitlines() != [text]:
                    raise ValueError(f"{uid} 的字幕需要一行非空文字。")
                hz, samples = _read(out / "raw" / f"{uid}.wav")
                if index == 1:
                    rate = hz
                    track.setframerate(rate)
                elif hz != rate:
                    raise ValueError(f"{uid} 的采样率为 {hz} Hz，请与首句的 {rate} Hz 保持一致。")
                if tighten:
                    samples = _tighten(samples, rate)
                if line.get("at") is None:
                    start = cursor + (round(gap * rate) if rows else 0)
                else:
                    start = round(_seconds(line["at"], f"{uid}.at") * rate)
                if start < cursor:
                    raise ValueError(f"{uid} 与上一句 {rows[-1]['id']} 重叠，最早可在 {cursor / rate:.6f} 秒开始。")
                end = start + len(samples)
                if 2 * end + 36 > 0xFFFFFFFF:
                    raise ValueError("合成音轨超出 WAV 容量，请检查开始时间或拆分文稿。")
                a, b = start / rate, end / rate
                if round(b * 1000) <= round(a * 1000):
                    raise ValueError(f"{uid} 太短，无法生成有效字幕。")
                rms = math.sqrt(sum(v * v for v in samples) / len(samples))
                peak = max(max(samples), -min(samples))
                src = f"clips/{uid}.wav"
                rows.append(dict(id=uid, text=text, spoken=line.get("spoken", text), at=a, end=b,
                                 duration=len(samples) / rate, rms_db=round(20 * math.log10(rms / 32768), 2),
                                 peak_db=round(20 * math.log10(peak / 32768), 2), src=src))
                captions.append([a, b, text])
                srt.append(f"{index}\n{_stamp(a)} --> {_stamp(b)}\n{text}\n\n")
                if sys.byteorder != "little":
                    samples.byteswap()
                pcm = samples.tobytes()
                with wave.open(str(work / src), "wb") as clip:
                    clip.setparams((1, 2, rate, 0, "NONE", ""))
                    clip.writeframes(pcm)
                while cursor < start:
                    count = min(start - cursor, 65536)
                    track.writeframesraw(bytes(count * 2))
                    cursor += count
                track.writeframesraw(pcm)
                cursor = end
        result = dict(duration=cursor / rate, audio=[dict(id="MamboVoice", src="voice.wav", at=0)],
                      captions=captions, lines=rows)
        (work / "clips").rename(out / "clips")
        with (work / "voice.wav").open("rb") as src_file, (out / "voice.wav").open("xb") as dst:
            shutil.copyfileobj(src_file, dst)
        with (out / "captions.srt").open("x", encoding="utf8", newline="\n") as f:
            f.write("".join(srt))
        with (out / "voice.json").open("x", encoding="utf8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
    return result
