param([string]$Target='', [switch]$NoShortcut, [string]$ManualDir='')
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$tempDir = Join-Path ([IO.Path]::GetTempPath()) ('transcript-installer-' + [guid]::NewGuid().ToString('N'))
try {
  New-Item -ItemType Directory -Path $tempDir | Out-Null
  Expand-Archive -LiteralPath (Join-Path $PSScriptRoot 'runtime.zip') -DestinationPath $tempDir
  $argsList = @((Join-Path $PSScriptRoot 'install.py'))
  if ($Target) { $argsList += @('--target', $Target) }
  if ($NoShortcut) { $argsList += '--no-shortcut' }
  if ($ManualDir) { $argsList += @('--manual-dir', $ManualDir) }
  & (Join-Path $tempDir 'python.exe') @argsList
  if ($LASTEXITCODE -ne 0) { throw "安装程序退出，代码 $LASTEXITCODE" }
} catch {
  Write-Host "安装失败：$_" -ForegroundColor Red
  Read-Host '按回车键退出'
  exit 1
} finally {
  Remove-Item -LiteralPath $tempDir -Recurse -Force -ErrorAction SilentlyContinue
}
