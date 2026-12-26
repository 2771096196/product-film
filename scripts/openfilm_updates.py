"""Compare the official OpenFilm channels. Stage downloads without running them."""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = json.loads((ROOT / "runtime/upstream.json").read_text("utf8"))
GITHUB = "https://github.com/openfilm/openfilm"
API = "https://api.github.com/repos/openfilm/openfilm"
RAW = "https://raw.githubusercontent.com/openfilm/openfilm"
NPM = "https://registry.npmjs.org/openfilm"
FEED = "https://openfilm.dev/download/desktop/win/x64/latest.yml"
ENTRY = b'python "<product-film>/scripts/product_film.py" openfilm'
ASSET = "OpenFilm-Setup-x64.exe"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def get(url):
    req = Request(url, headers={"User-Agent": "product-film-update-check"})
    try:
        with urlopen(req, timeout=25) as r:
            payload = r.read(8_388_609)
    except HTTPException as error:
        raise OSError("未收到完整的更新清单，请重试。") from error
    require(len(payload) <= 8_388_608, "更新清单过大。")
    return payload


def version(value):
    require(re.fullmatch(r"\d+\.\d+\.\d+", value or ""), "版本号格式不受支持。")
    return value


def read_skills():
    try:
        commit = json.loads(get(API + "/git/ref/heads/main"))["object"]["sha"]
    except OSError:
        # A rate-limited API can still be checked against the pinned commit using public Git.
        git = shutil.which("git")
        if not git:
            raise
        line = subprocess.check_output([git, "ls-remote", GITHUB + ".git", "refs/heads/main"],
                                       timeout=25, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                                       text=True, stderr=subprocess.DEVNULL)
        commit = line.split()[0]
    require(re.fullmatch("[a-f0-9]{40}", commit), "上游提交编号有误。")
    if commit == SNAPSHOT["commit"]:
        return {k: SNAPSHOT[k] for k in ("commit", "skills_version", "skills")}
    tree = json.loads(get(f"{API}/git/trees/{commit}?recursive=1"))
    require(not tree.get("truncated") and tree["sha"] == commit, "上游目录不完整。")
    skills = {}
    for entry in tree["tree"]:
        m = re.fullmatch(r"(?:plugins/[a-z0-9_-]+/)?skills/([a-z0-9_-]+)/SKILL\.md", entry["path"])
        if m:
            name = m.group(1)
            require(entry["path"] == skill_path(name) and name not in skills, "上游目录布局已变，请核对。")
            skills[name] = entry["sha"]
    require({"openfilm", "film", "cut", "canvas", "media"} <= set(skills), "上游核心技能不完整。")
    package = json.loads(get(f"{RAW}/{commit}/packages/openfilm/package.json"))
    return {"commit": commit, "skills_version": version(package["version"]), "skills": skills}


def skill_path(name):
    base = "" if name == "openfilm" else f"plugins/{name}/"
    return f"{base}skills/{name}/SKILL.md"


def npm_release():
    data = json.loads(get(NPM + "/latest"))
    v = version(data["version"])
    expected = f"{NPM}/-/openfilm-{v}.tgz"
    digest = data["dist"]["integrity"]
    require(data["name"] == "openfilm" and data["dist"]["tarball"] == expected
            and digest.startswith("sha512-"), "npm 包来源或校验值不符。")
    return {"version": v, "url": expected, "sha512": digest[7:]}


def desktop_release():
    # GitHub SHA-256 and the Windows updater's SHA-512 must describe the same release.
    feed = get(FEED).decode("utf8")
    def field(key):
        m = re.search(rf"(?m)^\s*{key}:\s*(\S+)\s*$", feed)
        require(m, f"客户端清单缺少 {key}")
        return m.group(1).strip("'\"")
    v = version(field("version"))
    require(field("path") == f"{v}/{ASSET}", "客户端安装包路径变化。")
    size = int(field("size"))
    try:
        release = json.loads(get(API + "/releases/latest"))
    except OSError:
        with urlopen(Request(GITHUB + "/releases/latest", method="HEAD"), timeout=25) as r:
            require(r.geturl().rstrip("/") == GITHUB + "/releases/tag/v" + v, "客户端发布渠道版本不同。")
        html = get(GITHUB + "/releases/expanded_assets/v" + v).decode("utf8")
        items = [row for row in html.split("<li ") if f"/v{v}/{ASSET}\"" in row]
        hashes = set(re.findall(r"sha256:([0-9a-f]{64})", "".join(items)))
        require(len(hashes) == 1, "未能核对 GitHub 安装包摘要。")
        digest = hashes.pop()
    else:
        require(release["tag_name"] == "v" + v, "客户端发布渠道版本不同。")
        assets = [a for a in release["assets"] if a["name"] == ASSET]
        require(len(assets) == 1 and assets[0]["size"] == size, "GitHub 与官网文件大小不一致。")
        digest = assets[0]["digest"].removeprefix("sha256:")
    require(re.fullmatch("[0-9a-f]{64}", digest), "GitHub 未提供 SHA-256。")
    return {"version": v, "asset": ASSET, "size": size, "sha256": digest, "sha512": field("sha512")}


def local_issues():
    bad = []
    for name, expected in SNAPSHOT["skills"].items():
        path = ROOT / "references" / "openfilm" / (name + ".md")
        if not path.is_file():
            bad.append(name)
            continue
        data = path.read_bytes().replace(b"\r\n", b"\n")
        if name == "openfilm":
            data = data.replace(ENTRY, b"npx -y openfilm@latest")
        if blob_id(data) != expected:
            bad.append(name)
    return bad


def blob_id(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def fetch_guides(info, directory):
    directory.mkdir()
    def save(name):
        data = get(f"{RAW}/{info['commit']}/{skill_path(name)}")
        require(blob_id(data) == info["skills"][name], f"{name} 文件与 GitHub 记录不一致。")
        if name == "openfilm":
            data = data.replace(b"npx -y openfilm@latest", ENTRY)
        (directory / (name + ".md")).write_bytes(data)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(save, info["skills"]))
    for name in ("LICENSE", "TRADEMARK.md"):
        (directory / name).write_bytes(get(f"{RAW}/{info['commit']}/{name}"))


def verify(path, info):
    sha256, sha512 = hashlib.sha256(), hashlib.sha512()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            sha256.update(block)
            sha512.update(block)
    require("size" not in info or path.stat().st_size == info["size"], "安装包大小不匹配。")
    require("sha256" not in info or sha256.hexdigest() == info["sha256"], "SHA-256 校验未通过。")
    require(base64.b64encode(sha512.digest()).decode() == info["sha512"], "SHA-512 校验未通过。")


def download(url, target, info):
    partial = target.with_suffix(target.suffix + ".part")
    with urlopen(Request(url, headers={"User-Agent": "product-film-updater"}), timeout=90) as r:
        with partial.open("xb") as f:
            shutil.copyfileobj(r, f, 1024 * 1024)
    verify(partial, info)
    partial.rename(target)


def updates(argv, local):
    parser = argparse.ArgumentParser(description="检查官方技能、npm CLI 和 Windows 桌面版。")
    parser.add_argument("--out", type=Path, help="下载最新技能与版本清单到新目录")
    parser.add_argument("--cli", action="store_true", help="同时下载并核验 npm 包")
    parser.add_argument("--desktop", action="store_true", help="同时下载并核验 Windows x64 安装包")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)
    if (args.cli or args.desktop) and not args.out:
        parser.error("--cli 或 --desktop 需要指定 --out 新目录。")
    if args.out and os.path.lexists(args.out):
        parser.error("请使用尚不存在的输出目录。")
    remote, errors = {}, {}
    with ThreadPoolExecutor(3) as pool:
        jobs = {key: pool.submit(fn) for key, fn in
                (("skills", read_skills), ("npm", npm_release), ("desktop", desktop_release))}
        for key, job in jobs.items():
            try:
                remote[key] = job.result()
            except (OSError, HTTPException, KeyError, IndexError, TypeError, ValueError, RuntimeError,
                    subprocess.SubprocessError) as error:
                errors[key] = str(error)
    changes = {}
    if "skills" in remote:
        old, new = SNAPSHOT["skills"], remote["skills"]["skills"]
        changes = {"added": sorted(new.keys() - old.keys()), "removed": sorted(old.keys() - new.keys()),
                   "changed": sorted(k for k in old.keys() & new.keys() if old[k] != new[k])}
    result = {"local": local, "official": remote, "changes": changes, "errors": errors}
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print("当前引擎", local.get("active") or "未安装")
        print("本机技能", local.get("skills"), "份", local.get("source"))
        if local.get("modified_or_missing"):
            print("缺失或有本地修改", "、".join(local["modified_or_missing"]))
        if "skills" in remote:
            row = remote["skills"]
            print("官方技能", len(row["skills"]), "份", row["commit"][:12])
            for key, label in (("added", "新增"), ("removed", "移除"), ("changed", "变化")):
                if changes[key]:
                    print(label, "、".join(changes[key]))
        for key, label, installed in (("npm", "npm CLI", local.get("npm_installed")),
                                      ("desktop", "Windows 客户端", local.get("desktop_cli"))):
            if key in remote:
                print(label, "本机", installed or "未检测到", "· 官方", remote[key]["version"])
        for key, error in errors.items():
            print("未核实", key, error)
    if errors:
        return 2
    if args.out:
        args.out.mkdir(parents=True)
        fetch_guides(remote["skills"], args.out / "openfilm")
        if args.cli:
            data = remote["npm"]
            download(data["url"], args.out / f"openfilm-{data['version']}.tgz", data)
        if args.desktop:
            data = remote["desktop"]
            url = f"{GITHUB}/releases/download/v{data['version']}/{ASSET}"
            download(url, args.out / ASSET, data)
        (args.out / "verified.json").write_text(json.dumps(remote, indent=2) + "\n", encoding="utf8")
        if not args.json:
            print("已核验，文件保存在", args.out)
    return 0
