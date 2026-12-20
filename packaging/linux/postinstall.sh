#!/bin/sh
# Post-install scriptlet for .deb / .rpm packages.
# Refreshes desktop, icon, MIME and udev caches when the tools are available.
# Never fails if a tool is missing (e.g. inside minimal containers/chroots).

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi

if command -v update-mime-database >/dev/null 2>&1; then
    update-mime-database /usr/share/mime >/dev/null 2>&1 || true
fi

if command -v udevadm >/dev/null 2>&1; then
    udevadm control --reload-rules >/dev/null 2>&1 || true
fi

cat <<'EOF'
DM32-CPS installed.
If your USB programming cable was already plugged in, unplug and replug it
so the new udev permissions take effect for your desktop session.
EOF

exit 0
