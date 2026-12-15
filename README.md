# EasyFieldBag — `agricultura_datacapture` (ROS 2 Jazzy)

Open-source, containerized multimodal data acquisition system (**Intel RealSense D435 RGB-D + MPU-9250 IMU + ROS 2 Jazzy topics**) with a low-bandwidth web dashboard (**NiceGUI / FastAPI**) and one-click `.zip` dataset export.

Designed for agricultural robotics, field phenotyping, and precision spraying platforms, the framework runs identically on a Raspberry Pi 4 (`arm64`) or x86_64 Linux workstations via Docker Compose and is released under the **[MIT License](LICENSE)**.

---

## Key Features

- **Conflict-Free RGB-D Capture:** Acquires aligned or raw `640x480` color and depth streams directly over USB 3.0 (`pyrealsense2`) or by subscribing to existing ROS 2 `sensor_msgs/msg/Image` topics when another node already owns the camera.
- **I2C Inertial Logging:** Automatically detects an **MPU-9250 / MPU-9255 / MPU-6500** IMU on `/dev/i2c-*` (`0x68` / `0x69`) and records frame-synchronized 3-axis acceleration, angular velocity, and temperature.
- **Zero-Code ROS 2 Topic Introspection:** Discovers all topics on the active `ROS_DOMAIN_ID`, resolves publisher IPv4 addresses passively via RTPS SPDP multicast (`239.255.0.1`), adapts QoS (`RELIABLE` / `BEST_EFFORT`, `VOLATILE` / `TRANSIENT_LOCAL`), displays live JSON payloads in a browser modal, and logs selected topics in both full-rate and 1:1 frame-synchronized CSVs.
- **Low-Bandwidth Field UI:** Streams live MJPEG preview at **2 FPS** on port `8014` to avoid saturating rural Wi-Fi links while recording to disk at up to **30 FPS**.
- **Real-Time Playback Normalization:** Measures actual achieved capture FPS when stopping a recording and rewrites MP4 frame-rate headers so playback stays 1.0x real-time under embedded CPU load.
- **Two Ready-to-Use Network Modes:** Connect directly to an existing ROS 2 robot network (**Path 1**), or turn the Raspberry Pi into a standalone Wi-Fi Access Point (`ROBOTWIFI`) using [`tools/setup_wifi_ap.sh`](tools/setup_wifi_ap.sh) (**Path 2**).

---

## Repository Structure

```text
.
├── agricultura_datacapture/     # ROS 2 Jazzy Python package (ament_python)
│   ├── node_main.py             # Main entrypoint (ROS 2 bridge + recorder + NiceGUI)
│   ├── recorder.py              # RealSense D435 (USB/ROS 2), MPU-9250 I2C, MP4 & ZIP packager
│   ├── ros2_bridge.py           # DDS discovery, RTPS SPDP IP resolver, QoS & Trigger services
│   └── web_app.py               # NiceGUI dashboard, 2 FPS /video_feed, topic modal & ZIP gallery
├── config/
│   └── cyclonedds.xml           # CycloneDDS configuration template
├── docker/
│   ├── demo_publishers.py       # Sample agricultural ROS 2 publishers for testing
│   └── ros_entrypoint.sh        # Container entrypoint sourcing ROS 2 Jazzy & custom overlays
├── launch/
│   └── datacapture.launch.py    # ROS 2 launch file with typed parameters
├── tools/
│   ├── README.md                # User utilities documentation
│   └── setup_wifi_ap.sh         # NetworkManager script to configure Raspberry Pi as AP (ROBOTWIFI)
├── captures/                    # Output folder for dataset_*.zip archives (mounted to container)
├── Dockerfile                   # Multi-arch (arm64/amd64) ROS 2 Jazzy image recipe
├── docker-compose.yml           # Standalone / direct USB Compose manifest
├── docker-compose.rpi.yml       # Coexistence Compose manifest (CAMERA_SOURCE=ros2)
├── docker-compose.windows.yml   # Windows Docker Desktop (WSL 2) test & demo manifest
├── LICENSE                      # MIT License
├── package.xml / setup.py       # ROS 2 ament_python package metadata
├── README.md                    # This guide (full Raspberry Pi setup & dual-mode guide)
└── README_ROS2.md               # Advanced ROS 2, Windows/WSL 2 & custom messages reference
```

---

## Hardware & Wiring Prerequisites

| Component | Requirement / Notes |
| :--- | :--- |
| **Single-Board Computer** | Raspberry Pi 4 Model B (4 GB+ recommended), 64-bit OS (`arm64`) |
| **RGB-D Camera** | Intel RealSense D435 connected to a **blue USB 3.0** port |
| **IMU (Optional)** | MPU-9250 / MPU-9255 / MPU-6500 wired to Raspberry Pi I2C bus 1 |
| **Power Supply** | 5 V / 3 A+ official PSU or 65 W USB-C power bank (prevents USB 3.0 brownouts) |

### MPU-9250 to Raspberry Pi 4 I2C Wiring

| MPU-9250 Pin | Raspberry Pi 4 Header Pin | Signal |
| :--- | :--- | :--- |
| `VCC` | Pin `1` | `3.3V` |
| `GND` | Pin `6` | `GND` |
| `SDA` | Pin `3` | `GPIO 2 (SDA1)` |
| `SCL` | Pin `5` | `GPIO 3 (SCL1)` |

---

## Fresh Raspberry Pi Installation (Step-by-Step)

Complete these base steps once on a fresh Raspberry Pi before choosing **Path 1** or **Path 2** below.

### Step 1: Flash a 64-Bit OS with NetworkManager
1. Using **Raspberry Pi Imager**, flash **Raspberry Pi OS (64-bit, Debian Bookworm or Trixie)** or **Ubuntu Server 24.04 (`arm64`)** onto the microSD card.
   > *Note:* Raspberry Pi OS Bookworm/Trixie uses **NetworkManager (`nmcli`)** by default, which is required for both Wi-Fi client setup and the Access Point script in `tools/`.
2. In Imager OS Customization, enable **SSH**, set your username/password, and optionally pre-configure your initial Wi-Fi so the Pi has internet access to install Docker and build the container image.
3. Boot the Raspberry Pi and connect over SSH (or local monitor/keyboard).

### Step 2: Enable the Hardware I2C Bus (for MPU-9250)
1. Enable I2C on the Raspberry Pi:
   ```bash
   sudo raspi-config nonint do_i2c 0
   ```
   *(Alternatively, ensure `dtparam=i2c_arm=on` is present in `/boot/firmware/config.txt` and reboot if prompted.)*
2. Install `i2c-tools` and verify the MPU-9250 appears at address `0x68` (or `0x69`):
   ```bash
   sudo apt-get update && sudo apt-get install -y i2c-tools
   i2cdetect -y 1
   ```

### Step 3: Install Docker Engine and Docker Compose
1. Install Docker using the official convenience script:
   ```bash
   curl -fsSL https://get.docker.com | sh
   ```
2. Grant your user permission to run Docker without `sudo` and enable Docker on boot:
   ```bash
   sudo usermod -aG docker $USER
   sudo systemctl enable --now docker
   ```
3. Log out and log back in (or run `newgrp docker`) so the group change takes effect, then verify:
   ```bash
   docker --version
   docker compose version
   ```

### Step 4: Clone This Repository
```bash
git clone <REPOSITORY_URL> agricultura_datacapture
cd agricultura_datacapture
```

---

## Choosing Your Network Operating Path

| Feature | Path 1: ROS 2 Integrated Mode | Path 2: Standalone Access Point Mode (`ROBOTWIFI`) |
| :--- | :--- | :--- |
| **When to use** | A ROS 2 robot, tractor computer, or external sensor node is already running on a Wi-Fi/LAN network | No external ROS 2 node or router exists in the field (handheld, backpack, or standalone rig) |
| **Raspberry Pi Wi-Fi role** | **Wi-Fi Client** (or Ethernet `eth0`) on the robot's network | **Wi-Fi Access Point** (`SSID: ROBOTWIFI`, `192.168.50.1/24` with DHCP) |
| **Setup script** | `nmcli` / `nmtui` to join robot Wi-Fi | `sudo ./tools/setup_wifi_ap.sh` |
| **Dashboard URL** | `http://<raspberry-ip>:8014` | `http://192.168.50.1:8014` |
| **External ROS 2 topics** | Discovered and frame-synchronized automatically | Optional (off-board sensors can still join `ROBOTWIFI` if desired) |

---

## Path 1: Integrated with an Existing ROS 2 Network (Shared `ROS_DOMAIN_ID`)

Follow this path when the Raspberry Pi needs to join a robot's existing network and record external ROS 2 topics (e.g., `/gps/fix`, `/odom`, `/cmd_vel`, sprayer controllers) alongside RealSense RGB-D and IMU data.

### 1.1 Connect the Raspberry Pi to the Robot's Network
Connect `wlan0` directly to the robot's Wi-Fi access point (or connect via Ethernet cable on `eth0`):

```bash
# Scan available Wi-Fi networks
sudo nmcli device wifi list ifname wlan0

# Connect to the robot's Wi-Fi network
sudo nmcli device wifi connect "<ROBOT_SSID>" password "<ROBOT_PASSWORD>" ifname wlan0

# Verify assigned IPv4 address
ip -4 addr show wlan0
```
*(You can also configure the connection interactively using `sudo nmtui`.)*

### 1.2 Build and Start the Container
Choose the Compose file that matches your robot setup:

- **Option A — Standalone direct USB mode (`docker-compose.yml`, default):**
  Use when this Raspberry Pi owns the RealSense camera directly via USB 3.0 + MPU-9250 I2C (`CAMERA_SOURCE=usb`, `RMW_IMPLEMENTATION=rmw_fastrtps_cpp`):
  ```bash
  docker compose up -d --build
  ```

- **Option B — Raspberry Pi deployment (`docker-compose.rpi.yml`):**
  Defaults to standalone USB mode (`CAMERA_SOURCE=usb`, `RMW_IMPLEMENTATION=rmw_fastrtps_cpp`) with host `/ros2` read-only mount and hardware groups. To coexist with an existing `realsense2_camera_node` container on the same host (preventing `Device or resource busy` USB errors), override the camera source to ROS 2 topics:
  ```bash
  CAMERA_SOURCE=ros2 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp docker compose -f docker-compose.rpi.yml up -d --build
  ```

### 1.3 Match `ROS_DOMAIN_ID` and Middleware (RMW)
All ROS 2 nodes that need to exchange topics must share the same `ROS_DOMAIN_ID` (default `0`) and compatible RMW (`rmw_cyclonedds_cpp` or `rmw_fastrtps_cpp`). For example, to join `ROS_DOMAIN_ID=2` using CycloneDDS:

```bash
ROS_DOMAIN_ID=2 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp \
  docker compose -f docker-compose.rpi.yml up -d
```
*(Or replace `docker-compose.rpi.yml` with `docker-compose.yml` if using Option A.)*

> **Networks blocking UDP multicast:** If the field router blocks multicast discovery, pass explicit peer IPs:
> ```bash
> ROS_DOMAIN_ID=2 ROS_STATIC_PEERS=<ROBOT_IP> docker compose up -d
> ```

### 1.4 Verify and Operate
1. Check that the container is running and inspect startup logs:
   ```bash
   docker ps
   docker logs --tail 40 agricultura_datacapture_ros2
   ```
   Confirm you see:
   - `[INFO] ROS 2 Jazzy plugin started (...)`
   - `[INFO] IMU MPU-9250 detected on bus i2c-1 ...` (if MPU-9250 is wired)
   - `NiceGUI ready to go on http://...:8014`
2. Open **`http://<raspberry-ip>:8014`** from any browser on the robot network.
3. Verify the green header badge shows **`ROS 2 Jazzy • Domain <ID>`**.
4. In **ROS 2 Topics (Frame-Synchronized)**, click Refresh, filter by topic/type/IP (`IP: <source>`), click a topic to inspect live JSON payloads, and click **Add to Recording**.
5. Click **Start Recording** (or trigger remotely via `ros2 service call /datacapture/start_recording std_srvs/srv/Trigger "{}"`).
6. Click **Stop Recording** (or `/datacapture/stop_recording`) and download `dataset_aligned_<timestamp>.zip` or `dataset_unaligned_<timestamp>.zip` from the **ZIP Dataset Gallery**.

---

## Path 2: Standalone Access Point Mode (`ROBOTWIFI`, Without External ROS 2)

Follow this path when operating EasyFieldBag in the field without an external router or ROS 2 network. The Raspberry Pi hosts its own Wi-Fi network so you can connect directly with any smartphone, tablet, or laptop.

### 2.1 Build and Start the Container First (While Online)
> **Important:** Build the Docker image **before** switching `wlan0` to Access Point mode, while the Raspberry Pi still has internet access to download `ros:jazzy-ros-base` and Python packages.

```bash
docker compose up -d --build
```
Verify the container is up and healthy:
```bash
docker ps
docker logs --tail 40 agricultura_datacapture_ros2
```

### 2.2 Enable Access Point Mode with `tools/setup_wifi_ap.sh`
Run the Access Point setup script included in [`tools/setup_wifi_ap.sh`](tools/setup_wifi_ap.sh):

```bash
chmod +x tools/setup_wifi_ap.sh
sudo ./tools/setup_wifi_ap.sh
```

> **SSH Warning:** If you run this command over an SSH session connected through `wlan0`, your SSH connection will drop as soon as `wlan0` switches from client mode to AP mode. Prefer executing it over an Ethernet cable (`eth0`), local monitor/keyboard, or inside `nohup`/`screen`, then connect your computer to `ROBOTWIFI` and SSH back in at `ssh <user>@192.168.50.1`.

#### What `setup_wifi_ap.sh` Configures Automatically
1. Verifies that `NetworkManager` (`nmcli`) is active.
2. Installs `dnsmasq-base` via `apt-get` if missing (required by NetworkManager's `ipv4.method shared` DHCP server).
3. Sets the Wi-Fi regulatory domain (`BR` by default) and unblocks Wi-Fi via `rfkill`.
4. Creates and activates a persistent NetworkManager profile (`ROBOTWIFI-AP`, `autoconnect=yes`, priority `100`) with these defaults:

| Parameter | Default Value |
| :--- | :--- |
| **Wi-Fi SSID** | `ROBOTWIFI` |
| **Password (WPA2-PSK)** | `1234567890` |
| **Interface** | `wlan0` |
| **Raspberry Pi Gateway IP** | `192.168.50.1/24` (automatic DHCP server) |
| **Band / Channel** | `2.4 GHz` (`bg`) / Channel `6` |
| **Web Dashboard URL** | `http://192.168.50.1:8014` |

#### Customizing, Inspecting, and Reverting AP Mode
- **Customize SSID, password, IP, band, or channel:**
  ```bash
  sudo ./tools/setup_wifi_ap.sh --ssid MY_ROBOT_AP --password mysecurepass --ip 192.168.50.1/24 --channel 6
  ```
- **Check AP status, connected devices, and DHCP leases:**
  ```bash
  ./tools/setup_wifi_ap.sh --status
  ```
- **Temporarily disable AP mode and reconnect to a regular Wi-Fi network (e.g., back in the lab):**
  ```bash
  sudo ./tools/setup_wifi_ap.sh --disable
  ```
- **Remove the `ROBOTWIFI-AP` profile completely:**
  ```bash
  sudo ./tools/setup_wifi_ap.sh --remove
  ```
- **Show all CLI options:**
  ```bash
  ./tools/setup_wifi_ap.sh --help
  ```
See [`tools/README.md`](tools/README.md) for additional tool details.

### 2.3 Operate Offline in the Field
1. Power on the Raspberry Pi from the power bank and wait ~30–45 seconds for `ROBOTWIFI-AP` and the Docker container to start automatically.
2. On your smartphone, tablet, or laptop, connect to Wi-Fi network **`ROBOTWIFI`** with password **`1234567890`**.
3. Open **`http://192.168.50.1:8014`** in any browser (works 100% offline).
4. Verify the 2 FPS live camera preview and the **`IMU Active`** badge.
5. Select **`1. Aligned Video (RGB + Aligned Depth)`** or **`2. Unaligned Video (RGB + Raw Depth)`**, keep **`Record synchronized IMU (.csv)`** checked, and press **Start Recording**.
6. Press **Stop Recording** when finished and download the consolidated `.zip` archive directly from the **ZIP Dataset Gallery** (or copy via `scp <user>@192.168.50.1:~/agricultura_datacapture/captures/*.zip .`).

---

## Optional: Headless Auto-Start with `systemd`

Both Compose files already use `restart: unless-stopped`. If you also want an explicit `systemd` service to ensure Compose runs on boot without rebuilding, create `/etc/systemd/system/agricultura-datacapture.service` (replace `<user>` and path as needed):

```ini
[Unit]
Description=EasyFieldBag ROS 2 Data Capture Container
After=docker.service network-online.target
Requires=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/home/<user>/agricultura_datacapture
ExecStart=/usr/bin/docker compose -f docker-compose.yml up -d --no-build
ExecStop=/usr/bin/docker compose -f docker-compose.yml down

[Install]
WantedBy=multi-user.target
```

Enable it with:
```bash
sudo systemctl daemon-reload
sudo systemctl enable agricultura-datacapture.service
```

---

## Output Dataset Format (`.ZIP`)

Each recording generates `dataset_<mode>_<timestamp>.zip` inside `captures/` (`<mode>` is `aligned` or `unaligned`):

| File Inside `.ZIP` | Description |
| :--- | :--- |
| `RGB_<mode>_<timestamp>.mp4` | `640x480` RGB video normalized to actual measured capture FPS |
| `D_<mode>_<timestamp>.mp4` | `640x480` color-aligned or raw depth colormap video |
| `IMU_<mode>_<timestamp>.csv` | Frame-indexed MPU-9250 accelerometer, gyroscope, and temperature logs |
| `ROS2_sync_frames_<mode>_<timestamp>.csv` | 1:1 per-frame synchronization table with `realsense_hw_ts_ms`, `ros_time_ns`, JSON snapshot, and `__age_ms` latency per topic |
| `ROS2_topic_<topic>_<mode>_<timestamp>.csv` | Full-rate message history for each selected ROS 2 topic |
| `metadata_<mode>_<timestamp>.json` | Session metadata (measured FPS, duration, `ROS_DOMAIN_ID`, topics, message counts) |

---

## Configuration & ROS 2 Interfaces

### Key Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `ROS_DOMAIN_ID` | `0` | DDS domain ID shared with target ROS 2 nodes |
| `RMW_IMPLEMENTATION` | `rmw_fastrtps_cpp` | ROS 2 middleware implementation |
| `ROS_AUTOMATIC_DISCOVERY_RANGE` | `SUBNET` | DDS discovery scope (`SUBNET`, `LOCALHOST`, `OFF`, `SYSTEM_DEFAULT`) |
| `ROS_STATIC_PEERS` | `""` | Semicolon-separated peer IPs when multicast is blocked |
| `CAMERA_SOURCE` | `usb` | `usb`, `auto`, `ros2`, or `simulate` |
| `SIMULATE_CAMERA` | `false` | Generate synthetic `640x480` 30 FPS frames when no camera is attached |
| `DATACAPTURE_PORT` | `8014` | HTTP port for the NiceGUI web UI and `/video_feed` |

### ROS 2 Topic & Services
- **Status topic (`1 Hz`):** `/datacapture/status` (`std_msgs/msg/String`, JSON payload)
- **Trigger services:** `/datacapture/start_recording` and `/datacapture/stop_recording` (`std_srvs/srv/Trigger`)

---

## Testing on Windows / Demo Mode & Troubleshooting

- **Windows Docker Desktop (WSL 2) & Demo Publishers:** See **[README_ROS2.md](README_ROS2.md)** for instructions on running `docker-compose.windows.yml --profile demo`, mounting custom ROS 2 message overlays (`/ros2_ws/custom_msgs`), and testing without physical hardware.
- **`Device or resource busy` on RealSense USB:** Another process or ROS 2 camera node is holding `/dev/video*`. Either switch to ROS 2 topic sharing (`CAMERA_SOURCE=ros2 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp docker compose -f docker-compose.rpi.yml up -d`) or stop the conflicting process (`sudo fuser -k /dev/video* && docker compose restart datacapture_ros2`).
- **IMU not detected:** Verify `i2cdetect -y 1` shows `0x68` or `0x69` on the host before starting the container, and check 3.3 V / SDA / SCL wiring.
- **Cannot see remote ROS 2 topics:** Confirm `ROS_DOMAIN_ID` and `RMW_IMPLEMENTATION` match on both machines, or set `ROS_STATIC_PEERS` if multicast is disabled on the Wi-Fi router.

---

## License

This software is distributed under the **[MIT License](LICENSE)**.
