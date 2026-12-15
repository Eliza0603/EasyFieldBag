# User Tools (`tools/`)

Directory reserved for utility scripts that simplify configuring and operating the **EasyFieldBag** / **agricultura_datacapture** system in the field.

---

## `setup_wifi_ap.sh` — Raspberry Pi Wi-Fi Access Point Setup

Configures the Raspberry Pi Wi-Fi interface (`wlan0`) as a standalone **Access Point (AP)** via **NetworkManager (`nmcli`)**, enabling smartphones, tablets, laptops, or external ROS 2 nodes to connect directly to the robot in the field without an external router.

### Default Settings

| Parameter | Default Value |
| :--- | :--- |
| **SSID** | `ROBOTWIFI` |
| **Password (WPA2-PSK)** | `1234567890` |
| **Interface** | `wlan0` |
| **Raspberry Pi Gateway IP** | `192.168.50.1/24` (automatic DHCP server for clients) |
| **Band / Channel** | `2.4 GHz` (`bg`) / Channel `6` (country `BR`) |
| **Web Dashboard** | `http://192.168.50.1:8014` |

### Enabling the Access Point on the Raspberry Pi

> **SSH Warning:** If you are connected over SSH via the same `wlan0` Wi-Fi interface, enabling AP mode will drop the active SSH session when the interface switches networks. Prefer running this over Ethernet (`eth0`), a local monitor/keyboard, or inside `nohup`/`screen`, then reconnect to the **`ROBOTWIFI`** Wi-Fi network (`ssh <user>@192.168.50.1`).

```bash
chmod +x tools/setup_wifi_ap.sh
sudo ./tools/setup_wifi_ap.sh
```

The script creates the `ROBOTWIFI-AP` profile with `autoconnect=yes` and high priority (`100`) so the Access Point starts automatically across reboots. If the `dnsmasq` binary (required by NetworkManager's shared IPv4 DHCP mode) is missing, the script attempts to install `dnsmasq-base` via `apt-get`.

### CLI Options

- **Customize SSID, password, IP, or channel:**
  ```bash
  sudo ./tools/setup_wifi_ap.sh --ssid ROBOTWIFI --password 1234567890 --ip 192.168.50.1/24 --channel 6
  ```
- **Inspect status, connected Wi-Fi stations, and DHCP leases:**
  ```bash
  ./tools/setup_wifi_ap.sh --status
  ```
- **Temporarily disable AP mode and return to Wi-Fi client mode (e.g., lab network):**
  ```bash
  sudo ./tools/setup_wifi_ap.sh --disable
  ```
- **Remove the `ROBOTWIFI-AP` profile completely and reconnect in client mode:**
  ```bash
  sudo ./tools/setup_wifi_ap.sh --remove
  ```
- **Display all CLI options:**
  ```bash
  ./tools/setup_wifi_ap.sh --help
  ```
