#!/bin/sh
# Build Sakura.app into a folder (default ~/Applications): a Dock launcher that opens a new
# Terminal window, which opens the desk (install.sh's Terminal hook does that part).
# It's built on your Mac, so it isn't quarantined: no Gatekeeper warning, no developer ID needed.
# The first time, macOS asks to let Sakura control Terminal; that's how it opens the window.
set -e
OUT="${1:-$HOME/Applications}"
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$OUT/Sakura.app"
mkdir -p "$OUT"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Sakura</string>
  <key>CFBundleDisplayName</key><string>Sakura</string>
  <key>CFBundleIdentifier</key><string>io.github.sakura-desk.launcher</string>
  <key>CFBundleExecutable</key><string>Sakura</string>
  <key>CFBundleIconFile</key><string>Sakura</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSAppleEventsUsageDescription</key><string>Sakura opens a new Terminal window for your desk.</string>
</dict>
</plist>
EOF
cat > "$APP/Contents/MacOS/Sakura" <<'EOF'
#!/bin/sh
# Sakura.app: open a new Terminal window; the desk opens in it.
if pgrep -xq Terminal; then
  osascript -e 'tell application "Terminal"' -e 'do script ""' -e 'activate' -e 'end tell' >/dev/null
else
  open -a Terminal                             # its first window opens the desk
fi
EOF
chmod +x "$APP/Contents/MacOS/Sakura"
python3 "$HERE/make_icon.py" "$APP/Contents/Resources/Sakura.icns" >/dev/null 2>&1 || true
touch "$APP"
echo "$APP"
