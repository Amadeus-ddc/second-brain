#!/bin/bash
# Build a relocatable, locally signed launcher next to the vault. No installation step.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$here/../../.." && pwd)
destination=${1:-$root/第二大脑.app}
if [[ -e "$destination" || -L "$destination" || "$destination" != *.app ]]; then
    echo "请为构建产物指定一个尚不存在的 .app 路径，已有文件将保留。" >&2
    exit 1
fi
mkdir -p "$(dirname "$destination")"
stage=$(mktemp -d "$(dirname "$destination")/.build-desk.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
bundle="$stage/第二大脑.app"
mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources" "$stage/Desk.iconset"
cp "$here/Info.plist" "$bundle/Contents/Info.plist"
/usr/bin/plutil -lint "$bundle/Contents/Info.plist"
/usr/bin/xcrun swiftc -swift-version 5 -O -target "$(uname -m)-apple-macosx13.0" \
  -framework WebKit -framework AppKit "$here/DeskApp.swift" "$here/Talk.swift" -o "$bundle/Contents/MacOS/ReadingDesk"
/usr/bin/xcrun swift "$here/Icon.swift" "$stage/Desk.iconset"
/usr/bin/iconutil -c icns "$stage/Desk.iconset" -o "$bundle/Contents/Resources/Desk.icns"
/usr/bin/codesign --force --sign - "$bundle"
/usr/bin/codesign --verify --strict "$bundle"
mv "$bundle" "$destination"
echo "已构建 $destination"
