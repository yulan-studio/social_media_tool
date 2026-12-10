# ClassLift 网页剪辑第一版

## 部署网站

将 `dist` 的内容部署到你管理的 HTTPS 静态网站，其中也包含提供给用户的 Windows 服务安装包。公开网站与本机服务的「网站来源」必须完全一致，例如 `https://edit.example.com`，来源包含域名与非默认端口，省略页面路径。

## Windows 设置

1. 在 PowerShell 安装依赖工具。这些命令需要网络，并可能显示 Windows 安装确认。

   ```powershell
   winget install --id Python.Python.3.12 --exact --source winget
   winget install --id astral-sh.uv --exact --source winget
   winget install --id Gyan.FFmpeg --exact --source winget
   ```

2. 解压本机服务套件到自己的文件夹，从文件资源管理器运行 `setup-video-web.cmd`。输入网站来源与输出文件夹。这一步会安装本机转写组件并下载模型。
3. 运行 `start-video-web.cmd` 并保留窗口。在同一台电脑用 Chrome 开启网站，输入服务窗口显示的配对码，按「连线」。如浏览器要求本机连线权限，请只授权你信任的网站。配对码每次启动更新。
4. 拖入视频并开始分析，勾选剪辑点、看过预览，再确认正式输出。画面上可直接开启本机输出文件夹。

欲更改网站或输出路径，停止服务後重新运行设置，或编辑同一文件夹的 `video-web-settings.json`，再启动服务。

## 文件与会话

每项工作使用一个独立文件夹，其中包含所选视频的本机副本 `input.media`、转写结果 `transcript.json`、720×1280 的 `preview.mp4`，以及确认後的 1080×1920 `final.mp4`。原片保留在原处。请保持网页和服务开启，直到处理完成。服务重新启动後，可直接在文件资源管理器取用之前产出的文件。

本版单文件上限为 4 GiB，保留原速，预览及正式版均无字幕。第二步会列出低音量停顿，以及根据转写和时间戳识别的疑似重复词、重复句和重说。试听后可以勾选要移除的片段。措辞和补录建议单独显示，只供参考。规则无法判断事实或专业用词是否准确，也可能将有意强调标为重复。

已有部署时，请一起更新静态网页和 Windows 服务安装包。将新版服务解压到新文件夹并重新设置。网站应部署在自己信任并能控制的来源。
