"""Local MamboVideo / MamboTTS integration. Models and user settings stay outside the skill."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys

from mambo_tracks import build_tracks

SCRIPTS = Path(__file__).resolve().parent
CONFIG = Path.home() / ".config" / "product-film" / "mambo.json"
MODELS = ("large-v3-turbo", "medium", "small")


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def save(path, obj):
    with path.open("x", encoding="utf8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def local(path):
    p = Path(path).expanduser()
    if "://" in str(path) or str(p).startswith(("//", "\\\\")):
        raise ValueError("请使用本机路径。")
    return p.resolve()


def paths():
    config = read(CONFIG) if CONFIG.is_file() else {}
    home = os.environ.get("MAMBO_VIDEO_HOME") or config.get("home")
    if not home:
        raise ValueError("请先运行 mambo configure --home <MamboVideo 目录>。")
    home = local(home)
    tts = local(os.environ.get("MAMBO_TTS_HOME") or config.get("tts") or home.parent / "MamboTTS")
    models = local(os.environ.get("MAMBO_MODELS_HOME") or tts / "models")
    gsv = local(os.environ.get("GPT_SOVITS_HOME") or tts / "GPT-SoVITS")
    return dict(home=home, tts=tts, gsv=gsv, app=tts / ".venv/Scripts/python.exe",
                engine=gsv / "runtime/python.exe", tasks=home / "engine_tasks.py",
                asr=local(os.environ.get("MAMBO_ASR_MODELS_HOME") or models / "asr"),
                uvr=gsv / "tools/uvr5/uvr5_weights/HP2_all_vocals.pth",
                gpt=local(os.environ.get("MAMBO_GPT_MODEL") or models / "manbo-e10.ckpt"),
                sovits=local(os.environ.get("MAMBO_SOVITS_MODEL") or models / "manbo_e8_s168.pth"),
                ref=local(os.environ.get("MAMBO_REFERENCE_AUDIO") or models / "refer.wav"))


def components(p):
    files = {"视频工具": p["home"] / "mambo_video.py", "路径配置": p["home"] / "project_paths.py",
             "桌面 Python": p["app"], "推理 Python": p["engine"], "引擎脚本": p["gsv"] / "api.py",
             "任务脚本": p["tasks"], "GPT": p["gpt"], "SoVITS": p["sovits"],
             "参考音频": p["ref"], "UVR5": p["uvr"]}
    checks = {label: f.is_file() and f.stat().st_size > 0 for label, f in files.items()}
    for model in MODELS:
        folder = p["asr"] / ("faster-whisper-" + model)
        checks[model] = all((folder / n).is_file() and (folder / n).stat().st_size
                            for n in ("model.bin", "config.json", "tokenizer.json"))
    for name in ("ffprobe", "ffmpeg"):
        checks[name] = bool(shutil.which(name))
    return checks


def check(p, action, model, verify=False):
    checks = components(p)
    needs = {"推理 Python", "路径配置", "ffmpeg", "ffprobe"}
    if action in ("say", "replace", "doctor"):
        needs.update(("桌面 Python", "视频工具", "引擎脚本", "GPT", "SoVITS", "参考音频"))
        with socket.socket() as sock:
            sock.settimeout(1)
            checks["9880 空闲"] = sock.connect_ex(("127.0.0.1", 9880)) != 0
        needs.add("9880 空闲")
    if action in ("replace", "separate", "doctor"):
        needs.update(("UVR5", "任务脚本"))
    if action in ("replace", "transcribe", "doctor") or verify:
        needs.update(("任务脚本", model))
    if action == "doctor":
        print("已检测到", "、".join(k for k, ok in checks.items() if ok))
        optional = [m for m in MODELS if not checks[m] and m != model]
        if optional:
            print("未安装的可选识别模型", "、".join(optional))
    missing = sorted(n for n in needs if not checks[n])
    if missing:
        raise ValueError("请检查 " + "、".join(missing) + "。详见 references/mambo.md。")


def configure(args):
    home = local(args.home)
    tts = local(args.tts or home.parent / "MamboTTS")
    if not all((home / n).is_file() for n in ("mambo_video.py", "project_paths.py", "engine_tasks.py")):
        raise ValueError("--home 应指向包含 mambo_video.py 的 MamboVideo 目录。")
    if not tts.is_dir():
        raise ValueError("请用 --tts 指定 MamboTTS 目录。")
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    value = {"home": str(home), "tts": str(tts)}
    if CONFIG.exists() and read(CONFIG) == value:
        print("已配置本地曼波。")
        return
    if CONFIG.exists() and not args.replace:
        raise ValueError("已有路径配置。确认要替换时加 --replace。")
    temp = CONFIG.with_suffix(f".{os.getpid()}.tmp")
    save(temp, value)
    temp.replace(CONFIG)
    print("已记录本机目录。运行 mambo doctor 检查模型。")


def parse_lines(doc, speed):
    if not isinstance(doc, list) or not doc:
        raise ValueError("旁白稿应为非空列表。")
    seen, lines = set(), []
    for i, row in enumerate(doc, 1):
        if isinstance(row, str):
            row = {"text": row}
        if not isinstance(row, dict) or set(row) - {"id", "text", "spoken", "speed", "at"}:
            raise ValueError(f"第 {i} 句有未知字段。")
        uid = row.get("id", f"L{i:04d}")
        if (not isinstance(uid, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,50}", uid)
                or uid.casefold() in seen or re.fullmatch("CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", uid, re.I)):
            raise ValueError(f"第 {i} 句编号无效或重复。")
        seen.add(uid.casefold())
        text = row.get("text")
        spoken = row.get("spoken", text)
        for s in (text, spoken):
            if not isinstance(s, str) or not s.strip() or len(s.splitlines()) != 1 or "\0" in s:
                raise ValueError(f"{uid} 需要非空单行字幕和发音稿。")
        if not re.search(r"\w", spoken):
            raise ValueError(f"{uid} 缺少可读文字。")
        rate = row.get("speed", speed)
        if type(rate) not in (float, int) or not 0.5 <= rate <= 2:
            raise ValueError(f"{uid} 的 speed 应在 0.5 到 2 之间。")
        item = dict(id=uid, text=text.strip(), spoken=spoken.strip(), speed=rate)
        if "at" in row:
            at = row["at"]
            if type(at) not in (float, int) or not math.isfinite(at) or at < 0:
                raise ValueError(f"{uid} 的 at 应为非负秒数。")
            item["at"] = at
        lines.append(item)
    return lines


def read_script(source):
    if source.suffix.lower() == ".json":
        return read(source)
    return [s.strip() for s in source.read_text("utf-8-sig").splitlines() if s.strip()]


def env_for(p):
    env = dict(os.environ, MAMBO_TTS_HOME=str(p["tts"]), MAMBO_API_URL="http://127.0.0.1:9880",
               MAMBO_VIDEO_HOME=str(p["home"]), HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
               TRANSFORMERS_OFFLINE="1", HF_DATASETS_OFFLINE="1", PYTHONUTF8="1",
               NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1",
               PYTHONDONTWRITEBYTECODE="1")
    for k in ("PYTHONHOME", "PYTHONPATH", "FFREPORT"):
        env.pop(k, None)
    return env


def invoke(p, script, *args, gpu=False):
    exe = p["engine"] if gpu else p["app"]
    subprocess.run([str(exe), "-X", "utf8", "-B", "-u", str(script), *map(str, args)],
                   env=env_for(p), cwd=p["gsv"] if gpu else p["home"], check=True)


def signature(p):
    # Changes of model, reference clip or reference wording invalidate reuse.
    key = hashlib.sha256()
    for name in ("sovits", "gpt", "ref"):
        path = p[name]
        key.update(str((path, path.stat().st_size, path.stat().st_mtime_ns)).encode())
    key.update((p["home"] / "project_paths.py").read_bytes())
    key.update(os.getenv("MAMBO_REFERENCE_TEXT", "").encode())
    return key.hexdigest()


def say(out, lines, gap=0.22, tighten=True, reuse=None, retake=(), verify=False, model=MODELS[0]):
    p = paths()
    if not math.isfinite(gap) or not 0 <= gap <= 3600:
        raise ValueError("请检查句间间隔。")
    if set(retake) - {r["id"] for r in lines} or (retake and not reuse):
        raise ValueError("--retake 需要 --reuse 和有效的分句编号。")
    check(p, "say", model, verify)
    voice_key = signature(p)
    old = {}
    if reuse:
        reuse = local(reuse)
        if read(reuse / "settings.json")["voice_key"] != voice_key:
            raise ValueError("模型或参考配置已变化。请移除 --reuse 后重新配音。")
        old = {r["id"]: r for r in read(reuse / "script.json")}
    out.mkdir(parents=True, exist_ok=False)
    raw = out / "raw"
    raw.mkdir()
    save(out / "script.json", lines)
    save(out / "settings.json", dict(voice_key=voice_key, gap=gap, tighten=tighten))
    kept = []
    for row in lines:
        uid = row["id"]
        prev = old.get(uid)
        if not prev or uid in retake or any(prev.get(k) != row[k] for k in ("speed", "spoken")):
            continue
        src = reuse / "raw" / (uid + ".wav")
        if src.is_file() and not src.is_symlink():
            shutil.copyfile(src, raw / src.name)
            kept.append(uid)
    if kept:
        print(f"复用 {len(kept)} 句，合成 {len(lines) - len(kept)} 句。", flush=True)
    if len(kept) != len(lines):
        invoke(p, SCRIPTS / "mambo_say.py", p["home"], out)
    data = build_tracks(out, lines, gap, tighten)
    if verify:
        invoke(p, SCRIPTS / "mambo_readback.py", out,
               p["asr"] / ("faster-whisper-" + model), gpu=True)
    print(f"已完成 {len(lines)} 句，共 {data['duration']:.2f} 秒。", out / "voice.wav", flush=True)
    return out / "voice.json"


def extract(p, source, out, args):
    wav = out / "source.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-nostdin", "-n", "-protocol_whitelist", "file",
                    "-i", str(source), "-map", "0:a:0", "-vn", "-ac", "2", "-ar", "44100",
                    "-c:a", "pcm_s16le", str(wav)], check=True, env=env_for(p))
    if args.action == "separate":
        invoke(p, p["tasks"], "separate", "--input", wav, "--output-dir", out / "stems",
               "--result-json", out / "stems.json", gpu=True)
        print("已分离人声和背景声。", out / "stems")
        return
    target = out / "transcript.json"
    invoke(p, p["tasks"], "transcribe", "--input", wav, "--output-json", target,
           "--model", args.model, "--language", args.language, gpu=True)
    from assemble import stamp
    cues, prompt = [], []
    for i, s in enumerate(read(target)["segments"], 1):
        start, end, text = s["start"], s["end"], " ".join(s["text"].split())
        interval = f"{stamp(start)} --> {stamp(end)}".replace(".", ",")
        cues.append(f"{i}\n{interval}\n{text}\n\n")
        prompt.append({"id": f"L{i:04d}", "text": text, "at": start})
    if not cues:
        raise ValueError("没有识别到清晰对白。")
    (out / "captions.srt").write_text("".join(cues), encoding="utf8")
    save(out / "lines.json", prompt)
    print(f"识别到 {len(cues)} 句。", out / "captions.srt")


def run(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    cfg = modes.add_parser("configure", help="记录本地工具位置")
    cfg.add_argument("--home", required=True, type=Path)
    cfg.add_argument("--tts", type=Path)
    cfg.add_argument("--replace", action="store_true")
    for name, text in (("doctor", "检查模型和端口"), ("say", "文字合成及逐句复配"),
                       ("transcribe", "转写本地音视频"), ("separate", "分离人声和背景"),
                       ("replace", "替换视频对白并回混")):
        cmd = modes.add_parser(name, help=text)
        if name != "separate":
            cmd.add_argument("--model", choices=MODELS, default=MODELS[0])
        if name != "doctor":
            cmd.add_argument("--out", type=Path, required=True)
        if name in ("replace", "transcribe"):
            cmd.add_argument("--language", choices=("zh", "auto"), default="zh")
        if name in ("replace", "transcribe", "separate"):
            cmd.add_argument("source", type=Path)
        if name == "replace":
            cmd.add_argument("--background-volume", type=float, default=1.0)
            cmd.add_argument("--voice-volume", type=float, default=1.0)
        if name == "say":
            group = cmd.add_mutually_exclusive_group(required=True)
            group.add_argument("--text", help="一句话")
            group.add_argument("--script", type=Path, help="TXT 每行一句，或 JSON 分句列表")
            cmd.add_argument("--speed", type=float, default=1.0)
            cmd.add_argument("--gap", type=float, default=0.22)
            cmd.add_argument("--keep-pauses", action="store_true")
            cmd.add_argument("--reuse", type=Path)
            cmd.add_argument("--retake", action="append", default=[])
            cmd.add_argument("--verify", action="store_true", help="用 Whisper 逐句回读并标记差异")
    a = parser.parse_args(argv)
    if a.action == "configure":
        return configure(a)
    p = paths()
    if a.action == "doctor":
        return check(p, "doctor", a.model)
    out = local(a.out)
    if os.path.lexists(out):
        raise ValueError("输出目录已存在，请使用新目录。")
    if a.action == "say":
        doc = read_script(local(a.script)) if a.script else [a.text]
        return say(out, parse_lines(doc, a.speed), a.gap, not a.keep_pauses,
                   a.reuse, a.retake, a.verify, a.model)
    source = local(a.source)
    if not source.is_file():
        raise ValueError("找不到输入文件。")
    check(p, a.action, getattr(a, "model", None))
    out.mkdir(parents=True)
    if a.action == "replace":
        invoke(p, SCRIPTS / "mambo_replace.py", "--home", p["home"], "--source", source,
               "--out", out, "--model", a.model, "--language", a.language,
               "--background-volume", a.background_volume, "--voice-volume", a.voice_volume)
        subprocess.run([sys.executable, "-X", "utf8", "-B", str(SCRIPTS / "review.py"),
                        str(out / "dubbed.mp4"), "--audio", "--srt", str(out / "captions.srt"),
                        "--voice-json", str(out / "voice.json"), "--out", str(out / "qa")], check=True)
    else:
        extract(p, source, out, a)
