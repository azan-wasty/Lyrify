#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

python3 -m pip install -r requirements-mac.txt pyinstaller==6.22.3

VERSION=$(python3 -c "from src.version import APP_VERSION; print(APP_VERSION)")

# Generate macOS icon (.icns) from the built-in tray artwork
rm -rf assets/Lyrify.iconset
mkdir -p assets/Lyrify.iconset
python3 -c "
from src.core.tray import create_tray_image
for s in [16, 32, 64, 128, 256, 512]:
    create_tray_image(s, s).save(f'assets/Lyrify.iconset/icon_{s}x{s}.png')
    create_tray_image(s*2, s*2).save(f'assets/Lyrify.iconset/icon_{s}x{s}@2x.png')
"
iconutil -c icns assets/Lyrify.iconset -o assets/Lyrify.icns

# Bundle standalone macOS .app using lyrify_mac.spec
python3 -m PyInstaller --noconfirm --clean lyrify_mac.spec

# Package into a downloadable .dmg
hdiutil create -volname "Lyrify ${VERSION}" \
  -srcfolder "dist/Lyrify.app" \
  -ov -format UDZO \
  "dist/Lyrify-${VERSION}-macOS.dmg"

echo "Built dist/Lyrify.app and dist/Lyrify-${VERSION}-macOS.dmg"
