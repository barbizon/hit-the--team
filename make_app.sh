#!/bin/zsh
# Builds "Hit the team.app" in ~/Applications: it starts app.py if it is not running and opens the page in its own window.
set -e
cd "${0:A:h}"
APP=~/Applications/"Hit the team.app"
PY=$(command -v python3)
TMP=$(mktemp -d); trap 'rm -rf $TMP' EXIT
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$TMP/i.iconset"

cat > "$TMP/icon.swift" <<'S'
import AppKit
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8, samplesPerPixel: 4,
                           hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
NSColor(red: 0.66, green: 0.32, blue: 0.16, alpha: 1).setFill()
NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 185, yRadius: 185).fill()
let s = NSAttributedString(string: "🍻", attributes: [.font: NSFont.systemFont(ofSize: 540)])
s.draw(at: NSPoint(x: 512 - s.size().width / 2, y: 512 - s.size().height / 2))
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
S
swift "$TMP/icon.swift" "$TMP/icon.png"
for n in 16 32 128 256 512; do
  sips -z $n $n "$TMP/icon.png" --out "$TMP/i.iconset/icon_${n}x${n}.png" >/dev/null
  sips -z $((n*2)) $((n*2)) "$TMP/icon.png" --out "$TMP/i.iconset/icon_${n}x${n}@2x.png" >/dev/null
done
iconutil -c icns "$TMP/i.iconset" -o "$APP/Contents/Resources/icon.icns"

cat > "$APP/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Hit the team</string>
<key>CFBundleIdentifier</key><string>local.hit-the-team</string>
<key>CFBundleExecutable</key><string>launch</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
</dict></plist>
P

cat > "$APP/Contents/MacOS/launch" <<L
#!/bin/zsh
# an app started from the Dock does not get the terminal's PATH: claude and codex live in ~/.local/bin
export PATH="\$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:\$PATH"
URL=http://127.0.0.1:7799/
up() { curl -s -o /dev/null -m 1 \$URL }
if ! up; then
  # in its own session: macOS stops everything else the launcher started as soon as the launcher ends
  cd "$PWD" && mkdir -p data && "$PY" -c 'import subprocess, sys; subprocess.Popen([sys.executable, "app.py"], stdin=subprocess.DEVNULL, stdout=open("data/server.log", "a"), stderr=subprocess.STDOUT, start_new_session=True)'
  for i in {1..40}; do up && break; sleep 0.25; done
fi
if up; then open -na "Google Chrome" --args --app=\$URL
else osascript -e 'display alert "Hit the team did not start" message "See $PWD/data/server.log"'; fi
L
chmod +x "$APP/Contents/MacOS/launch"
echo "$APP"
