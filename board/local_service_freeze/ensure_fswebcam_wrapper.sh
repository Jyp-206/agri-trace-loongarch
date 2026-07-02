#!/bin/sh
# Create the private fswebcam wrapper used on the current BSP.
# It avoids changing global /lib64 or /usr/lib libpng symlinks.

set -eu

BASE=/root/project/preView_board_local_demo_freeze
LIBFIX="$BASE/libfix"
WRAPPER="$BASE/fswebcam_newpng"
LIBPNG_CANDIDATE="${P12_3_LIBPNG_CANDIDATE:-/usr/lib/libpng16.so.16.43.0}"

echo "===== ensure fswebcam wrapper ====="
echo "BASE=$BASE"
echo "LIBPNG_CANDIDATE=$LIBPNG_CANDIDATE"

if [ ! -x /bin/fswebcam ]; then
    echo "ERROR: /bin/fswebcam missing or not executable"
    exit 1
fi

if [ ! -f "$LIBPNG_CANDIDATE" ]; then
    echo "ERROR: libpng candidate missing: $LIBPNG_CANDIDATE"
    exit 1
fi

mkdir -p "$LIBFIX"
ln -sfn "$LIBPNG_CANDIDATE" "$LIBFIX/libpng16.so.16"

printf '%s\n' '#!/bin/sh' \
'BASE=/root/project/preView_board_local_demo_freeze' \
'exec env LD_LIBRARY_PATH="$BASE/libfix${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" /bin/fswebcam "$@"' \
> "$WRAPPER"

chmod 755 "$WRAPPER"

echo "WRAPPER=$WRAPPER"
echo "LIBFIX_LINK=$(ls -l "$LIBFIX/libpng16.so.16" 2>/dev/null)"
echo "P12_3_FSWEBCAM_BIN=$WRAPPER"
echo "===== wrapper ready ====="
