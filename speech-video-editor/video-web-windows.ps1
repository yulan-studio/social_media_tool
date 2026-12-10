param([switch]$Setup)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:Path = [Environment]::GetEnvironmentVariable('Path','User') + ';' + $env:Path
Set-Location -LiteralPath $PSScriptRoot
$settings = Join-Path $PSScriptRoot 'video-web-settings.json'
$python = Join-Path $PSScriptRoot '.video-venv\Scripts\python.exe'

foreach ($tool in @('ffmpeg','ffprobe')) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "请安装 FFmpeg（包含 ffprobe），然后重新打开设置窗口。"
    }
}

if ($Setup) {
    $origin = (Read-Host '网站来源，例如 https://edit.example.com').Trim().TrimEnd('/')
    $site = $null
    if (-not [uri]::TryCreate($origin, [UriKind]::Absolute, [ref]$site) -or
        ($site.Scheme -ne 'https' -and $origin -ne 'http://127.0.0.1:8000') -or
        $site.AbsolutePath -ne '/' -or $site.Query -or $site.Fragment -or $site.UserInfo) {
        throw '请输入网站来源，无需填写页面路径、查询参数或凭据。'
    }
    $folder = (Read-Host '输出文件夹的完整路径（直接回车使用 文档\ClassLift Edits）').Trim().Trim('"')
    if (-not $folder) {
        $folder = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'ClassLift Edits'
    }
    if ($folder -notmatch '^(?:[A-Za-z]:[\\/]|\\\\[^\\]+\\[^\\]+)') {
        throw '请输入 Windows 文件夹的完整路径。'
    }
    if (-not (Test-Path -LiteralPath $python)) {
        uv venv .video-venv --python 3.12 --no-python-downloads
        if ($LASTEXITCODE) { throw '无法创建 Python 环境。' }
    }
    uv pip install --link-mode copy --python $python 'faster-whisper==1.2.1'
    if ($LASTEXITCODE) { throw '无法安装 faster-whisper。' }
    & $python -c "from faster_whisper.utils import download_model; download_model('base', cache_dir='.video-models')"
    if ($LASTEXITCODE) { throw '无法下载 base 转写模型。' }
    @{ origin = $site.GetLeftPart([UriPartial]::Authority); output = $folder } |
        ConvertTo-Json | Set-Content -LiteralPath $settings -Encoding UTF8
    Write-Host '设置完成。请运行 start-video-web.cmd。'
} else {
    if (-not (Test-Path -LiteralPath $settings) -or -not (Test-Path -LiteralPath $python)) {
        throw '请先运行 setup-video-web.cmd。'
    }
    $config = Get-Content -LiteralPath $settings -Raw -Encoding UTF8 | ConvertFrom-Json
    & $python (Join-Path $PSScriptRoot 'video_web_service.py') --origin $config.origin --output $config.output
    exit $LASTEXITCODE
}
