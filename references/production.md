# 本地制作

## 先选择最短的可行路径

已有 OpenFilm 工程以最新 film.html 为准。先将本次要改的片段与上下各一镜读出来，保留锁轨、disabled、overrides、时间线标签和版本记录。在 Studio 手工改过后，旧的 edit.json 只是最初的剪辑单，重新生成会丢手工修改。其他剪辑器的项目保留原格式和素材，不默认互转。

新片可用本技能内的 assemble.py 快速组装。需要复杂空间关系、比较双屏、3D 图例或交互动效时，在初剪轨道基础上用 OpenFilm 继续创作。脚本生成的是视频直切、变速、视窗和音轨，不能自动识别屏幕语义、生成三维实景或理解任意 NLE 工程。

## 环境与调用

脚本使用 Python 3.10+ 标准库。将 FFmpeg、FFprobe 加入 PATH。预览与渲染还需要 Node.js 22.2+ 和 npm。以下 PowerShell 示例从剪辑单所在目录运行。若技能放在别处，请调整第一行。

~~~powershell
$pf = Join-Path $HOME '.codex/skills/product-film/scripts/product_film.py'
python -X utf8 "$pf" probe "录屏.mp4" "旁白.wav"
python -X utf8 "$pf" check edit.json
python -X utf8 "$pf" build edit.json --out rough-v1
~~~

先看进程状态，check 或 build 返回非零时停在相应步骤修正。给 build 一个新目录。它在复制前验证本地素材、入出点、轨道、变速、字幕边界和焦点，按首次出现的顺序复制素材并使路径相对化。review 也要求新目录。请只输入有权使用的普通本地媒体，脚本不处理在线流。

首次需要引擎时执行 `python -X utf8 "$pf" setup`。它用 npm 按[锁文件](../runtime/package-lock.json)安装 OpenFilm 到用户缓存，可通过 `PRODUCT_FILM_RUNTIME_HOME` 指定其他路径。下次用 `python -X utf8 "$pf" doctor` 检查。安装和首次使用浏览器渲染可能联网。离线时可单独运行 probe、check、build 和 review。

新片若已确定剪辑单并需要立即导出，用 `python -X utf8 "$pf" make edit.json --out delivery-v1`。需要声音时加 `--audio`。依次生成 `project/`、`cut.mp4` 和 `qa/`。任何一步失败都会停止，保留已完成的部分。需要先审初剪或手工调整时，使用上面的 build，然后按下文分步导出。

## 一张清单贯穿前后期

下例需要一段至少 12 秒的 16:9 录屏，不需要配音。时间均为秒。JSON 不接受注释。

~~~json
{
  "intent":"切换早晚，保留两个结果供比较",
  "size":[1920,1080], "fps":30,
  "shots":[
    {"id":"Ask","src":"录屏.mp4","in":0,"out":4,"kind":"capture","evidence":"点发送","marks":[[3.5,0.6,0.72]]},
    {"id":"Fetch","src":"录屏.mp4","in":4,"out":8,"kind":"wait","speed":4,"volume":0},
    {"id":"Read","src":"录屏.mp4","in":8,"out":12,"kind":"capture","focus":[[0,1,0.5,0.5],[0.65,1.5,0.5,0.48],[4,1.5,0.5,0.48]]}
  ],
  "audio":[],
  "captions":[[0.2,3.5,"选同一个机位，看早晚两场",88],[5.4,8.6,"等结果稳定，再比较两边",90]]
}
~~~

- 每镜必须有唯一 id 与 src。id 用字母起头，后接字母、数字、下划线或连字符，声音与画面不重名。素材可以使用相对清单位置的路径。size 是宽高，fps 用于校验和导出提示，渲染时仍需要指定相同的数值。
- in、out 是原素材起点和终点，默认从 0 到文件结束。按数组次序拼接，片段时长等于 (out − in) / speed。命名 capture 的真实关键操作保留原速，只有经核实的等待另切为 wait。simulation、illustration 和 footage 分别为模拟、示意和实拍。非原速自动在右上标倍速，模拟与示意自动标明性质，可用 label 补充。evidence 记录事实出处、镜头意图或未决问题，不出现在画面。
- focus 每项为 [片段内播放秒, 放大倍数, 中心横坐标, 中心纵坐标]。坐标为原素材从左上到右下的 0–1。marks 为 [片段内播放秒, 点击横坐标, 点击纵坐标]。鼠标日志若是 [原始秒,x像素,y像素,动作]，只取有效按下事件，把时刻转为 (原始秒 − in)/speed，坐标除以原始宽高。留意录制区域、缩放与设备像素比。镜头自动限制中心防止露黑边，实际是否挡字仍要看帧。只对同宽高比、无旋转的方形像素素材自动运镜，其他画面手工排版。
- 声音单独成轨，如 {"id":"Vo01","src":"旁白.wav","at":0.2,"in":0,"out":3.6,"volume":1,"fade":[0.03,0.1]}。at 是成片时间，in 和 out 是原音频时间。默认保留原视频声音。仅在有理由时给画面 volume 设 0。手动跟随旁白调整底乐，自动脚本不会计算闪避。
- captions 的格式为 [成片起始秒, 结束秒, 单行文字, 可选纵向百分比]。生成可编辑的 WebVTT 字幕轨和独立 SRT。不能用 SRT 检查烧录效果。timeline.json 记录每镜片头位置和时长，交接前确认没有私密记录。

## 看、改、出片

~~~powershell
Push-Location rough-v1
try {
  python -X utf8 "$pf" openfilm film look 0.5 3.5 4.5 5.7 8.3
  if ($LASTEXITCODE) { throw '请先检查预览错误' }
  # 确认镜头后才导出，文件名使用未占用的版本
  python -X utf8 "$pf" openfilm film render --fps 30 --out ../cut-v1.mp4
  if ($LASTEXITCODE) { throw '请先检查导出错误' }
} finally { Pop-Location }
python -X utf8 "$pf" review cut-v1.mp4 --expected 9 --srt rough-v1/captions.srt --out qa-v1
~~~

预览脚本只是示例。外部命令失败后先诊断再继续，避免拿上次的输出验收。有旁白或必须有声时给 review.py 加 --audio。OpenFilm 的逐帧检查用 openfilm film look --full 加实际导出路径。将工程交给他人前核实 film.html、相对素材和字幕齐全，在干净目录重新打开。

## OpenFilm 细节

按需读[入口](openfilm/openfilm.md)、[分镜画布](openfilm/canvas.md)、[素材](openfilm/media.md)、[工程与渲染](openfilm/film.md)和[时间线](openfilm/cut.md)。各模块中的 `openfilm` 命令统一用 `python -X utf8 "$pf" openfilm` 调用，无需全局安装。画布上的备选镜头需要加入时间线才会出现在成片中。

- film.html 内每个 section 是一条轨，上方的图层盖住下方，同轨片段不重叠。用素材 #t=起点,终点 叠加 at、speed。图形放透明 iframe，单独的声音轨负责声音。音画锚点若有位移，一起调整。
- 需要在 Studio 调整的运镜用片段 id 加 --scale、--translate 等独立关键帧。生成片段的点击圈与相机共用参数，手工修改运镜需同步改 fx-编号.html 的 keys 或重新生成该镜。
- 页面画面只由 window.film.frame(t) 决定，数据和字体在 ready 里加载。打乱时刻抽取同一帧仍应相同。渲染不依赖在线页面、系统时钟或真实随机数。
- 没有 OpenFilm 时仍能跑检查，并可用本机 FFmpeg 做简单试剪。不能把拼接的 MP4 当作完成了图层、字幕和工程验证。
