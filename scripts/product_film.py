"""Product Film 统一入口。Python 3.10+，仅用标准库。"""
from __future__ import annotations

import argparse
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import openfilm_updates as upstream

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "runtime"
LOCK = MANIFEST / "package-lock.json"
VERSION = json.loads((MANIFEST / "package.json").read_text("utf8"))["dependencies"]["openfilm"]
CACHE = Path(os.environ.get("PRODUCT_FILM_RUNTIME_HOME") or Path.home() / ".cache" / "product-film").expanduser().resolve()
RUNTIME = CACHE / (VERSION + "-" + hashlib.sha256(LOCK.read_bytes()).hexdigest()[:12])
CLI = Path("node_modules/openfilm/bin/openfilm.mjs")


def tool(name):
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"找不到 {name}，请安装后加入 PATH。")
    return path


def check_host():
    node = tool("node")
    version = subprocess.check_output([node, "-p", "process.versions.node"], text=True).strip()
    if tuple(map(int, version.split(".")[:2])) < (22, 2):
        raise RuntimeError(f"当前 Node.js {version}，需要 22.2 或更高版本。")
    print(f"Node.js {version}", flush=True)
    for name in ("ffmpeg", "ffprobe"):
        info = subprocess.check_output([tool(name), "-version"], stderr=subprocess.STDOUT)
        print(info.splitlines()[0].decode("utf8", "replace").split(" Copyright")[0], flush=True)


def desktop():
    """Locate the desktop distribution without starting the graphical application."""
    override = os.environ.get("PRODUCT_FILM_DESKTOP")
    if override:
        choices = [Path(override).expanduser()]
    elif os.name == "nt":
        choices = [Path(os.environ["LOCALAPPDATA"]) / "Programs" / "OpenFilm",
                   Path(os.environ["ProgramFiles"]) / "OpenFilm"]
    elif sys.platform == "darwin":
        choices = [Path("/Applications/OpenFilm.app/Contents"), Path.home() / "Applications/OpenFilm.app/Contents"]
    else:
        choices = [Path("/opt/OpenFilm"), Path("/opt/openfilm")]
    for folder in choices:
        for name in ("resources", "Resources"):
            unpacked = folder / name / "app.asar.unpacked"
            package = unpacked / "node_modules/openfilm/package.json"
            if package.is_file() and (unpacked / CLI).is_file():
                data = json.loads(package.read_text("utf8"))
                if data.get("name") == "openfilm":
                    return unpacked, data["version"]
    return None, None


def selected():
    choice = os.environ.get("PRODUCT_FILM_ENGINE", "auto")
    if choice not in ("auto", "desktop", "npm"):
        raise ValueError("PRODUCT_FILM_ENGINE 支持 auto、desktop 或 npm。")
    folder, installed = desktop() if choice != "npm" else (None, None)
    if installed == upstream.SNAPSHOT["desktop"]["version"]:
        return folder, installed, "desktop"
    if choice == "desktop":
        raise RuntimeError("没有找到与技能匹配的桌面版引擎。请用 updates 检查版本。")
    return RUNTIME, VERSION, "npm"


def engine(directory=None):
    if directory is None:
        directory = selected()[0]
    if not (directory / CLI).is_file():
        raise RuntimeError("尚未安装整合版引擎。请先运行 python scripts/product_film.py setup。")
    if directory.name == "app.asar.unpacked":
        bundled = directory.parent / "runtime" / "node" / ("node.exe" if os.name == "nt" else "node")
        if bundled.is_file():
            return [str(bundled), str(directory / CLI)]
    return [tool("node"), str(directory / CLI)]


def check_engine(directory=None):
    directory, expected, channel = selected() if directory is None else (directory, VERSION, "npm")
    version = subprocess.check_output([*engine(directory), "--version"], text=True).strip()
    if version != expected:
        raise RuntimeError(f"OpenFilm 版本不匹配，需要 {expected}，实际为 {version}。")
    print(f"OpenFilm {version} ({channel})", flush=True)


def inventory():
    snapshot = upstream.SNAPSHOT
    _, installed = desktop()
    folder, active, channel = selected()
    cli = RUNTIME / "node_modules/openfilm/package.json"
    return {
        "skills": len(snapshot["skills"]), "source": snapshot["commit"][:12],
        "modified_or_missing": upstream.local_issues(), "npm_lock": VERSION,
        "npm_installed": json.loads(cli.read_text("utf8"))["version"] if cli.is_file() else None,
        "desktop_cli": installed,
        "active": f"{channel} {active}" if (folder / CLI).is_file() else None,
    }


def setup():
    check_host()
    if RUNTIME.exists():
        check_engine(RUNTIME)
        print("已就绪，无需重复安装。")
        return
    npm = tool("npm.cmd" if os.name == "nt" else "npm")
    CACHE.mkdir(parents=True, exist_ok=True)
    print(f"正在安装 OpenFilm {VERSION}，首次下载可能需要几分钟。", flush=True)
    # npm ci only sees a new temporary directory, never a user's existing node_modules.
    with tempfile.TemporaryDirectory(prefix="install-", dir=CACHE) as work:
        stage = Path(work) / "runtime"
        stage.mkdir()
        for file in ("package.json", "package-lock.json"):
            shutil.copyfile(MANIFEST / file, stage / file)
        try:
            subprocess.run([npm, "ci", "--prefer-offline", "--ignore-scripts",
                            "--no-audit", "--no-fund"], cwd=stage, check=True)
        except subprocess.CalledProcessError:
            print("安装未完成。请检查上方 npm 提示并重新运行 setup，已缓存的依赖可复用。", file=sys.stderr)
            raise
        check_engine(stage)
        stage.rename(RUNTIME)


def openfilm(args, cwd=None, headless=False):
    env = os.environ.copy()
    folder, _, channel = selected()
    if channel == "desktop":
        runtime = folder.parent / "runtime"
        if (runtime / "ffmpeg").is_dir():
            env["PATH"] = str(runtime / "ffmpeg") + os.pathsep + env.get("PATH", "")
        if (runtime / "ms-playwright").is_dir():
            env.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(runtime / "ms-playwright"))
    env["OPENFILM_RUN"] = f'python "{Path(__file__).resolve()}" openfilm'
    bypass = env.get("no_proxy") or env.get("NO_PROXY", "")
    env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1," + bypass
    if headless:
        env["OPENFILM_NO_BROWSER"] = "1"
    subprocess.run([*engine(folder), *args], cwd=cwd, env=env, check=True)


def script(name, *args):
    path = ROOT / "scripts" / (name + ".py")
    subprocess.run([sys.executable, "-X", "utf8", "-B", str(path), *args], check=True)


def make(args):
    out = args.out.expanduser().absolute()
    if os.path.lexists(out):
        raise ValueError("输出目录已存在。请换一个新目录，保留已有工程。")
    check_host()
    check_engine()
    voice = getattr(args, "voice", None)
    if args.command == "demo":
        out.mkdir(parents=True)
        plan = out / "demo.json"
        shutil.copyfile(ROOT / "examples" / "demo.json", plan)
        subprocess.run([tool("ffmpeg"), "-nostdin", "-loglevel", "error", "-n",
                        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=12",
                        "-c:v", "libx264", "-g", "8", "-bf", "0",
                        "-pix_fmt", "yuv420p", str(out / "demo.mp4")],
                       check=True)
    else:
        plan = args.plan.expanduser().resolve()
        if args.mambo:
            import mambo
            lines = mambo.parse_lines(mambo.read_script(mambo.local(args.mambo)), 1.0)
            script("assemble", "check", str(plan))
            out.mkdir(parents=True)
            voice = mambo.say(out / "narration", lines, verify=args.verify)
        elif args.verify:
            raise ValueError("--verify 仅适用于 --mambo。已有配音请用 --voice。")
    project = out / "project"
    voice_args = ["--voice", str(voice)] if voice else []
    script("assemble", "build", str(plan), "--out", str(project), *voice_args)
    timeline = json.loads((project / "timeline.json").read_text("utf8"))
    movie = out / "cut.mp4"
    openfilm(["film", "render", "--fps", str(timeline["fps"]), "--out", str(movie)],
             cwd=project, headless=True)
    options = ["--expected", str(timeline["duration"]), "--out", str(out / "qa")]
    if timeline["captions"]:
        options.extend(["--srt", str(project / "captions.srt"), "--vtt", str(project / "captions.vtt")])
    if voice:
        options.extend(["--voice-json", str(voice)])
    if voice or (args.command == "make" and args.audio):
        options.append("--audio")
    script("review", str(movie), *options)
    report = json.loads((out / "qa" / "report.json").read_text("utf8"))
    for warning in report["warnings"]:
        print("提示", warning)
    print("已导出", movie)


def main(argv):
    if argv and argv[0] == "mambo":
        import mambo
        mambo.run(argv[1:])
        return
    if argv and argv[0] == "updates":
        sys.exit(upstream.updates(argv[1:], inventory()))
    if argv and argv[0] == "openfilm":
        openfilm(argv[1:])
        return
    if argv and argv[0] in ("probe", "check", "build"):
        script("assemble", *argv)
        return
    if argv and argv[0] == "review":
        script("review", *argv[1:])
        return
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="检查环境，安装锁定版本的 OpenFilm")
    sub.add_parser("doctor", help="检查本机工具和已安装的引擎，不下载文件")
    sub.add_parser("mambo", help="曼波文字配音、视频换声、人声分离和语音转写")
    sub.add_parser("updates", help="核对上游技能、npm、桌面客户端，可下载到新目录")
    sub.add_parser("openfilm", help="在当前目录运行 OpenFilm，后面的参数原样传递")
    for name, help_text in (("probe", "读取素材信息"), ("check", "检查剪辑单"),
                            ("build", "生成初剪工程"), ("review", "检查成片和字幕")):
        sub.add_parser(name, help=help_text)
    for name, text in (("demo", "生成测试画面并导出 9 秒示例"),
                       ("make", "按剪辑单生成新工程、导出并检查成片")):
        cmd = sub.add_parser(name, help=text)
        if name == "make":
            cmd.add_argument("plan", type=Path, help="JSON 剪辑单")
            cmd.add_argument("--audio", action="store_true", help="把缺少音轨判为错误")
            source = cmd.add_mutually_exclusive_group()
            source.add_argument("--voice", type=Path, help="已生成的配音清单 voice.json")
            source.add_argument("--mambo", type=Path, help="TXT 或 JSON 旁白稿，配音并导出")
            cmd.add_argument("--verify", action="store_true", help="用 Whisper 逐句回读新配音")
        cmd.add_argument("--out", required=True, type=Path, help="尚不存在的输出目录")
    args = cli.parse_args(argv)
    if args.command == "setup":
        setup()
    elif args.command == "doctor":
        check_host()
        info = inventory()
        print(f"技能 {info['skills']} 份 · {info['source']}")
        print("npm 锁定", VERSION, "已安装", info["npm_installed"] or "未检测到")
        print("桌面内置 CLI", info["desktop_cli"] or "未检测到")
        if info["modified_or_missing"]:
            raise ValueError("技能内容缺失或有改动，请核对 " + ", ".join(info["modified_or_missing"]))
        check_engine()
        import mambo
        if mambo.CONFIG.is_file() or os.environ.get("MAMBO_VIDEO_HOME"):
            try:
                mambo.check(mambo.paths(), "doctor", mambo.MODELS[0])
            except (OSError, ValueError) as error:
                print("曼波可选组件", error)
        else:
            print("需要曼波配音时，先运行 mambo configure。")
    else:
        make(args)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except subprocess.CalledProcessError as error:
        print(f"命令未完成，退出码 {error.returncode}。请查看上方输出。", file=sys.stderr)
        sys.exit(error.returncode)
    except (OSError, HTTPException, ValueError, RuntimeError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
