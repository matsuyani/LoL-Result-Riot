@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist "app.py" goto unpack
where py >nul 2>nul
if errorlevel 1 goto usepython
py -3 app.py
if not errorlevel 1 exit /b 0
if errorlevel 2 goto usepython
goto launcherror
:usepython
for %%V in (315 314 313 312 311 310) do (
    if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" (
        "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" app.py
        if errorlevel 1 goto launcherror
        exit /b 0
    )
)
python app.py
if not errorlevel 1 exit /b 0
:launcherror
echo.
echo 起動できませんでした。Python 3.10以上が必要です。
echo Pythonを初めて入れる場合は、下記の公式サイトで Python 3.14 の
echo Windows installer (64-bit) を選び、Add python.exe to PATH にチェックを入れます。
echo https://www.python.org/downloads/windows/
echo インストール後、もう一度 start.bat を開いてください。
echo すでにPythonがある場合は、この画面の上部のエラーを確認してください。
pause
exit /b 1
:unpack
echo ZIPを右クリックし「すべて展開」してから、展開先の start.bat を開いてください。
pause
exit /b 1
