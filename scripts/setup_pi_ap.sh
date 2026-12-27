#!/usr/bin/env bash
# Set up the hotspot of the studio with its captive portal, and the service that starts the studio.
# Safe to run again: it keeps the Wi-Fi password. The wired network stays as it is.
# If Pi Home looks after the network, its hotspot is left alone.
# Usage: sudo scripts/setup_pi_ap.sh      (MS_WIFI_SSID, MS_WIFI_PASS and MS_USER are optional)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WIFI_JSON=/etc/motion_studio/wifi.json
saved() { python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ""))' "$WIFI_JSON" "$1" 2>/dev/null || true; }

SSID="${MS_WIFI_SSID:-$(saved ssid)}"
SSID="${SSID:-MotionStudio}"
PASS="${MS_WIFI_PASS:-$(saved password)}"
if [[ -z "$PASS" ]]; then
  PASS="$(python3 -c 'import secrets; a="ABCDEFGHJKLMNPQRSTUVWXYZ23456789"; print("".join(secrets.choice(a) for _ in range(10)))')"
fi
AP_IP="192.168.4.1"
AP_IF="wlan0"

STUDIO_USER="${MS_USER:-${SUDO_USER:-$(id -un 1000)}}"
# Pi Home may look after the Wi-Fi and the hotspot already. hostapd would then take the radio away from it.
MANAGED=""
if [[ -f /etc/pi-home/network.nft ]]; then MANAGED=1; fi

make_hotspot() {
  echo "[1/8] Configuring NetworkManager to leave ${AP_IF} unmanaged for hostapd..."
  mkdir -p /etc/NetworkManager/conf.d
  cat >/etc/NetworkManager/conf.d/99-motion-studio-ap.conf <<EOF
[keyfile]
unmanaged-devices=interface-name:${AP_IF}
EOF
  systemctl reload NetworkManager 2>/dev/null || true
  # If its own switch is off, NetworkManager blocks the Wi-Fi chip at every start.
  nmcli radio wifi on 2>/dev/null || true

  echo "[2/8] Configuring static IP ${AP_IP}/24 on ${AP_IF}..."
  cat >/etc/systemd/system/motion-studio-ap-net.service <<EOF
[Unit]
Description=Configure static IP and port 80->8080 captive redirect on ${AP_IF}
Before=hostapd.service dnsmasq.service
After=systemd-rfkill.service

[Service]
Type=oneshot
RemainAfterExit=yes
# The Wi-Fi chip may show up late, and Raspberry Pi OS keeps new ones switched off.
ExecStart=/bin/sh -c 'for i in \$\$(seq 40); do [ -e /sys/class/net/${AP_IF} ] && break; sleep 0.5; done'
ExecStart=/usr/sbin/rfkill unblock wifi
ExecStart=/usr/sbin/ip link set ${AP_IF} up
ExecStart=/usr/sbin/ip addr replace ${AP_IP}/24 dev ${AP_IF}
ExecStart=/bin/sh -c '/usr/sbin/iptables -t nat -C PREROUTING -i ${AP_IF} -p tcp --dport 80 -j REDIRECT --to-port 8080 2>/dev/null || /usr/sbin/iptables -t nat -A PREROUTING -i ${AP_IF} -p tcp --dport 80 -j REDIRECT --to-port 8080'
ExecStart=/bin/sh -c '/usr/sbin/iptables -t nat -C PREROUTING -i ${AP_IF} -p tcp --dport 443 -j REDIRECT --to-port 8080 2>/dev/null || /usr/sbin/iptables -t nat -A PREROUTING -i ${AP_IF} -p tcp --dport 443 -j REDIRECT --to-port 8080'

[Install]
WantedBy=multi-user.target
EOF

  echo "[3/8] Writing hostapd config for SSID '${SSID}'..."
  cat >/etc/hostapd/hostapd.conf <<EOF
country_code=US
interface=${AP_IF}
driver=nl80211
ssid=${SSID}
hw_mode=g
channel=6
wmm_enabled=1
macaddr_acl=0
auth_algs=1
ignore_broadcast_ssid=0
wpa=2
wpa_passphrase=${PASS}
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
# Phones reach the studio, but not each other.
ap_isolate=1
EOF
  chmod 600 /etc/hostapd/hostapd.conf
  # hostapd ends without an error when Wi-Fi is blocked, so it has to be started again in any case.
  mkdir -p /etc/systemd/system/hostapd.service.d
  cat >/etc/systemd/system/hostapd.service.d/motion-studio.conf <<EOF
[Unit]
After=NetworkManager.service motion-studio-ap-net.service
StartLimitIntervalSec=0

[Service]
ExecStartPre=-/usr/sbin/rfkill unblock wifi
Restart=always
RestartSec=3
EOF
  sed -i 's|^#\?DAEMON_CONF=.*|DAEMON_CONF="/etc/hostapd/hostapd.conf"|' /etc/default/hostapd 2>/dev/null || true

  echo "[4/8] Writing dnsmasq DHCP + Captive Portal DNS hijack on ${AP_IF} ONLY..."
  cat >/etc/dnsmasq.d/motion-studio-captive.conf <<EOF
interface=${AP_IF}
# Without this line the Raspberry Pi would ask here as well, and never find the internet.
except-interface=lo
bind-interfaces
# Short leases: the addresses of visitors who have left are soon free for the next ones.
dhcp-range=192.168.4.10,192.168.4.250,255.255.255.0,2h
dhcp-option=3,${AP_IP}
dhcp-option=6,${AP_IP}
# Captive Portal RFC 8910 DHCP option 114 (modern iOS/Android instant portal launch!)
dhcp-option=114,http://${AP_IP}/
# Hijack all DNS lookups on wlan0 to trigger captive portal cleanly
address=/#/${AP_IP}
EOF

  echo "[5/8] Saving Wi-Fi metadata for on-screen QR & Admin UI..."
  mkdir -p /etc/motion_studio
  cat >"$WIFI_JSON" <<EOF
{
  "ssid": "${SSID}",
  "password": "${PASS}",
  "portal_url": "http://${AP_IP}",
  "ap_enabled": true
}
EOF
  chown "root:$(id -gn "$STUDIO_USER")" "$WIFI_JSON"
  chmod 640 "$WIFI_JSON"
}

if [[ -n "$MANAGED" ]]; then
  echo "[1-5/8] Pi Home looks after the hotspot, so it stays as it is."
else
  make_hotspot
fi

echo "[6/8] Firmware settings..."
BOOT=/boot/firmware/config.txt
firmware() {
  if [[ -f "$BOOT" ]] && ! grep -q "^${1%%=*}=" "$BOOT"; then
    [[ -f "$BOOT.before-motion-studio" ]] || cp "$BOOT" "$BOOT.before-motion-studio"
    printf '[all]\n%s\n' "$1" >>"$BOOT"
    echo "  added $1 (after the next restart)"
  fi
}
firmware max_usb_current=1
# The 3B+ slows down by 15 % at 60 degrees Celsius. The chip is allowed to reach 70 before that.
if grep -qa "Raspberry Pi 3 Model [AB] Plus" /proc/device-tree/model; then
  firmware temp_soft_limit=70
fi

echo "[7/8] Bluetooth for the music of phones..."
if command -v bluealsa-aplay >/dev/null; then
  /usr/sbin/rfkill unblock bluetooth || true
  # A phone should see a loudspeaker. One that has been here before may come back, but only while the studio lets new ones in.
  MAIN=/etc/bluetooth/main.conf
  if [[ -f "$MAIN" ]]; then
    [[ -f "$MAIN.before-motion-studio" ]] || cp "$MAIN" "$MAIN.before-motion-studio"
    for line in "Class = 0x200414" "JustWorksRepairing = confirm"; do
      sed -i "/^${line%% *}[ =]/d" "$MAIN"
      sed -i "0,/^\[General\]/s//[General]\n${line}/" "$MAIN"
    done
  fi
  # The studio itself sends the music on to the speaker, because the show needs it as well.
  systemctl disable --now bluealsa-aplay 2>/dev/null || true
  systemctl enable bluetooth bluealsa
  systemctl restart bluetooth bluealsa || true
  # Pi Home sends sound to headphones, and tells BlueALSA to leave those alone. That file is up to Pi Home, so it is only looked at here.
  if grep -qs a2dp_source /etc/wireplumber/wireplumber.conf.d/50-pi-home.conf && [[ ! -e /etc/systemd/system/bluealsa.service.d/50-pi-home.conf ]]; then
    echo "  headphones with Bluetooth will not work: run scripts/sound.sh of Pi Home once more, and then this"
  fi
else
  echo "  skipped: bluez-alsa-utils is not installed"
fi

echo "[8/8] Installing and starting the services..."
# Run the studio from the folder of this script, or else from the home folder.
FOLDER="$(dirname "$HERE")"
[[ -f "$FOLDER/motion_studio/app.py" ]] || FOLDER="$(getent passwd "$STUDIO_USER" | cut -d: -f6)"
sed "s|@USER@|${STUDIO_USER}|g; s|@FOLDER@|${FOLDER}|g" "$HERE/motion-studio.service" >/etc/systemd/system/motion-studio.service
systemctl daemon-reload
if [[ -z "$MANAGED" ]]; then
  systemctl unmask hostapd 2>/dev/null || true
  systemctl enable motion-studio-ap-net hostapd dnsmasq
  systemctl restart motion-studio-ap-net
  systemctl restart hostapd
  systemctl restart dnsmasq
fi
if systemctl is-enabled --quiet pi-home 2>/dev/null; then
  systemctl disable motion-studio 2>/dev/null || true
  systemctl restart pi-home  # a home screen starts the studio when somebody chooses it
else
  systemctl enable motion-studio
  systemctl restart motion-studio
fi

if [[ -z "$MANAGED" ]]; then echo "AP_READY SSID=${SSID} IP=${AP_IP}"; fi
