#!/usr/bin/env bash
# Copy this file to p17_local_config.sh and fill in local demo secrets.
# Do not commit the real p17_local_config.sh file.

P17_AI_ADVICE_ENABLED=1
DEEPSEEK_API_KEY=YOUR_DEEPSEEK_API_KEY
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-flash
DEEPSEEK_TIMEOUT=20
DEEPSEEK_MAX_ATTEMPTS=1

# Optional but recommended for stable real-time city lookup in China.
# Create an AMap Web Service key and put it here; this is not a static city.
# P17_AMAP_KEY=YOUR_AMAP_WEB_SERVICE_KEY

# Last-resort fallback only. Prefer P17_AMAP_KEY for real-time city lookup.
# P17_DEMO_CITY=西安市
