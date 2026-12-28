@echo off
setlocal
"%~dp0runtime\python.exe" -I -B "%~dp0assets\preview_session.py" doctor --bundle-zip "%~dp0retained-stage-a.zip" --bundle "%~dp0bundle" --package-root "%~dp0runtime\Lib\site-packages\marketworld" --approved-b0 "%~dp0assets\safe-private-commitments.json" --artifact-helper "%~dp0assets\artifact_manifest.py" --deriver "%~dp0assets\derive_private_inputs_v1.py"
exit /b %ERRORLEVEL%
