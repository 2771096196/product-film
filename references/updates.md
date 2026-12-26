# 检查与更新 OpenFilm

在技能目录运行下面的命令。检查和下载都不会修改现有工程、切换引擎或启动安装器。

## 查本机和上游

```sh
python -X utf8 scripts/product_film.py doctor
python -X utf8 scripts/product_film.py updates
```

`doctor` 只读本机。它检查 Node.js、FFmpeg、FFprobe、技能文件和实际调用的引擎。单独安装的全局 `openfilm` 可能是另一个版本，以统一入口的 `openfilm --version` 为准。

`updates` 联网核对三个独立渠道。需要机器可读结果时加 `--json`。遇到限流、断网、发布页和官网数据不一致时，保留当前版本并说明未核实的项目。退出码 0 表示查询完成，仍要看版本差异。

| 项目 | 官方来源 | 核对方式 |
| --- | --- | --- |
| 公共技能 | [GitHub main](https://github.com/openfilm/openfilm) | 按提交号和 Git 文件摘要比较新增、改动和移除的指南 |
| npm CLI | [npm latest](https://registry.npmjs.org/openfilm/latest) | 对比官网包版本、本机安装和项目锁文件 |
| Windows x64 客户端 | [GitHub Releases](https://github.com/openfilm/openfilm/releases/latest)和[官网清单](https://openfilm.dev/download/desktop/win/x64/latest.yml) | 核对版本、大小、SHA-256 与 SHA-512。其他平台请用[官网下载页](https://openfilm.dev) |

## 拉取到新目录

仅下载指南和版本清单，运行第一行。需要同时取回 npm 包、Windows 安装包时，运行第二行。两行任选其一。

```sh
python -X utf8 scripts/product_film.py updates --out update-guides
python -X utf8 scripts/product_film.py updates --out update-full --cli --desktop
```

选择 `--cli` 或 `--desktop` 可以只附加对应的安装包。下载成功后会生成 `verified.json`，记录本次核对的提交、版本和校验值。未下载的包只记录上游信息。缺失该文件时检查错误和未完成的 `.part`，不要运行不完整的安装包。

## 切换前后

1. 只检查版本时到此为止。需要升级时，保留旧引擎和本地定制。对照 `openfilm/` 中的指南和许可，检查新模块的依赖及权限，再同步[指南目录](openfilm/)和[上游清单](../runtime/upstream.json)。遇到新增或改名的技能，补齐[模块索引](methods.md)。每个模块只保留普通 Markdown 文件，整套技能只有一个入口。
2. npm 新版本发布后，在独立目录更新 `runtime/package.json` 与 `package-lock.json`，检查来源、完整性值和依赖变化。通过 `setup` 按锁文件安装。引擎缓存随锁文件变化，旧版本可保留。Windows 桌面版由上游安装器单独安装，更新前先保存正在编辑的工程。
3. 使用 `doctor` 复查。默认优先匹配[已核验版本](../runtime/upstream.json)的桌面内置 CLI，找不到时回到 npm。设置环境变量 `PRODUCT_FILM_ENGINE=npm` 或 `desktop` 可指定渠道。自选安装位置时，`PRODUCT_FILM_DESKTOP` 指向含 `resources` 的安装目录。桌面端引擎未找到时，先核实应用版本和实际安装位置。
4. 用当前渠道检查命令帮助，再用新目录跑示例。确认 9 秒、3 个镜头、2 条字幕、可打开的工程和审片报告。示例无音轨，另用已授权的有声片段验证 `make --audio`。查看实际成片后再宣布升级完成。

```sh
python -X utf8 scripts/product_film.py openfilm --version
python -X utf8 scripts/product_film.py openfilm skill film cut
python -X utf8 scripts/product_film.py demo --out demo-update
```

## 不同版本的命令

使用画布时先查 `openfilm canvas apply --help`。支持 `--base` 的版本需要先读画布当前的 `rev`，提交时带上它。若画布已变，重读再合并。使用 `sound`、`film captions` 或剪映等功能前，也要查看当前引擎的帮助和服务连接状态。技能说明可以先于可执行程序发布。
