param(
    [Parameter(Mandatory = $true)][string]$Script,
    [string]$ScriptArgs = "",
    [string]$LogFile = "C:\DSH\AIWORK\poc\out\elevated_last.log"
)
# Run a python script elevated, capture stdout/stderr into $LogFile.
# This machine has UAC set to elevate without prompting, so no consent dialog appears.
#
# IMPORTANT: a process started with -Verb RunAs inherits C:\Windows\System32 as its
# working directory, NOT the caller's. Every relative path inside the script (logs,
# screenshots, --out files) would then land in System32. So we cd into the workspace
# before running. Found the hard way on 2026-12-11 (screenshots written to
# C:\Windows\System32\poc\out\).
$work = "C:\DSH\AIWORK"
$dir = Split-Path -Parent $LogFile
if ($dir) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
Remove-Item $LogFile -ErrorAction SilentlyContinue

$py = "C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe"
$cmd = "Set-Location -LiteralPath '$work'; " + `
       "`"$py`" -u `"$Script`" $ScriptArgs *> `"$LogFile`" 2>&1"
$p = Start-Process -FilePath "powershell.exe" `
    -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", $cmd) `
    -Verb RunAs -PassThru -WindowStyle Hidden
$p.WaitForExit(900000) | Out-Null
"exit=$($p.ExitCode)"
if (Test-Path $LogFile) { Get-Content $LogFile } else { "no log produced" }
