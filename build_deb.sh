#!/bin/sh
set -e
D=$(mktemp -d); chmod 755 "$D"
mkdir -p "$D/DEBIAN" "$D/usr/bin" "$D/usr/share/applications" dist
install -m 755 auto_dj.py "$D/usr/bin/auto-dj"
cat > "$D/DEBIAN/control" <<E
Package: auto-dj
Version: 3.0.0
Architecture: all
Maintainer: Auto DJ <noreply@example.com>
Depends: python3, python3-tk, python3-numpy, ffmpeg
Description: Offline automatic DJ mixer
E
printf '[Desktop Entry]\nType=Application\nName=Auto DJ\nExec=auto-dj\nCategories=AudioVideo;\n' > "$D/usr/share/applications/auto-dj.desktop"
dpkg-deb --root-owner-group --build "$D" dist/auto-dj.deb
rm -rf "$D"
