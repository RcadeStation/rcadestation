#!/bin/sh
# The WinFsp installer the Windows setup offers (windows/hooks.nsh), fetched before a Windows
# build and checked against its known SHA-256 (WinFsp 2.2, GPLv3 with the FLOSS exception).
set -e
cd "$(dirname "$0")"
SUM=36ce01f9eedbbe6842b7fb4bedc79d7d4f71983e8aceb6877b46a07b331c7e19
[ -f winfsp.msi ] && echo "$SUM  winfsp.msi" | sha256sum -c --quiet 2>/dev/null && exit 0
curl -fsSL -o winfsp.msi.part https://github.com/winfsp/winfsp/releases/download/v2.2/winfsp-2.2.26323.msi
echo "$SUM  winfsp.msi.part" | sha256sum -c --quiet
mv winfsp.msi.part winfsp.msi
