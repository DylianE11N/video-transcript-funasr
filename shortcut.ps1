param([Parameter(Mandatory=$true)][string]$LinkPath,[Parameter(Mandatory=$true)][string]$Target,[Parameter(Mandatory=$true)][string]$Arguments,[Parameter(Mandatory=$true)][string]$WorkingDirectory)
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($LinkPath)
$link.TargetPath = $Target
$link.Arguments = $Arguments
$link.WorkingDirectory = $WorkingDirectory
$link.Description = '视频文稿提取'
$link.Save()
