@echo off
setlocal
if "%~1"=="" (
 echo Use: RunReference.cmd "protected-session-file-path"
 exit /b 2
)
"%~dp0participant-runtime\python.exe" -I -B "%~dp0assets\run_reference.py" "%~1" --sdk "%~dp0assets\bound_admission_sdk.py"
exit /b %ERRORLEVEL%
