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

## 2. Production Architecture and Coexistence with the `ros2` Container

The Raspberry Pi already runs the primary **`ros2`** container (`~/ros2_compose/ros2_docker_v2.yml`), which manages locomotion, micro-ROS, GNSS, `rosbridge_websocket`, `web_video_server`, and the official RealSense camera driver (`realsense2_camera_node`).

To prevent exclusive USB locking conflicts (`Device or resource busy`) and access all sensors concurrently:

1. **Shared ROS 2 Bus:**
   - Both containers run with `network_mode: host`, `ipc: host`, `ROS_DOMAIN_ID=0`, and `RMW_IMPLEMENTATION=rmw_cyclonedds_cpp`.
2. **RealSense D435 Camera Sharing via ROS 2 (`CAMERA_SOURCE=ros2`):**
   - `/ros2/src/intellipulv/launch/intellipulv_microros.launch.py` inside the `ros2` container was configured (with backup preserved at `intellipulv_microros.launch.py.bak`) to publish color, raw depth, and color-aligned depth (`640x480x30`):
     - RGB: `/camera/camera/color/image_raw`
     - Aligned Depth to RGB: `/camera/camera/aligned_depth_to_color/image_raw`
     - Raw Depth: `/camera/camera/depth/image_rect_raw`
   - `agricultura_datacapture_ros2` subscribes to these three topics in `CAMERA_SOURCE=ros2` mode without taking exclusive control of the USB port from `camera_capture_node` and `web_video_server`.
3. **Physical MPU-9250 IMU via I2C:**
   - The container accesses `/dev/i2c-1` directly (`privileged: true`, `device_cgroup_rules: ['c 89:* rmw']`, group `988` `i2c`), automatically detecting the MPU-9250 at address **`0x68`** (`ID: 0x71`).
4. **Custom Robot Packages (`/ros2:ro`):**
   - `/ros2` is mounted read-only inside the container and sourced in `/ros_entrypoint.sh`, allowing the dashboard modal and recorder to inspect and log custom robot message types (e.g., `/gpsx` of type `gpsx/msg/Gpsx`).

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
