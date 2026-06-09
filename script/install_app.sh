#!/usr/bin/env bash
# Build a release binary, wrap it in a proper .app bundle with icon + Info.plist,
# ad-hoc sign it, and install to /Applications.
#
# Usage:
#   script/install_app.sh                 # install to /Applications
#   script/install_app.sh --user          # install to ~/Applications instead
#   script/install_app.sh --dest /path    # custom destination
#   script/install_app.sh --no-launch     # don't open the app after install
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

APP_DISPLAY_NAME="AI Trading Dashboard"
APP_EXEC_NAME="AITradingDashboard"
BUNDLE_ID="com.brandon.aitradingdashboard"
SOURCE_PRODUCT="TradingDashboard" # Swift package product name
DEST_DIR="/Applications"
LAUNCH_AFTER=true
SWIFT_BUILD_ARGS=(-c release --product "$SOURCE_PRODUCT")
if [[ -n "${SWIFT_BUILD_SCRATCH_PATH:-}" ]]; then
    SWIFT_BUILD_ARGS+=(--scratch-path "$SWIFT_BUILD_SCRATCH_PATH")
fi

while [[ $# -gt 0 ]]; do
    case "$1" in
        --user)
            DEST_DIR="$HOME/Applications"
            shift
            ;;
        --dest)
            DEST_DIR="$2"
            shift 2
            ;;
        --no-launch)
            LAUNCH_AFTER=false
            shift
            ;;
        -h|--help)
            sed -n '2,11p' "$0"
            exit 0
            ;;
        *)
            echo "Unknown argument: $1" >&2
            exit 2
            ;;
    esac
done

mkdir -p "$DEST_DIR"
BUNDLE="$DEST_DIR/$APP_DISPLAY_NAME.app"

cd "$ROOT"

echo "==> Building release binary"
swift build "${SWIFT_BUILD_ARGS[@]}"
BIN_PATH="$(swift build "${SWIFT_BUILD_ARGS[@]}" --show-bin-path)/$SOURCE_PRODUCT"
if [[ ! -x "$BIN_PATH" ]]; then
    echo "Release binary not found at $BIN_PATH" >&2
    exit 1
fi

echo "==> Generating icon"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
ICONSET="$TMP_DIR/AppIcon.iconset"
ICNS="$TMP_DIR/AppIcon.icns"
swift "$ROOT/script/make_icon.swift" "$ICONSET"
iconutil -c icns "$ICONSET" -o "$ICNS"

echo "==> Quitting any running instance"
osascript -e "tell application \"$APP_DISPLAY_NAME\" to quit" >/dev/null 2>&1 || true
pkill -x "$APP_EXEC_NAME" >/dev/null 2>&1 || true
sleep 0.5

echo "==> Assembling bundle at $BUNDLE"
rm -rf "$BUNDLE"
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources"
cp "$BIN_PATH" "$BUNDLE/Contents/MacOS/$APP_EXEC_NAME"
chmod +x "$BUNDLE/Contents/MacOS/$APP_EXEC_NAME"
cp "$ICNS" "$BUNDLE/Contents/Resources/AppIcon.icns"

VERSION="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo "1.0")"
BUILD_DATE="$(date -u +%Y%m%d%H%M)"

cat > "$BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>$APP_DISPLAY_NAME</string>
  <key>CFBundleDisplayName</key>
  <string>$APP_DISPLAY_NAME</string>
  <key>CFBundleIdentifier</key>
  <string>$BUNDLE_ID</string>
  <key>CFBundleExecutable</key>
  <string>$APP_EXEC_NAME</string>
  <key>CFBundleVersion</key>
  <string>$BUILD_DATE</string>
  <key>CFBundleShortVersionString</key>
  <string>$VERSION</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>LSApplicationCategoryType</key>
  <string>public.app-category.finance</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSPrincipalClass</key>
  <string>NSApplication</string>
  <key>NSHumanReadableCopyright</key>
  <string>Local build</string>
</dict>
</plist>
PLIST

echo "==> Ad-hoc signing"
# --force replaces any signature carried over from a previous build of the binary.
codesign --force --deep --sign - --timestamp=none "$BUNDLE"
codesign --verify --verbose=1 "$BUNDLE"

# Strip the quarantine flag (set when files come from network/temp dirs) so the
# user doesn't get the "downloaded from the internet" warning on first launch.
xattr -dr com.apple.quarantine "$BUNDLE" 2>/dev/null || true

# Force Launch Services to pick up the new bundle id / icon immediately.
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister \
    -f "$BUNDLE" >/dev/null 2>&1 || true

echo
echo "Installed: $BUNDLE"
echo "Version:   $VERSION (build $BUILD_DATE)"

if $LAUNCH_AFTER; then
    echo "==> Launching"
    /usr/bin/open "$BUNDLE"
fi
