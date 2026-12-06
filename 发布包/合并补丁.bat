@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  合并分卷补丁（3卷 -^> 汉化补丁.mm8p）
echo ============================================
echo.
set "SZ=C:\Program Files\7-Zip\7z.exe"
if not exist "%SZ%" set "SZ=7z"
if exist "汉化补丁.mm8p" (
  echo 汉化补丁.mm8p 已存在，跳过合并。
  goto VERIFY
)
"%SZ%" x -y "汉化补丁.7z.001"
if errorlevel 1 (
  echo ★ 合并失败：请确认三个分卷文件都在本目录。
  pause
  exit /b 1
)
:VERIFY
echo.
echo 合并完成。当前目录文件：
dir /b *.mm8p 2>nul
echo.
echo 请核对 汉化补丁.mm8p 大小约 228 MB。
echo 然后把日版原盘 4 个 bin 放到本目录，双击 应用补丁.bat。
echo.
pause
