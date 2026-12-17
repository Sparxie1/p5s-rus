@echo off
setlocal EnableExtensions DisableDelayedExpansion
"%SystemRoot%\System32\chcp.com" 65001 >nul
set "P5S_ROOT=%~dp0"
set "P5S_RESULT=1"
set "P5S_TMP_DIR="
set "P5S_CAND="
set "P5S_PREFIX="
set "P5S_CHECK="
set "P5S_EMBED_ONLY="
set "P5S_CHECK_PACKAGE="
set "PYLAUNCHER_ALLOW_INSTALL="
set "PYLAUNCHER_ALWAYS_INSTALL="
set "PYTHON_MANAGER_AUTOMATIC_INSTALL=false"
set "P5S_PY_ARCHIVE=python-3.15.3-embed-amd64.zip"
set "P5S_PY_SHA=7a81e95e5d28752c0a22b3eb6511738ce22749c78d58785bcd41678477b1be50"
set "P5S_PY_URL=https://www.python.org/ftp/python/3.15.3/%P5S_PY_ARCHIVE%"
set "P5S_SYS=%SystemRoot%\System32"
set "P5S_PS=%P5S_SYS%\WindowsPowerShell\v1.0\powershell.exe"
if /I "%~1"=="--check-package" set "P5S_CHECK=1"
if /I "%~1"=="--check-package" set "P5S_CHECK_PACKAGE=1"
if /I "%~1"=="--check-runtime" set "P5S_CHECK=1"
if /I "%~1"=="--check-embedded" set "P5S_CHECK=1"
if /I "%~1"=="--check-embedded" set "P5S_EMBED_ONLY=1"
if not "%~1"=="" if not defined P5S_CHECK goto :usage
if not "%~2"=="" goto :usage
echo Persona 5 Strikers  /  Русификатор  /  Windows
echo.
if not exist "%P5S_ROOT%wizard.py" goto :missing
if defined P5S_EMBED_ONLY goto :embedded

rem Only absolute installed executables; never run python.exe or py.exe from the unpacked ZIP.
for %%P in (python.exe) do set "P5S_CAND=%%~$PATH:P"
if /I "%P5S_CAND%"=="%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe" set "P5S_CAND="
call :probe
if not errorlevel 1 goto :start
for %%P in (py.exe) do set "P5S_CAND=%%~$PATH:P"
if /I "%P5S_CAND%"=="%LOCALAPPDATA%\Microsoft\WindowsApps\py.exe" set "P5S_CAND="
set "P5S_PREFIX=-3"
call :probe
if not errorlevel 1 goto :start
set "P5S_CAND=%SystemRoot%\py.exe"
call :probe
if not errorlevel 1 goto :start
set "P5S_CAND=%LocalAppData%\Programs\Python\Launcher\py.exe"
call :probe
if not errorlevel 1 goto :start
if defined P5S_CHECK goto :nopython

:embedded
set "P5S_PREFIX="
if /I not "%PROCESSOR_ARCHITECTURE%"=="AMD64" if /I not "%PROCESSOR_ARCHITEW6432%"=="AMD64" goto :arch
if not exist "%P5S_PS%" goto :nosystem
if not defined TEMP goto :nowrite
if not exist "%TEMP%\." goto :nowrite
set "P5S_LOCAL_ZIP=%P5S_ROOT%%P5S_PY_ARCHIVE%"
set "P5S_CACHE="
if not defined LOCALAPPDATA goto :nowrite
set "P5S_CACHE=%LOCALAPPDATA%\P5S-RU\runtime-cache"
if exist "%P5S_LOCAL_ZIP%" goto :usezip
set "P5S_LOCAL_ZIP=%P5S_CACHE%\%P5S_PY_ARCHIVE%"
if exist "%P5S_LOCAL_ZIP%" goto :usezip
if defined P5S_EMBED_ONLY goto :nozip
if not exist "%P5S_SYS%\curl.exe" goto :nosystem
echo Не найден Python 3.10+ x64. Можно воспользоваться переносной копией Python.
echo Скачать с python.org около 14 МБ? Архив останется в кэше пользователя.
echo Перед запуском проверим SHA-256. Системные программы и PATH не изменятся.
echo   %P5S_PY_URL%
echo   [1] Скачать и использовать     [2] Выйти без загрузки
"%P5S_SYS%\choice.exe" /C 12 /N
if errorlevel 2 goto :cancel
if not "%errorlevel%"=="1" goto :cancel
call :newtemp
if errorlevel 1 goto :nowrite
set "P5S_LOCAL_ZIP=%P5S_TMP_DIR%\download.zip"
echo Скачиваем Python...
"%P5S_SYS%\curl.exe" -q --fail --silent --show-error --proto "=https" --connect-timeout 15 --max-time 180 --retry 1 --max-filesize 16000000 --output "%P5S_LOCAL_ZIP%" "%P5S_PY_URL%"
if errorlevel 1 goto :nonetwork
goto :verifyzip

:usezip
echo Найден переносной Python. Проверяем архив перед распаковкой...
call :newtemp
if errorlevel 1 goto :nowrite
:verifyzip
rem Hold one read-only handle from hash through extraction: the verified bytes are the ones used.
rem No script-download/eval; no policy overrides. This is a fixed local .NET call.
"%P5S_PS%" -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $p=$env:P5S_LOCAL_ZIP; $f=[IO.File]::OpenRead($p); try { if ($f.Length -ne 13724207) { exit 11 }; $h=[Security.Cryptography.SHA256]::Create(); try { $hex=[BitConverter]::ToString($h.ComputeHash($f)).Replace('-','') } finally { $h.Dispose() }; if ($hex -ne $env:P5S_PY_SHA) { exit 11 }; $f.Position=0; Add-Type -AssemblyName System.IO.Compression; $z=[IO.Compression.ZipArchive]::new($f,[IO.Compression.ZipArchiveMode]::Read,$true); try { foreach ($e in $z.Entries) { if ($e.Name -ne $e.FullName -or [string]::IsNullOrWhiteSpace($e.Name)) { throw 'Unexpected ZIP entry' }; $d=Join-Path $env:P5S_TMP_DIR $e.Name; $o=[IO.File]::Open($d,[IO.FileMode]::CreateNew); try { $i=$e.Open(); try { $i.CopyTo($o) } finally { $i.Dispose() } } finally { $o.Dispose() } } } finally { $z.Dispose() } } finally { $f.Dispose() }"
if "%errorlevel%"=="11" goto :badhash
if errorlevel 1 goto :extractfailed
if /I "%P5S_LOCAL_ZIP%"=="%P5S_TMP_DIR%\download.zip" call :cachezip
set "P5S_CAND=%P5S_TMP_DIR%\python.exe"
call :probe
if errorlevel 1 goto :runtimefailed

:start
if defined P5S_CHECK_PACKAGE goto :package
if defined P5S_CHECK goto :smoke
"%P5S_CAND%" %P5S_PREFIX% -I -S -B -X utf8 "%P5S_ROOT%wizard.py"
set "P5S_RESULT=%errorlevel%"
goto :end
:package
"%P5S_CAND%" %P5S_PREFIX% -I -S -B -X utf8 "%P5S_ROOT%wizard.py" --check-package
set "P5S_RESULT=%errorlevel%"
goto :end
:smoke
"%P5S_CAND%" %P5S_PREFIX% -I -S -B -X utf8 -c "import pathlib,zipfile,hashlib,ssl,sqlite3,ctypes,urllib.request; print('OK: Python', __import__('sys').version.split()[0])"
set "P5S_RESULT=%errorlevel%"
goto :end

:probe
if not defined P5S_CAND exit /b 1
if not exist "%P5S_CAND%" exit /b 1
if /I "%P5S_CAND%"=="%P5S_ROOT%python.exe" exit /b 1
if /I "%P5S_CAND%"=="%P5S_ROOT%py.exe" exit /b 1
"%P5S_CAND%" %P5S_PREFIX% -I -S -B -X utf8 -c "import sys,struct,ssl,zipfile,ctypes,urllib.request; sys.exit(not (sys.version_info[:2] >= (3,10) and struct.calcsize('P') == 8))" >nul 2>nul
exit /b %errorlevel%

:newtemp
set "P5S_TMP_CAND=%TEMP%\P5S-RU-runtime-%RANDOM%-%RANDOM%-%RANDOM%"
mkdir "%P5S_TMP_CAND%" 2>nul
if errorlevel 1 exit /b 1
set "P5S_TMP_DIR=%P5S_TMP_CAND%"
exit /b 0

:cachezip
rem Cache only the verified download, never extracted executable code. Every launch rechecks it.
if not exist "%P5S_CACHE%\." mkdir "%P5S_CACHE%" >nul 2>nul
"%P5S_PS%" -NoLogo -NoProfile -NonInteractive -Command "try { [IO.File]::Copy($env:P5S_LOCAL_ZIP,(Join-Path $env:P5S_CACHE $env:P5S_PY_ARCHIVE),$false) } catch { exit 1 }" >nul 2>nul
if errorlevel 1 echo Не удалось сохранить копию в кэш. Этот запуск продолжится.
exit /b 0
:usage
echo Используйте INSTALL.cmd без аргументов.
goto :end
:missing
echo Нет wizard.py. Сначала полностью распакуйте ZIP релиза в обычную папку.
goto :end
:arch
echo Переносная сборка поддерживает Windows x64. Для другой системы нужен совместимый Python и игра.
goto :end
:nosystem
echo Не найдены штатные средства Windows. Установите Python 3.10+ x64 с python.org.
goto :end
:nopython
echo Не найден совместимый локальный Python 3.10+ x64.
goto :end
:nozip
echo Для автономной проверки положите официальный ZIP Python рядом с INSTALL.cmd.
goto :end
:nowrite
echo Нет доступа к временной папке пользователя. Проверьте свободное место и права.
goto :end
:nonetwork
echo Загрузка не удалась. Проверьте сеть или скачайте архив вручную:
echo %P5S_PY_URL%
echo Положите ZIP рядом с INSTALL.cmd и повторите запуск.
goto :end
:badhash
echo Архив Python не прошёл проверку размера или SHA-256. Он НЕ запущен.
echo Уберите только этот повреждённый архив и скачайте официальный заново:
echo "%P5S_LOCAL_ZIP%"
echo %P5S_PY_URL%
goto :end
:extractfailed
echo Распаковка Python не удалась. Проверьте свободное место, TEMP и ограничения Windows.
goto :end
:runtimefailed
echo Не удалось запустить проверенный Python. Используйте поддерживаемую Windows x64 и Python с python.org.
goto :end
:cancel
echo Загрузка отменена. Игра не изменена.
set "P5S_RESULT=0"
:end
if defined P5S_TMP_DIR rd /s /q "%P5S_TMP_DIR%" 2>nul
if not defined P5S_CHECK pause
exit /b %P5S_RESULT%
