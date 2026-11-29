@echo off
setlocal
set DREAMINA=%USERPROFILE%\bin\dreamina.exe
for /f "usebackq delims=" %%H in (`powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$u=$env:USERPROFILE; if ([string]::IsNullOrEmpty($u)) {if ([string]::IsNullOrEmpty($env:HOMEPATH)) {$u='~'} else {$d=$env:HOMEDRIVE; if ($null -eq $d) {$d=''}; $u=$d+$env:HOMEPATH}}; $o=$env:ART_CANVAS_HOME; if ($null -ne $o) {$o=$o.Trim()}; if ($o) {if ($o.StartsWith('~')) {$i=1; while ($i -lt $o.Length -and $o[$i] -ne '/' -and $o[$i] -ne '\') {$i++}; $t=$o.Substring(1,$i-1); $s=$o.Substring($i); if ($i -eq 1 -or $t -ceq $env:USERNAME) {$o=$u+$s} else {$h=$u.TrimEnd([char[]]@('/','\')); if ($env:USERNAME -ceq [IO.Path]::GetFileName($h)) {$o=(Join-Path ([IO.Path]::GetDirectoryName($h)) $t)+$s}}}; [IO.Path]::GetFullPath($o)} else {$b=$env:APPDATA; if ([string]::IsNullOrEmpty($b)) {$b=$u}; Join-Path $b 'art-canvas'}"`) do set "ART_CANVAS_DATA_HOME=%%H"
if not defined ART_CANVAS_DATA_HOME exit /b 1
echo.
echo === ??CLI?? ===
echo.
cd /d "%~dp0\..\.."
"%DREAMINA%" login
"%DREAMINA%" user_credit
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $p=Join-Path $env:ART_CANVAS_DATA_HOME 'api.env'; New-Item -ItemType Directory -Force -Path $env:ART_CANVAS_DATA_HOME | Out-Null; $lines=@(); if (Test-Path -LiteralPath $p) {$lines=@([IO.File]::ReadAllLines($p))}; $lines=@($lines | Where-Object {$_ -notmatch '^\s*(JIMENG_USE_WSL|DREAMINA_BIN)\s*='}); $lines += 'JIMENG_USE_WSL=0'; $lines += ('DREAMINA_BIN=' + $env:DREAMINA); [IO.File]::WriteAllLines($p,[string[]]$lines,[Text.UTF8Encoding]::new($false))"
if errorlevel 1 exit /b 1
echo.
echo ??
pause
