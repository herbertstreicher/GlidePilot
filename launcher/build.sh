set -eu
here="$(cd "$(dirname "$0")" && pwd)"
out="${1:?Pass a staging folder containing the verified GlidePilot.app}"
test -d "$out/GlidePilot.app"
app="$out/GlidePilot Start.app"
if [ -e "$app" ]; then echo "Use a fresh staging folder" >&2; exit 1; fi
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$out/GlidePilot.app/Contents/Resources/GlidePilot.icns" "$app/Contents/Resources/"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.glidepilot.keychainlauncher</string>
<key>CFBundleExecutable</key><string>Start</string>
<key>CFBundleName</key><string>GlidePilot Start</string>
<key>CFBundleDisplayName</key><string>GlidePilot Start</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleIconFile</key><string>GlidePilot.icns</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
/Library/Developer/CommandLineTools/usr/bin/clang -isysroot /Library/Developer/CommandLineTools/SDKs/MacOSX.sdk -O2 -fobjc-arc -fmodules-cache-path="$here/cache" -mmacosx-version-min=14.0 -framework Cocoa -framework Security "$here/Start.m" -o "$app/Contents/MacOS/Start"
codesign --force --options runtime -s - "$app"
codesign --verify --strict "$app"
"$app/Contents/MacOS/Start" --self-test
