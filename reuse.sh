set -eu
repo="$(cd "$(dirname "$0")" && pwd)"
src="${2:-$repo/../GlidePilot-0.11.2/GlidePilot.app}"
test -d "$src"
mkdir -p "${1:?Pass a fresh staging folder}"
dst="$(cd "$1" && pwd)/GlidePilot.app"
cd "$repo/GlidePilot"

# The bundled helper can only be reused if its source is unchanged.
echo "96167f625bda177e3925bbc72d762ce09ea3f7a5a289e4a8ed1fcd35b2dec52d  macos/pad.c" | shasum -a 256 -c -
if [ -e "$dst" ]; then echo "Use a fresh staging directory" >&2; exit 1; fi
cp -cR "$src" "$dst"
d="$dst/Contents"
pilot="$d/Resources/pilot"
/Library/Developer/CommandLineTools/usr/bin/clang -isysroot /Library/Developer/CommandLineTools/SDKs/MacOSX.sdk -Os -arch arm64 -mmacosx-version-min=14.0 macos/main.c -o "$d/MacOS/GlidePilot"
cp tests/voice_smoke.py "$pilot/"
cp *.py "$pilot/"
cp tests/gui_smoke.py "$pilot/"
cp tests/fixtures/action_question.wav "$pilot/tests/fixtures/"
cp README.md "$d/Resources/README.md"
/usr/libexec/PlistBuddy -c "Set CFBundleIdentifier local.glidepilot.optic" -c "Set NSScreenCaptureUsageDescription Share target window images, or all active displays while streaming to OpenAI." -c "Set CFBundleVersion 38" -c "Set CFBundleShortVersionString 0.11.2" -c "Set CFBundleDisplayName GlidePilot 0.11.2" "$d/Info.plist"
codesign --force --sign - "$dst"
codesign --verify --strict "$dst"
"$d/MacOS/GlidePilot" --smoke-test
