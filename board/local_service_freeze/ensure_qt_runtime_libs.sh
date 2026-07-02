#!/bin/sh
# Prepare private runtime libraries for the Qt demo client.
# This avoids changing global /lib64 or /usr/lib links.

set -eu

BASE=/root/project/preView_board_local_demo_freeze
QTLIBFIX="$BASE/qtlibfix"
LIBGCC_CANDIDATE="${P15_QT_LIBGCC_CANDIDATE:-/root/dp26_cups_overlay_backup_20240724_210146/usr/lib/libgcc_s.so.1}"
LIBPNG_CANDIDATE="${P15_QT_LIBPNG_CANDIDATE:-/usr/lib/libpng16.so.16.43.0}"

echo "===== ensure Qt runtime libs ====="
echo "BASE=$BASE"
echo "QTLIBFIX=$QTLIBFIX"
echo "LIBGCC_CANDIDATE=$LIBGCC_CANDIDATE"
echo "LIBPNG_CANDIDATE=$LIBPNG_CANDIDATE"

check_candidate() {
    path="$1"
    name="$2"
    [ -f "$path" ] || {
        echo "ERROR: missing $name candidate: $path"
        exit 1
    }
    if strings "$path" 2>/dev/null | grep -qx 'GLIBC_2.27'; then
        echo "ERROR: $name candidate is old-world/GLIBC_2.27: $path"
        exit 1
    fi
}

check_candidate "$LIBGCC_CANDIDATE" "libgcc_s.so.1"
check_candidate "$LIBPNG_CANDIDATE" "libpng16.so.16"

mkdir -p "$QTLIBFIX"
cp -f "$LIBGCC_CANDIDATE" "$QTLIBFIX/libgcc_s.so.1"
cp -f "$LIBPNG_CANDIDATE" "$QTLIBFIX/libpng16.so.16.43.0"
ln -sfn libpng16.so.16.43.0 "$QTLIBFIX/libpng16.so.16"
ln -sfn libpng16.so.16.43.0 "$QTLIBFIX/libpng16.so"
chmod 755 "$QTLIBFIX/libgcc_s.so.1" "$QTLIBFIX/libpng16.so.16.43.0"

echo "QTLIBFIX contents:"
ls -l "$QTLIBFIX"
echo "===== Qt runtime libs ready ====="
