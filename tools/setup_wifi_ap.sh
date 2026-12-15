#!/usr/bin/env bash
set -euo pipefail

# Defaults
SSID="ROBOTWIFI"
PASSWORD="1234567890"
IFACE="wlan0"
AP_IP="192.168.50.1/24"
BAND="bg"
CHANNEL="6"
COUNTRY="BR"
CON_NAME="ROBOTWIFI-AP"
AUTOCONNECT="yes"
AUTOCONNECT_PRIORITY="100"
ACTION="enable"

print_help() {
  cat <<EOF
Usage: sudo $0 [OPTIONS]

Configure a Raspberry Pi Wi-Fi interface as a WPA2 Access Point using NetworkManager (nmcli).

Defaults:
  --ssid <name>         Wi-Fi SSID (default: $SSID)
  --password <pass>     WPA2-PSK password, 8-63 chars (default: $PASSWORD)
  --iface <iface>       Wireless interface (default: $IFACE)
  --ip <CIDR>           Gateway IP/prefix for AP (default: $AP_IP)
  --band <bg|a>         Wi-Fi band: bg (2.4 GHz) or a (5 GHz) (default: $BAND)
  --channel <num>       Wi-Fi channel (default: $CHANNEL)
  --country <code>      ISO 3166-1 alpha-2 country code (default: $COUNTRY)
  --no-autoconnect      Do not auto-start the AP on boot

Actions:
  --status              Show AP connection status, IPv4, connected stations, and DHCP leases
  --disable             Deactivate AP, disable autoconnect, and reconnect in Wi-Fi client mode
  --remove              Delete the '$CON_NAME' profile and reconnect in Wi-Fi client mode
  -h, --help            Show this help message and exit

Examples:
  sudo $0
  sudo $0 --ssid ROBOTWIFI --password 1234567890 --channel 6
  sudo $0 --status
  sudo $0 --disable
  sudo $0 --remove
EOF
}

require_arg() {
  if [[ $# -lt 2 || -z "${2:-}" ]]; then
    echo "[ERROR] Option '$1' requires a value." >&2
    exit 1
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ssid)
      require_arg "$@"
      SSID="$2"
      shift 2
      ;;
    --password)
      require_arg "$@"
      PASSWORD="$2"
      shift 2
      ;;
    --iface)
      require_arg "$@"
      IFACE="$2"
      shift 2
      ;;
    --ip)
      require_arg "$@"
      AP_IP="$2"
      shift 2
      ;;
    --band)
      require_arg "$@"
      BAND="$2"
      shift 2
      ;;
    --channel)
      require_arg "$@"
      CHANNEL="$2"
      shift 2
      ;;
    --country)
      require_arg "$@"
      COUNTRY="$2"
      shift 2
      ;;
    --no-autoconnect)
      AUTOCONNECT="no"
      shift
      ;;
    --status)
      ACTION="status"
      shift
      ;;
    --disable)
      ACTION="disable"
      shift
      ;;
    --remove)
      ACTION="remove"
      shift
      ;;
    -h|--help)
      print_help
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown option: $1" >&2
      echo "Run '$0 --help' for usage." >&2
      exit 1
      ;;
  esac
done

check_nm() {
  if ! command -v nmcli >/dev/null 2>&1; then
    echo "[ERROR] 'nmcli' (NetworkManager) not found. Install network-manager first." >&2
    exit 1
  fi
  if ! systemctl is-active --quiet NetworkManager; then
    echo "[ERROR] NetworkManager service is not active. Start it with: sudo systemctl enable --now NetworkManager" >&2
    exit 1
  fi
}

require_root() {
  if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    echo "[ERROR] This action requires root privileges. Run with sudo." >&2
    exit 1
  fi
}

show_status() {
  check_nm
  echo "=== NetworkManager Interface Status ($IFACE) ==="
  nmcli -f DEVICE,TYPE,STATE,CONNECTION device status | awk -v dev="$IFACE" 'NR==1 || $1==dev' || true
  echo ""
  echo "=== IPv4 Configuration ==="
  ip -4 addr show dev "$IFACE" 2>/dev/null || echo "Interface $IFACE not found."
  echo ""
  if command -v iw >/dev/null 2>&1; then
    echo "=== Wireless Interface Info (iw) ==="
    iw dev "$IFACE" info 2>/dev/null || true
    echo ""
    echo "=== Connected Wi-Fi Stations ==="
    local stations
    stations="$(iw dev "$IFACE" station dump 2>/dev/null || true)"
    if [[ -n "$stations" ]]; then
      echo "$stations"
    else
      echo "(none)"
    fi
    echo ""
  fi
  local lease_file="/var/lib/NetworkManager/dnsmasq-${IFACE}.leases"
  echo "=== DHCP Leases ($lease_file) ==="
  if [[ -f "$lease_file" ]]; then
    if [[ -s "$lease_file" ]]; then
      cat "$lease_file"
    else
      echo "(empty)"
    fi
  else
    echo "(lease file not present)"
  fi
}

disable_ap() {
  require_root
  check_nm
  if nmcli -t -f NAME connection show | grep -Fxq "$CON_NAME"; then
    echo "[INFO] Disabling AP connection '$CON_NAME'..."
    nmcli connection modify "$CON_NAME" connection.autoconnect no
    nmcli connection down "$CON_NAME" 2>/dev/null || true
  else
    echo "[INFO] Connection '$CON_NAME' does not exist."
  fi
  echo "[INFO] Reconnecting '$IFACE' in Wi-Fi client mode..."
  nmcli device connect "$IFACE" 2>/dev/null || true
  echo "[OK] AP disabled. Current device state:"
  nmcli -f DEVICE,TYPE,STATE,CONNECTION device status | awk -v dev="$IFACE" 'NR==1 || $1==dev' || true
}

remove_ap() {
  require_root
  check_nm
  if nmcli -t -f NAME connection show | grep -Fxq "$CON_NAME"; then
    echo "[INFO] Removing AP connection profile '$CON_NAME'..."
    nmcli connection down "$CON_NAME" 2>/dev/null || true
    nmcli connection delete "$CON_NAME"
  else
    echo "[INFO] Connection '$CON_NAME' does not exist."
  fi
  echo "[INFO] Reconnecting '$IFACE' in Wi-Fi client mode..."
  nmcli device connect "$IFACE" 2>/dev/null || true
  echo "[OK] AP profile removed. Current device state:"
  nmcli -f DEVICE,TYPE,STATE,CONNECTION device status | awk -v dev="$IFACE" 'NR==1 || $1==dev' || true
}

ensure_dnsmasq_binary() {
  if command -v dnsmasq >/dev/null 2>&1; then
    return 0
  fi
  echo "[INFO] 'dnsmasq' binary not found (required by NetworkManager shared IPv4 DHCP). Installing dnsmasq-base..."
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update && apt-get install -y --no-install-recommends dnsmasq-base
  else
    echo "[ERROR] 'dnsmasq' is missing and 'apt-get' is unavailable. Install 'dnsmasq-base' manually." >&2
    exit 1
  fi
  if ! command -v dnsmasq >/dev/null 2>&1; then
    echo "[ERROR] 'dnsmasq' binary is still missing after installation." >&2
    exit 1
  fi
}

enable_ap() {
  require_root
  check_nm

  if [[ ${#PASSWORD} -lt 8 || ${#PASSWORD} -gt 63 ]]; then
    echo "[ERROR] WPA2-PSK password must be between 8 and 63 characters (got ${#PASSWORD})." >&2
    exit 1
  fi
  if [[ "$BAND" != "bg" && "$BAND" != "a" ]]; then
    echo "[ERROR] Invalid band '$BAND'. Use 'bg' (2.4 GHz) or 'a' (5 GHz)." >&2
    exit 1
  fi
  if [[ "$AP_IP" != */* ]]; then
    echo "[ERROR] AP IP must be in CIDR format (e.g., 192.168.50.1/24), got '$AP_IP'." >&2
    exit 1
  fi

  ensure_dnsmasq_binary

  if command -v rfkill >/dev/null 2>&1; then
    rfkill unblock wifi || true
  fi
  if command -v iw >/dev/null 2>&1; then
    iw reg set "$COUNTRY" || true
  fi
  nmcli radio wifi on

  if ! nmcli -t -f DEVICE device | grep -Fxq "$IFACE"; then
    echo "[ERROR] Wireless interface '$IFACE' was not found by NetworkManager." >&2
    exit 1
  fi

  if nmcli -t -f NAME connection show | grep -Fxq "$CON_NAME"; then
    echo "[INFO] Removing existing '$CON_NAME' profile..."
    nmcli connection down "$CON_NAME" 2>/dev/null || true
    nmcli connection delete "$CON_NAME"
  fi

  echo "[INFO] Creating Access Point profile '$CON_NAME' on '$IFACE' (SSID: '$SSID')..."
  nmcli connection add type wifi ifname "$IFACE" con-name "$CON_NAME" autoconnect "$AUTOCONNECT" ssid "$SSID"

  nmcli connection modify "$CON_NAME" \
    802-11-wireless.mode ap \
    802-11-wireless.band "$BAND" \
    802-11-wireless.channel "$CHANNEL" \
    ipv4.method shared \
    ipv4.addresses "$AP_IP" \
    ipv6.method ignore \
    wifi-sec.key-mgmt wpa-psk \
    wifi-sec.proto rsn \
    wifi-sec.pairwise ccmp \
    wifi-sec.group ccmp \
    wifi-sec.pmf 1 \
    wifi-sec.psk "$PASSWORD" \
    connection.autoconnect-priority "$AUTOCONNECT_PRIORITY"

  echo "[INFO] Activating Access Point '$CON_NAME'..."
  echo "[WARN] If you are connected via SSH over '$IFACE', this session will disconnect."
  nmcli connection up "$CON_NAME"

  local gw_ip="${AP_IP%%/*}"
  echo ""
  echo "=========================================="
  echo " Access Point active!"
  echo "=========================================="
  echo "  SSID       : $SSID"
  echo "  Password   : $PASSWORD"
  echo "  Interface  : $IFACE (band=$BAND, channel=$CHANNEL, country=$COUNTRY)"
  echo "  Gateway IP : $AP_IP"
  echo "  Autoconnect: $AUTOCONNECT (priority=$AUTOCONNECT_PRIORITY)"
  echo "  SSH        : ssh <user>@$gw_ip"
  echo "  Dashboard  : http://$gw_ip:8014"
  echo "=========================================="
}

case "$ACTION" in
  enable)
    enable_ap
    ;;
  status)
    show_status
    ;;
  disable)
    disable_ap
    ;;
  remove)
    remove_ap
    ;;
esac
