#!/bin/bash
set -e

REPO_URL="REPO_URL="https://githubusercontent.com/Jabber-se/venus-dbus-chargerybms/main"
INSTALL_DIR="/data/etc/dbus-chargery"
SERVICE_DIR="$INSTALL_DIR/service"
SERVICE_LINK="/service/dbus-chargery"
RULES_FILE="$INSTALL_DIR/10-chargery-bms.rules"
UDEV_LINK="/etc/udev/rules.d/10-chargery-bms.rules"
RC_LOCAL="/data/rc.local"
FLAG_FILE="/etc/chargery_installed"
DRIVER_FILE="$INSTALL_DIR/dbus-chargery.py"

echo "=================================================="
echo "    Chargery BMS Driver Manager for Venus OS      "
echo "=================================================="

# Check if already installed
if [ -f "$DRIVER_FILE" ] || [ -d "$INSTALL_DIR" ]; then
    LOCAL_VERSION=$(grep -m1 '^VERSION\s*=' "$DRIVER_FILE" 2>/dev/null | cut -d'"' -f2 | cut -d"'" -f2)
    REMOTE_VERSION=$(wget -qO- "$REPO_URL/dbus-chargery.py" 2>/dev/null | grep -m1 '^VERSION\s*=' | cut -d'"' -f2 | cut -d"'" -f2)

    echo ""
    echo "[INFO] Chargery BMS driver is already installed."
    echo "       Installed version: ${LOCAL_VERSION:-unknown}"
    echo "       Available version: ${REMOTE_VERSION:-unavailable (offline?)}"
    echo ""
    echo "Select an action:"
    echo "  1) Update driver to the latest version"
    echo "  2) Uninstall driver completely"
    echo "  0) Exit"
    echo ""
    read -p "Enter choice [1/2/0]: " CHOICE

    case "$CHOICE" in
        1)
            if [ -z "$REMOTE_VERSION" ]; then
                echo "[ERROR] Cannot fetch remote version from GitHub. Check internet connection."
                exit 1
            fi
            if [ "$LOCAL_VERSION" = "$REMOTE_VERSION" ]; then
                echo "[OK] You already have the latest version ($LOCAL_VERSION). Nothing to update."
                exit 0
            fi
            echo "[INFO] Updating driver to version $REMOTE_VERSION..."
            svc -d "$SERVICE_LINK" 2>/dev/null || true
            wget -qO "$DRIVER_FILE.new" "$REPO_URL/dbus-chargery.py"
            mv "$DRIVER_FILE.new" "$DRIVER_FILE"
            chmod +x "$DRIVER_FILE"

            wget -qO "$INSTALL_DIR/cells.py.new" "$REPO_URL/cells.py" 2>/dev/null && mv "$INSTALL_DIR/cells.py.new" "$INSTALL_DIR/cells.py" && chmod +x "$INSTALL_DIR/cells.py" || true

            svc -u "$SERVICE_LINK" 2>/dev/null || true
            echo "[SUCCESS] Updated to version $REMOTE_VERSION and restarted service!"
            exit 0
            ;;
        2)
            echo "[INFO] Uninstalling Chargery BMS driver..."
            svc -d "$SERVICE_LINK" 2>/dev/null || true
            rm -f "$SERVICE_LINK"
            rm -f "$UDEV_LINK"
            rm -f "$FLAG_FILE"
            rm -rf "$INSTALL_DIR"

            # Cleanly remove Chargery block from /data/rc.local, keeping clean header
            if [ -f "$RC_LOCAL" ]; then
                cp "$RC_LOCAL" "$RC_LOCAL.bak"
                echo "[INFO] Backup saved to $RC_LOCAL.bak"
                sed -i '/# --- Chargery BMS Driver Auto-Restore ---/,/# ----------------------------------------/d' "$RC_LOCAL"
                # Remove trailing empty lines
                sed -i -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$RC_LOCAL" 2>/dev/null || true
                # Ensure clean header remains if file became empty
                if [ ! -s "$RC_LOCAL" ]; then
                    echo "#!/bin/bash" > "$RC_LOCAL"
                fi
                chmod +x "$RC_LOCAL"
            fi

            udevadm control --reload-rules
            udevadm trigger --subsystem-match=tty
            echo "[SUCCESS] Chargery BMS driver has been completely removed."
            exit 0
            ;;
        *)
            echo "Canceled."
            exit 0
            ;;
    esac
fi

# ================= FRESH INSTALLATION =================
REMOTE_VERSION=$(wget -qO- "$REPO_URL/dbus-chargery.py" | grep -m1 '^VERSION\s*=' | cut -d'"' -f2 | cut -d"'" -f2)
if [ -z "$REMOTE_VERSION" ]; then
    echo "[ERROR] Cannot fetch driver from GitHub. Check internet connection or REPO_URL."
    exit 1
fi

echo ""
echo "[IMPORTANT] Before continuing, make sure that ONLY the Chargery BMS"
echo "USB-to-TTL adapter is connected to the GX device!"
echo "Disconnect any other USB-serial adapters (VE.Direct, GPS, etc.) temporarily."
echo ""
read -p "Press [Enter] when ready to detect the USB adapter (or Ctrl+C to cancel)..."

# Detect connected ttyUSB devices
USB_DEVICES=(/dev/ttyUSB*)
if [ ! -e "${USB_DEVICES[0]}" ]; then
    echo "[ERROR] No /dev/ttyUSB* devices found! Please plug in your FTDI adapter and try again."
    exit 1
fi

if [ "${#USB_DEVICES[@]}" -gt 1 ]; then
    echo "[ERROR] Multiple USB serial devices detected: ${USB_DEVICES[*]}"
    echo "Please unplug all other USB serial devices so only Chargery BMS remains connected."
    exit 1
fi

TARGET_DEV="${USB_DEVICES[0]}"
SERIAL_NUM=$(udevadm info -n "$TARGET_DEV" | grep -m1 'ID_SERIAL_SHORT=' | cut -d'=' -f2)

echo "[INFO] Found adapter at $TARGET_DEV"

mkdir -p "$SERVICE_DIR"

if [ -n "$SERIAL_NUM" ]; then
    echo "[INFO] Detected FTDI Serial Number: $SERIAL_NUM"
    cat << EOF > "$RULES_FILE"
ACTION=="add|change", SUBSYSTEM=="tty", ATTRS{serial}=="$SERIAL_NUM", ENV{VE_IGNORE}="1", SYMLINK+="ttyChargery"
EOF
else
    USB_PATH=$(udevadm info -n "$TARGET_DEV" | grep -m1 'ID_PATH=' | cut -d'=' -f2)
    echo "[WARN] Adapter has no unique serial number. Binding by physical USB port: $USB_PATH"
    cat << EOF > "$RULES_FILE"
ACTION=="add|change", SUBSYSTEM=="tty", ENV{ID_PATH}=="$USB_PATH", ENV{VE_IGNORE}="1", SYMLINK+="ttyChargery"
EOF
fi

# Download driver and utility
echo "[INFO] Downloading dbus-chargery.py (v$REMOTE_VERSION)..."
wget -qO "$DRIVER_FILE" "$REPO_URL/dbus-chargery.py"
chmod +x "$DRIVER_FILE"

wget -qO "$INSTALL_DIR/cells.py" "$REPO_URL/cells.py" 2>/dev/null && chmod +x "$INSTALL_DIR/cells.py" || true

# Create daemontools service run script
cat << 'EOF' > "$SERVICE_DIR/run"
#!/bin/sh
exec 2>&1
exec python3 /data/etc/dbus-chargery/dbus-chargery.py
EOF
chmod +x "$SERVICE_DIR/run"

# Configure /data/rc.local safely with backup
if [ -f "$RC_LOCAL" ]; then
    cp "$RC_LOCAL" "$RC_LOCAL.bak"
    echo "[INFO] Backup saved to $RC_LOCAL.bak"
else
    echo "[INFO] Creating $RC_LOCAL..."
    cat << 'EOF' > "$RC_LOCAL"
#!/bin/bash
EOF
fi

if ! grep -q "chargery_installed" "$RC_LOCAL"; then
    echo "[INFO] Adding auto-restore hook to $RC_LOCAL..."
    cat << 'EOF' >> "$RC_LOCAL"

# --- Chargery BMS Driver Auto-Restore ---
FLAG_FILE="/etc/chargery_installed"
if [ ! -f "$FLAG_FILE" ]; then
    ln -sf /data/etc/dbus-chargery/10-chargery-bms.rules /etc/udev/rules.d/10-chargery-bms.rules
    udevadm control --reload-rules
    udevadm trigger --subsystem-match=tty

    ln -sf /data/etc/dbus-chargery/service /service/dbus-chargery

    touch "$FLAG_FILE"
fi
# ----------------------------------------
EOF
fi
chmod +x "$RC_LOCAL"

# Apply udev rules and start service immediately
rm -f "/dev/serial-starter/$(basename "$TARGET_DEV")"
"$RC_LOCAL"

sleep 2
echo ""
echo "[SUCCESS] Installation complete!"
echo "Symlink status: $(ls -l /dev/ttyChargery 2>/dev/null || echo 'waiting for udev...')"
echo "Service status: $(svstat "$SERVICE_LINK" 2>/dev/null)"
echo "You can now safely reconnect any other USB devices."
