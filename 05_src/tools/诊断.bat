@echo off
chcp 936 >nul 2>&1
setlocal
title MedCompanion 诊断
cd /d "%~dp0"

set "HERE=%~dp0"
set "REPORT=%HERE%诊断报告.txt"

echo ==================================================
echo   MedCompanion 诊断
echo ==================================================
echo.

rem ---------- 一、优先用 Python 跑完整自检 ----------
rem 注意：这里刻意不用 if(...) 块包住 set 与引用，cmd 会在解析整块时就展开
rem       %VAR%，导致块内刚 set 的值取不到（延迟展开陷阱）。
set "PY="
where python >nul 2>nul
if not errorlevel 1 (
  python -c "import sys" >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=py -3"
  )
)

set "SC="
if exist "%HERE%diagnose.py" set "SC=%HERE%diagnose.py"
if not defined SC if exist "%HERE%tools\diagnose.py" set "SC=%HERE%tools\diagnose.py"

if not defined PY goto USE_PS
if not defined SC (
  echo [提示] 检测到 Python，但没找到 diagnose.py，改用 PowerShell 简易诊断。
  echo.
  goto USE_PS
)

echo [模式] Python 完整自检（%PY%）
echo.
%PY% "%SC%" --out "%REPORT%"
if exist "%REPORT%" goto REPORTED

echo.
echo [提示] Python 自检没有生成报告，改用 PowerShell 再试一次。
echo.

:USE_PS
rem ---------- 二、没有 Python：PowerShell 简易诊断 ----------
echo [模式] PowerShell 简易诊断（不依赖 Python）
echo.
where powershell >nul 2>nul
if errorlevel 1 goto NOPS

rem 下面这一整行是 PowerShell 脚本（自动生成，约 3.9K 字符）。
rem 要改就改 _anxin_build\audit\make_ops_bats.py 重新生成，别直接手改这一行。
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$L=New-Object System.Collections.ArrayList; $P=0; foreach($x in 8017..8057){$c=New-Object Net.Sockets.TcpClient;try{$c.Connect('127.0.0.1',$x);[void]$L.Add($x);if($P -eq 0){$P=$x}}catch{};try{$c.Close()}catch{}}; if($P -eq 0){$P=8017}; $R=New-Object System.Collections.ArrayList; [void]$R.Add('============================================================'); [void]$R.Add(' MedCompanion 诊断报告（PowerShell 简易版）'); [void]$R.Add(' 生成时间：' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')); [void]$R.Add(' 说明：本机没有 Python，只做基础检查。'); [void]$R.Add('       装了 Python 再跑 tools\diagnose.py 可以得到完整自检。'); [void]$R.Add('============================================================'); [void]$R.Add(''); [void]$R.Add('【一、后端端口】'); if($L.Count -gt 0){[void]$R.Add('[OK] 8017~8057 监听中：' + ($L -join ', '))}else{[void]$R.Add('[FAIL] 8017~8057 均无监听 —— 后端没有启动')}; [void]$R.Add('[OK] 本次探测使用端口：' + $P); [void]$R.Add(''); [void]$R.Add('【二、接口】'); $base='http://127.0.0.1:' + $P; try{$h=Invoke-WebRequest -Uri ($base + '/api/health') -UseBasicParsing -TimeoutSec 8;[void]$R.Add('[OK] /api/health：HTTP ' + $h.StatusCode);[void]$R.Add('     ' + $h.Content.Substring(0,[Math]::Min(700,$h.Content.Length)))}catch{[void]$R.Add('[FAIL] /api/health 请求失败：' + $_.Exception.Message)}; try{$g=Invoke-WebRequest -Uri ($base + '/api/diag') -UseBasicParsing -TimeoutSec 12;[void]$R.Add('[OK] /api/diag：HTTP ' + $g.StatusCode);[void]$R.Add('     ' + $g.Content.Substring(0,[Math]::Min(1600,$g.Content.Length)))}catch{[void]$R.Add('[WARN] /api/diag 请求失败（打包件较旧时没有此接口）：' + $_.Exception.Message)}; [void]$R.Add(''); [void]$R.Add('【三、关键文件】'); foreach($f in @('MedCompanion.exe','backend\MedCompanionBackend.exe','Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll','WebView2Loader.dll')){if(Test-Path $f){$i=Get-Item $f;[void]$R.Add('[OK] ' + $f + '：' + [Math]::Round($i.Length/1KB,1) + ' KB')}else{[void]$R.Add('[FAIL] ' + $f + '：缺失')}}; [void]$R.Add(''); [void]$R.Add('【四、WebView2 Runtime】'); $w=''; try{$w=(Get-ItemProperty -Path 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}' -Name pv -ErrorAction Stop).pv}catch{}; if($w -eq $null){$w=''}; if($w -eq ''){try{$w=(Get-ItemProperty -Path 'HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}' -Name pv -ErrorAction Stop).pv}catch{}}; if($w -ne '' -and $w -ne $null){[void]$R.Add('[OK] 已安装 ' + $w)}else{[void]$R.Add('[FAIL] 未检测到 WebView2 Runtime（界面会退回浏览器模式）')}; [void]$R.Add(''); [void]$R.Add('【五、日志文件】'); foreach($g in @('MedCompanion.log','backend\_internal\startup.log',($env:LOCALAPPDATA + '\MedCompanion\startup.log'),($env:TEMP + '\MedCompanion-startup.log'))){if(Test-Path $g){$i=Get-Item $g;[void]$R.Add('[OK] ' + $g + '：' + $i.Length + ' B，修改于 ' + $i.LastWriteTime.ToString('MM-dd HH:mm:ss'))}else{[void]$R.Add('[--] ' + $g + '：不存在')}}; [void]$R.Add(''); [void]$R.Add('【六、磁盘】'); try{$dr=New-Object System.IO.DriveInfo([System.IO.Path]::GetPathRoot((Get-Location).Path));[void]$R.Add('[OK] ' + $dr.Name + ' 剩余 ' + [Math]::Round($dr.AvailableFreeSpace/1GB,1) + ' GB / 共 ' + [Math]::Round($dr.TotalSize/1GB,1) + ' GB')}catch{[void]$R.Add('[WARN] 磁盘信息读取失败')}; [void]$R.Add(''); [void]$R.Add('【七、进程】'); $pr=Get-Process -Name MedCompanionBackend -ErrorAction SilentlyContinue; if($pr){[void]$R.Add('[OK] MedCompanionBackend.exe 运行中，PID ' + $pr.Id)}else{[void]$R.Add('[WARN] MedCompanionBackend.exe 未运行')}; $pr2=Get-Process -Name MedCompanion -ErrorAction SilentlyContinue; if($pr2){[void]$R.Add('[OK] MedCompanion.exe 运行中，PID ' + $pr2.Id)}else{[void]$R.Add('[WARN] MedCompanion.exe 未运行')}; $txt=$R -join [System.Environment]::NewLine; $out='诊断报告.txt'; try{[System.IO.File]::WriteAllText($out,$txt,(New-Object System.Text.UTF8Encoding($true)));Write-Output $txt;Write-Output '';Write-Output ('报告已写入：' + (Get-Location).Path + '\' + $out)}catch{Write-Output ('[FAIL] 写报告失败：' + $_.Exception.Message);Write-Output $txt}"

if exist "%REPORT%" goto REPORTED

echo.
echo [!] 报告没有生成。下面把端口和进程信息直接打印出来：
echo.
netstat -ano | findstr /R /C:":8017 " /C:":8018 " /C:":8019 " /C:":8020 " /C:":8030 "
echo.
tasklist /FI "IMAGENAME eq MedCompanion.exe" /FO TABLE
tasklist /FI "IMAGENAME eq MedCompanionBackend.exe" /FO TABLE
echo.
pause
exit /b 1

:NOPS
echo [FAIL] 找不到 powershell，无法自动诊断。
echo        请手动采集：
echo          1) netstat -ano ^| findstr :8017
echo          2) 包目录下的 MedCompanion.log
echo          3) backend\_internal\startup.log
echo        发给开发即可。
echo.
pause
exit /b 1

:REPORTED
echo.
echo --------------------------------------------------
echo  报告：%REPORT%
echo --------------------------------------------------
if exist "%REPORT%" (
  start "" notepad "%REPORT%"
) else (
  echo [!] 报告文件不存在，请把上面的控制台输出截图发回。
)
echo.
echo 建议把「诊断报告.txt」和日志一起发回给开发。
echo.
pause
exit /b 0
