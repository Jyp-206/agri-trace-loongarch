@echo off
rem Copy this file to p17_local_config.cmd and fill in local demo secrets.
rem Do not commit the real p17_local_config.cmd file.

set "P17_AI_ADVICE_ENABLED=1"
set "DEEPSEEK_API_KEY=YOUR_DEEPSEEK_API_KEY"
set "DEEPSEEK_BASE_URL=https://api.deepseek.com"
set "DEEPSEEK_MODEL=deepseek-v4-flash"
set "DEEPSEEK_TIMEOUT=20"

rem Optional but recommended for stable real-time city lookup in China.
rem Create an AMap Web Service key and put it here; this is not a static city.
rem set "P17_AMAP_KEY=YOUR_AMAP_WEB_SERVICE_KEY"

rem Last-resort fallback only. Prefer P17_AMAP_KEY for real-time city lookup.
rem set "P17_DEMO_CITY=西安市"
