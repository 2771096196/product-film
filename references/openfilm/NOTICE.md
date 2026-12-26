# OpenFilm 第三方说明

Copyright (c) 2026 OpenFilm contributors

本目录收录 [OpenFilm](https://github.com/openfilm/openfilm) 的五份技能说明，保留其 [MIT 许可证](LICENSE)和[商标说明](TRADEMARK.md)。Product Film 为独立项目。

- [入口](openfilm.md)来自上游 [skills/openfilm/SKILL.md](https://github.com/openfilm/openfilm/blob/0055095baa10c9492d688dceb0f36aeb285e0b1d/skills/openfilm/SKILL.md)。将随时下载最新版本的命令替换为本项目的固定版本入口。`<product-film>` 代表技能所在目录。
- [Canvas](canvas.md)、[Media](media.md)、[Film](film.md)、[Cut](cut.md)来自 [openfilm 0.5.8](https://www.npmjs.com/package/openfilm/v/0.5.8) 包内对应的 `plugins/<name>/skills/<name>/SKILL.md`。保留正文，以模块名作为文件名，由顶层技能按任务读取。
- [安装清单](../../runtime/package.json)与[锁文件](../../runtime/package-lock.json)指定引擎版本及其依赖。更新版本时一并核对 npm 包中的说明、许可和命令，运行 `setup` 与 `demo` 验证导出。

本目录中的许可仅说明上游内容的使用条件。其他第三方工具、素材与在线服务各自遵循其提供方的条款。
