@echo off
setlocal

set "SCRIPT_DIR=%~dp0"

if "%P17_LOCAL_CONFIG_FILE%"=="" set "P17_LOCAL_CONFIG_FILE=%SCRIPT_DIR%p17_local_config.cmd"
if exist "%P17_LOCAL_CONFIG_FILE%" (
  echo Loading local P17 config: %P17_LOCAL_CONFIG_FILE%
  call "%P17_LOCAL_CONFIG_FILE%"
) else (
  echo Local P17 config not found, using process environment and template fallback.
  echo To enable DeepSeek automatically, copy p17_local_config.example.cmd to p17_local_config.cmd.
)

if not "%~1"=="" (
  set "P17_PUBLIC_BASE_URL=%~1"
)

if "%P17_PUBLIC_BASE_URL%"=="" (
  echo ERROR: provide the public HTTPS tunnel URL.
  echo Example:
  echo   start_p17_laptop_server.bat https://trace.example.com
  exit /b 2
)

if "%P17_HOST%"=="" set "P17_HOST=0.0.0.0"
if "%P17_PORT%"=="" set "P17_PORT=18080"
if "%P17_DATA_DIR%"=="" set "P17_DATA_DIR=%SCRIPT_DIR%data"

set "PYTHONPATH=%SCRIPT_DIR%;%PYTHONPATH%"

echo Starting P17 laptop traceability service
echo Local URL:  http://127.0.0.1:%P17_PORT%
echo Public URL: %P17_PUBLIC_BASE_URL%
echo Data dir:   %P17_DATA_DIR%
if /I "%P17_AI_ADVICE_ENABLED%"=="1" (
  echo AI advice: enabled
) else (
  echo AI advice: template fallback unless P17_AI_ADVICE_ENABLED=1
)
if "%DEEPSEEK_MODEL%"=="" set "DEEPSEEK_MODEL=deepseek-v4-flash"
if "%DEEPSEEK_BASE_URL%"=="" set "DEEPSEEK_BASE_URL=https://api.deepseek.com"
echo DeepSeek model: %DEEPSEEK_MODEL%
echo DeepSeek base:  %DEEPSEEK_BASE_URL%
if "%DEEPSEEK_API_KEY%"=="" (
  echo DeepSeek key:   missing
) else (
  echo DeepSeek key:   configured
)
if "%P17_AMAP_KEY%"=="" (
  echo AMap key:       missing
) else (
  echo AMap key:       configured
)

python -m laptop_traceability.server
