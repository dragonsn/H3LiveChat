@echo off
setlocal
pushd "%~dp0" || exit /b 1
"python\python.exe" -B -X utf8 scripts\portable.py --stop %*
set "code=%errorlevel%"
popd
if not "%code%"=="0" pause
exit /b %code%
