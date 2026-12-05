@echo off
chcp 65001 > nul
cd /d "%~dp0"
echo === Сборка ZapretControl (onedir + ZIP) ===
:: presets.json — канонический источник стратегий (редактируется напрямую)

if exist "%~dp0build\testenv\Scripts\python.exe" (
    set "PY_EXE=%~dp0build\testenv\Scripts\python.exe"
    set "PY_ARGS="
) else (
    set "PY_EXE=py"
    set "PY_ARGS=-3.11"
)
echo Python: "%PY_EXE%" %PY_ARGS%

"%PY_EXE%" %PY_ARGS% -m pytest tests -q --basetemp="%~dp0build\pytest-tmp"
if errorlevel 1 exit /b 1
"%PY_EXE%" %PY_ARGS% -m ruff check zapret_core.py zapret_measurements.py zapret_network.py zapret_runtime.py zapret_search.py zapret_watchdog.py zapret_app.pyw core ui
if errorlevel 1 exit /b 1
"%PY_EXE%" %PY_ARGS% -m ruff check --select=E9,F63,F7,F82 tgproxy tests utils\preview_ui.py utils\benchmark_ui.py
if errorlevel 1 exit /b 1

"%PY_EXE%" %PY_ARGS% -m PyInstaller --noconfirm --distpath "%~dp0dist" --workpath "%~dp0build\pyinstaller" ZapretControl.spec
if errorlevel 1 exit /b 1

if not exist "%~dp0dist\ZapretControl\ZapretControl.exe" (
    echo [ОШИБКА] сборка не удалась — смотрите вывод выше.
    pause
    exit /b 1
)

echo Упаковка в ZapretControl.zip ...
powershell -NoProfile -Command "Compress-Archive -LiteralPath 'dist\ZapretControl' -DestinationPath 'ZapretControl.zip' -Force -ErrorAction Stop"
if errorlevel 1 exit /b 1
powershell -NoProfile -Command "((Get-FileHash 'ZapretControl.zip' -Algorithm SHA256).Hash.ToLowerInvariant() + '  ZapretControl.zip') | Set-Content 'ZapretControl.zip.sha256' -Encoding ascii"
if errorlevel 1 exit /b 1

echo.
if exist "%~dp0ZapretControl.zip" (
    echo Готово: "%~dp0ZapretControl.zip"  ^(внутри папка ZapretControl^)
) else (
    echo [ОШИБКА] не удалось создать ZIP.
)
pause
