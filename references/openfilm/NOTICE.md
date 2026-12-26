# OpenFilm 第三方说明

Copyright (c) 2026 OpenFilm contributors

Product Film 是独立项目。本目录收录 [OpenFilm](https://github.com/openfilm/openfilm) 的 16 份技能指南，保留上游的 [MIT 许可证](LICENSE)和[商标说明](TRADEMARK.md)。该许可适用于收录的 OpenFilm 内容。其他工具、素材与在线服务各自遵循提供方的条款。

## 来源与改动

指南取自 OpenFilm 0.6.0 的 [main 分支快照](https://github.com/openfilm/openfilm/tree/2407c6a23380218858031daca49f53d9bbd66928)。[上游清单](../../runtime/upstream.json)记录了完整提交号及每份原始指南的 Git 对象 ID。

- [OpenFilm 入口](openfilm.md)仅将[原始入口](https://github.com/openfilm/openfilm/blob/2407c6a23380218858031daca49f53d9bbd66928/skills/openfilm/SKILL.md)中的 `npx -y openfilm@latest` 替换为 `python "<product-film>/scripts/product_film.py" openfilm`。`<product-film>` 代表技能所在目录。
- 其余 15 份[模块指南](../methods.md)按模块名保存为 Markdown 文件，正文与上游一致。

## 分别核对版本

| 渠道 | 本次记录 | 如何核对 |
|---|---|---|
| GitHub 指南 | 0.6.0 | 对照[上游清单](../../runtime/upstream.json)中的提交和原始文件 |
| Windows 桌面版 | 0.6.0 | 在应用内查看版本。上游清单另列 x64 安装包名称、大小及校验值 |
| npm 命令行引擎 | [0.5.8](https://www.npmjs.com/package/openfilm/v/0.5.8) | [安装清单](../../runtime/package.json)和[锁文件](../../runtime/package-lock.json)固定版本。运行 `python scripts/product_film.py doctor` 区分 npm 和桌面内置 CLI |

三个渠道可独立更新。指南中涉及的新命令、桌面功能和外部服务，请先核对实际使用的版本、工具及授权。
