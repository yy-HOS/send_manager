$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$profileDir = $env:USERPROFILE
$npmDir = Join-Path $env:APPDATA 'npm'
$omx = Join-Path $npmDir 'omx.cmd'
if (-not (Test-Path -LiteralPath $omx -PathType Leaf)) {
    throw "OMX executable missing at $omx"
}

$codex = Get-Command codex.exe -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1 -ExpandProperty Source
if (-not $codex) {
    $extensions = Join-Path $profileDir '.vscode\extensions'
    if (Test-Path -LiteralPath $extensions -PathType Container) {
        $codex = Get-ChildItem -LiteralPath $extensions -Directory -Filter 'openai.chatgpt-*' |
            Sort-Object LastWriteTime -Descending |
            ForEach-Object {
                $candidate = Join-Path $_.FullName 'bin\windows-x86_64\codex.exe'
                if (Test-Path -LiteralPath $candidate -PathType Leaf) { $candidate }
            } | Select-Object -First 1
    }
}
if (-not $codex) {
    throw 'Codex CLI unavailable. Install Codex CLI or the OpenAI Codex VS Code extension.'
}

$env:Path = "$(Split-Path -Parent $codex);$npmDir;$env:Path"
$env:npm_config_prefix = $npmDir
if (-not $env:CODEX_HOME) { $env:CODEX_HOME = Join-Path $profileDir '.codex' }
if (-not $env:TERM -or $env:TERM -eq 'dumb') { $env:TERM = 'xterm-256color' }
$env:OMX_ROOT = Join-Path $projectRoot ('.omx\instances\terminal-' + [guid]::NewGuid().ToString('N'))

Push-Location -LiteralPath $projectRoot
try {
    & $omx --direct @args
    $launchExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $launchExitCode
