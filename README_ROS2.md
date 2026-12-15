# ROS 2 Jazzy Plugin — `agricultura_datacapture`

Synchronized multimodal acquisition application (**Intel RealSense D435 + MPU-9250 IMU + ROS 2 Jazzy topics**) packaged as an `ament_python` plugin and ready to deploy via **Docker Compose** on ROS 2 networks.

---

## 1. Running on Raspberry Pi / Linux (Docker Compose)

### Hardware and OS Prerequisites
1. **64-bit Operating System (`ARM64` / `amd64`):** Raspberry Pi OS 64-bit (Bookworm/Trixie) or Ubuntu Server/Desktop 24.04.
2. **Intel RealSense D435 Camera:** Connect to a **USB 3.0 (blue)** port on the Raspberry Pi (an official 5V/3A–5A PSU or externally powered USB 3.0 hub is recommended to sustain dual 30 FPS streams without brownouts).
3. **MPU-9250 IMU (optional, via I2C):**
   - Enable the I2C bus on the Raspberry Pi:
     ```bash
     sudo raspi-config
     # Navigate to: Interface Options -> I2C -> Enable -> Finish
     ```
   - Wire SDA (GPIO 2 / pin 3), SCL (GPIO 3 / pin 5), VCC (3.3V), and GND, then verify address `0x68` (or `0x69`) appears:
     ```bash
     sudo apt-get install -y i2c-tools
     i2cdetect -y 1
     ```
4. **Docker Engine and Docker Compose plugin (if not installed):**
   ```bash
   curl -fsSL https://get.docker.com | sh
   sudo usermod -aG docker $USER
   # Log out and log back in to apply docker group membership
   ```

### Launching the Application on Raspberry Pi
For a full step-by-step Raspberry Pi installation guide covering both operating modes (**ROS 2 network integration** and **standalone `ROBOTWIFI` Access Point**), see **[README.md](README.md)**.

On a standalone Raspberry Pi or Linux host **without** another RealSense ROS 2 driver running, use the default [docker-compose.yml](docker-compose.yml) (`network_mode: host`, `ipc: host`, `privileged: true`, `/dev:/dev`, `CAMERA_SOURCE=usb`):

```bash
docker compose up --build -d
```

When running alongside an existing robot ROS 2 stack that already owns the RealSense camera via `realsense2_camera_node` and `rmw_cyclonedds_cpp`, use [docker-compose.rpi.yml](docker-compose.rpi.yml) with `CAMERA_SOURCE=ros2`:

```bash
CAMERA_SOURCE=ros2 RMW_IMPLEMENTATION=rmw_cyclonedds_cpp docker compose -f docker-compose.rpi.yml up --build -d
```
Open the web dashboard at `http://<DEVICE_IP>:8014`. Captured `.zip` archives are stored in `./captures`.

> **If `Device or resource busy` occurs when opening the camera:**
> Release busy host video nodes and restart the container:
> ```bash
> sudo fuser -k /dev/video*
> docker compose restart datacapture_ros2
> ```

### Demo Mode (without physical camera, using sample ROS 2 publishers)
```bash
SIMULATE_CAMERA=true docker compose --profile demo up --build
```
The `demo` profile starts `agricultura_demo_publishers`, publishing:
- `/tractor/cmd_vel` (`geometry_msgs/msg/Twist`, 10 Hz)
- `/gps/fix` (`sensor_msgs/msg/NavSatFix`, 5 Hz)
- `/sprayer/flow_rate` (`std_msgs/msg/Float32`, 20 Hz)
- `/sprayer/active` (`std_msgs/msg/Bool`, 1 Hz)

---

## 2. Running on Windows (Docker Desktop and Python)

The application supports **Docker Desktop on Windows (WSL 2 backend)** to run ROS 2 Jazzy + the web UI + topic selection + `.zip` packaging using [docker-compose.windows.yml](docker-compose.windows.yml) (which uses bridge networking and publishes port `8014:8014` without requiring `network_mode: host`).

### Option A — Docker Desktop on Windows (ROS 2 Jazzy + demo topics + simulated camera)
1. Start **Docker Desktop** with the **WSL 2** backend enabled.
2. In PowerShell, inside the repository directory, launch the containers:
   ```powershell
   docker compose -f docker-compose.windows.yml --profile demo up --build
   ```
3. Open `http://localhost:8014` in your browser:
   - The 4 sample topics (`/tractor/cmd_vel`, `/gps/fix`, `/sprayer/flow_rate`, `/sprayer/active`) will appear under **ROS 2 Topics**.
   - Select topics, record a session, and inspect the generated `.zip` in `./captures`.
4. To stop the containers:
   ```powershell
   docker compose -f docker-compose.windows.yml --profile demo down
   ```

> **Discovering LAN ROS 2 topics from Docker Desktop on Windows:**
> - **Note:** In [docker-compose.windows.yml](docker-compose.windows.yml), containers run on Docker's internal bridge network (`ros2_win_net`, `172.x.x.x`). With `--profile demo`, the 4 displayed topics are **simulated** by `agricultura_demo_publishers` on that internal network.
> - To start **without** simulated publishers, omit `--profile demo`: `docker compose -f docker-compose.windows.yml up`.
> - To discover physical ROS 2 nodes on your LAN/Wi-Fi (`192.168.x.x`), enable **Settings -> Resources -> Network -> Enable host networking** in Docker Desktop and run the main [docker-compose.yml](docker-compose.yml) without `--profile demo`:
> ```powershell
> $env:SIMULATE_CAMERA="true"
> docker compose up --build
> ```

### Option B — Real USB RealSense Camera Directly on Windows Python (without ROS 2)
Useful for quickly testing physical USB 3.0 camera capture, RGB/Depth alignment, 2 FPS MJPEG streaming, and `.zip` generation directly on Windows:
```powershell
pip install nicegui
python main.py
```
Open `http://localhost:8014`. The header badge will display **`ROS 2 Offline`**, since the ROS 2 Jazzy middleware runs inside Linux/Docker.

### Option C — USB RealSense Camera inside Docker Desktop / WSL 2 (`usbipd-win`)
1. In an **Administrator PowerShell**, install `usbipd-win`:
   ```powershell
   winget install --exact dorssel.usbipd-win
   ```
2. Plug the RealSense into a **USB 3.0** port, list devices, and attach the camera `BUSID` to WSL:
   ```powershell
   usbipd list
   usbipd bind --busid <BUSID>
   usbipd attach --wsl --busid <BUSID>
   ```
3. In [docker-compose.windows.yml](docker-compose.windows.yml), uncomment `privileged: true` and `- /dev:/dev`.
4. Start Compose with simulation disabled:
   ```powershell
   $env:SIMULATE_CAMERA="false"
   docker compose -f docker-compose.windows.yml --profile demo up --build
   ```

> **Known WSL 2 USB camera limitation:** Microsoft's default WSL 2 kernel normally omits the `uvcvideo` module (`CONFIG_USB_VIDEO_CLASS`). If the container sees the device in `lsusb` without creating `/dev/video*`, use **Option B** for native Windows USB validation, **Option A** for ROS 2 Jazzy validation on Docker Desktop, and run the full hardware stack on a **Raspberry Pi** or native Linux host.

---

## 3. Multi-Host Discovery on the Same Network (ROS 2 Jazzy)

[docker-compose.yml](docker-compose.yml) (Linux / Raspberry Pi) uses `network_mode: host` and `ipc: host` for zero-overhead local and LAN topic discovery.

Key environment variables:
- **`ROS_DOMAIN_ID`** (default `0`): must match across all hosts/containers that should communicate.
- **`ROS_AUTOMATIC_DISCOVERY_RANGE`** (default `SUBNET`): enables automatic subnet-wide DDS discovery in ROS 2 Jazzy.
- **`ROS_STATIC_PEERS`** (optional): use when routers or Wi-Fi APs block UDP multicast (e.g., `ROS_STATIC_PEERS=192.168.4.2;192.168.4.10`).
- **`RMW_IMPLEMENTATION`** (default `rmw_fastrtps_cpp`): switchable to `rmw_cyclonedds_cpp` (see template [config/cyclonedds.xml](config/cyclonedds.xml)).

Example for a multicast-restricted field network:
```bash
ROS_DOMAIN_ID=10 ROS_STATIC_PEERS=192.168.4.15 docker compose up -d
```

---

## 4. Direct Installation as a Native ROS 2 Jazzy Workspace Plugin (without Docker)

To build directly inside a host `ros2_ws` with ROS 2 Jazzy installed:

```bash
cd ~/ros2_ws/src
ln -s /path/to/agricultura_datacapture agricultura_datacapture
cd ~/ros2_ws
source /opt/ros/jazzy/setup.bash
colcon build --packages-select agricultura_datacapture --symlink-install
source install/setup.bash

ros2 launch agricultura_datacapture datacapture.launch.py
```

Available launch arguments:
```bash
ros2 launch agricultura_datacapture datacapture.launch.py \
  host:=0.0.0.0 port:=8014 capture_folder:=/data/captures \
  simulate_camera:=false camera_source:=usb
```

### Camera Source Modes (`CAMERA_SOURCE`) and Live Topic Inspection
- **`CAMERA_SOURCE=usb`** *(default)*: opens the RealSense D435 directly over USB 3.0 via `pyrealsense2` (standalone mode, independent of external ROS 2 camera nodes).
- **`CAMERA_SOURCE=auto`**: subscribes to ROS 2 topics (`/camera/camera/color/image_raw`, `/camera/camera/aligned_depth_to_color/image_raw`, `/camera/camera/depth/image_rect_raw`) if already advertised or if `pyrealsense2` is unavailable; otherwise opens USB directly.
- **`CAMERA_SOURCE=ros2`** or **`simulate`**: reads exclusively from `sensor_msgs/msg/Image` topics (recommended when `realsense2_camera_node` already owns the USB device, avoiding `Device or resource busy`) or generates synthetic frames.
- **Topic list with IP + Inspection Modal:** each discovered topic shows an **`IP: <source>`** badge (resolved passively via RTPS SPDP). Clicking any topic opens a modal displaying live decoded JSON payloads, message count, and rate (Hz) with an **Add to Recording** button.

---

## 5. Custom Message Definitions (Optional)

If other nodes on the network publish custom message types outside `common_interfaces`, mount that workspace's compiled `install` directory at `/ros2_ws/custom_msgs` in [docker-compose.yml](docker-compose.yml):
```yaml
volumes:
  - ./custom_msgs:/ros2_ws/custom_msgs:ro
```
[docker/ros_entrypoint.sh](docker/ros_entrypoint.sh) automatically sources `/ros2_ws/custom_msgs/install/setup.bash` on startup.

---

## 6. ROS 2 Plugin Status Topic and Services

- **Published status topic (1 Hz):** `/datacapture/status` (`std_msgs/msg/String` containing a JSON status payload).
- **Remote control services:**
  ```bash
  ros2 service call /datacapture/start_recording std_srvs/srv/Trigger "{}"
  ros2 service call /datacapture/stop_recording std_srvs/srv/Trigger "{}"
  ```

---

## 7. Structure Inside Each Generated `.ZIP` Archive

Each recording session creates `dataset_<mode>_<timestamp>.zip` inside `captures/` containing:
1. `RGB_<mode>_<timestamp>.mp4` — RGB video (`640x480`, normalized to exact 1.0x measured FPS).
2. `D_<mode>_<timestamp>.mp4` — color-aligned or raw depth colormap video.
3. `IMU_<mode>_<timestamp>.csv` — (when MPU-9250 is active and enabled) IMU samples indexed by `frame_index`.
4. `ROS2_sync_frames_<mode>_<timestamp>.csv` — (when ROS 2 topics are selected) 1:1 per-frame synchronization table with `realsense_hw_ts_ms`, `ros_time_ns`, latest decoded JSON, and sample latency (`__age_ms`) for each topic.
5. `ROS2_topic_<topic>_<mode>_<timestamp>.csv` — full-rate log of all messages received during capture for each selected topic, linked to the active `frame_index`.
6. `metadata_<mode>_<timestamp>.json` — full session metadata (measured FPS, duration, `ROS_DOMAIN_ID`, selected topics, and message counts).
