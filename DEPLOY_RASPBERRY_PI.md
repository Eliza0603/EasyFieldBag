# Production Deployment — Raspberry Pi (`IntellifertiPulv`)

Deployment reference for the production setup running on the agricultural sprayer/robot Raspberry Pi.

---

## 1. Environment Summary

| Item | Value |
| :--- | :--- |
| **Hostname / mDNS** | `IntellifertiPulv` (`intellifertiPulv.local`) |
| **Wi-Fi IP Address** | `192.168.68.110` |
| **SSH User** | `feagri` |
| **Operating System** | Debian GNU/Linux 13 (`trixie`) • `aarch64` (ARM64) • Kernel `6.18.59-v8+` |
| **Host Project Directory** | `/home/feagri/agricultura_datacapture` |
| **Dataset Output Folder (.ZIP)** | `/home/feagri/agricultura_datacapture/captures` (mounted at `/data/captures`) |
| **Capture Container** | `agricultura_datacapture_ros2` (image `agricultura_datacapture:jazzy`) |
| **Production Compose File** | `/home/feagri/agricultura_datacapture/docker-compose.rpi.yml` |
| **Boot Service (systemd)** | `/etc/systemd/system/agricultura-datacapture.service` (`enabled`) |
| **Web Dashboard (NiceGUI)** | `http://192.168.68.110:8014` or `http://intellifertiPulv.local:8014` |
| **MJPEG Stream (2 FPS)** | `http://192.168.68.110:8014/video_feed` |

---

## 2. Production Architecture (Standalone USB Default & Optional `ros2` Coexistence)

By default, [docker-compose.rpi.yml](docker-compose.rpi.yml) runs `agricultura_datacapture_ros2` in **standalone direct USB mode** (`CAMERA_SOURCE=usb`, `RMW_IMPLEMENTATION=rmw_fastrtps_cpp`):

1. **Direct RealSense D435 USB Capture (`CAMERA_SOURCE=usb`):**
   - `agricultura_datacapture_ros2` opens the Intel RealSense D435 directly over USB 3.0 via `pyrealsense2` without requiring an external `ros2` camera container or DDS image topics.
2. **Physical MPU-9250 IMU via I2C:**
   - The container accesses `/dev/i2c-1` directly (`privileged: true`, `device_cgroup_rules: ['c 89:* rmw']`, group `988` `i2c`), automatically detecting the MPU-9250 at address **`0x68`** (`ID: 0x71`).
3. **Optional Coexistence with an External `ros2` Container (`CAMERA_SOURCE=ros2`):**
   - If the primary **`ros2`** container (`~/ros2_compose/ros2_docker_v2.yml`) is also running `realsense2_camera_node` on the same host, switch `CAMERA_SOURCE=ros2` and `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp` to prevent exclusive USB locking conflicts (`Device or resource busy`).
   - `/ros2` is mounted read-only (`/ros2:ro`) and sourced in `/ros_entrypoint.sh`, allowing the dashboard modal and recorder to inspect and log custom robot message types (e.g., `/gpsx` of type `gpsx/msg/Gpsx`) when present on the ROS 2 bus.

---

## 3. Automatic Startup on Boot

Automatic startup after power cycles or reboots is enforced at two levels:
1. **`docker.service` (`enabled`)** + `restart: unless-stopped` policy in [docker-compose.rpi.yml](docker-compose.rpi.yml).
2. **systemd unit `/etc/systemd/system/agricultura-datacapture.service` (`enabled`):**
   - Waits for `docker.service` and `network-online.target`.
   - Executes `docker compose -f /home/feagri/agricultura_datacapture/docker-compose.rpi.yml up -d --no-build`.

Check service status on the Raspberry Pi:
```bash
systemctl status agricultura-datacapture.service
systemctl is-enabled docker agricultura-datacapture.service
```

---

## 4. Day-to-Day Operational Commands

### Check running containers and live logs
```bash
ssh feagri@192.168.68.110 "docker ps"
ssh feagri@192.168.68.110 "docker logs -f agricultura_datacapture_ros2"
```

### Manually restart or stop
```bash
ssh feagri@192.168.68.110 "sudo systemctl restart agricultura-datacapture.service"
ssh feagri@192.168.68.110 "sudo systemctl stop agricultura-datacapture.service"
```

### Verify ROS 2 topics visible to the plugin
```bash
ssh feagri@192.168.68.110 "docker exec agricultura_datacapture_ros2 bash -c 'source /opt/ros/jazzy/setup.bash && source /ros2/install/setup.bash && source /ros2_ws/install/setup.bash && export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp && ros2 topic list'"
```

### Control recording via ROS 2 CLI (optional, in addition to the web UI)
```bash
ros2 service call /datacapture/start_recording std_srvs/srv/Trigger "{}"
ros2 service call /datacapture/stop_recording std_srvs/srv/Trigger "{}"
```

### Copy `.zip` datasets to Windows
Archives can be downloaded directly from the web gallery (`http://192.168.68.110:8014`) or copied via `scp`:
```powershell
scp feagri@192.168.68.110:/home/feagri/agricultura_datacapture/captures/*.zip C:\Temp\AgriculturaAP710\git\captures\
```

---

## 5. Redeploying After Code Changes

Directly on the Raspberry Pi (`/home/feagri/agricultura_datacapture`):

```bash
cd /home/feagri/agricultura_datacapture
docker compose -f docker-compose.rpi.yml up -d --build
```

---

## 6. Rollback Camera Configuration in `ros2` Container (If Needed)

To restore the original `intellipulv` launch file (where only `color` was published without `depth`):
```bash
ssh feagri@192.168.68.110 "cp /ros2/src/intellipulv/launch/intellipulv_microros.launch.py.bak /ros2/src/intellipulv/launch/intellipulv_microros.launch.py && docker restart ros2"
```
