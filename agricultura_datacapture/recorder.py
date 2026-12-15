import os
import cv2
import csv
import json
import time
import struct
import zipfile
import threading
from datetime import datetime
import numpy as np

try:
    import pyrealsense2 as rs
    RS_AVAILABLE = True
except ImportError:
    rs = None
    RS_AVAILABLE = False

# Try importing Linux I2C bus interface (smbus2 or native smbus)
try:
    import smbus2 as smbus
except ImportError:
    try:
        import smbus
    except ImportError:
        smbus = None


class MPU9250Reader:
    """
    Lightweight I2C driver for detection and synchronized reading of MPU-9250 / MPU-9255 / MPU-6500 IMUs.
    Scans available Linux I2C buses (/dev/i2c-1, /dev/i2c-0, etc.) at standard addresses 0x68 and 0x69.
    """
    def __init__(self):
        self.bus = None
        self.address = None
        self.bus_num = None
        self.available = False
        self._detect()

    def _detect(self):
        """Scan common I2C buses for the IMU."""
        if smbus is None:
            return

        for bus_idx in [1, 0, 2, 7, 8]:
            if not os.path.exists(f"/dev/i2c-{bus_idx}"):
                continue
            try:
                bus = smbus.SMBus(bus_idx)
                for addr in [0x68, 0x69]:
                    try:
                        who_am_i = bus.read_byte_data(addr, 0x75)
                        if who_am_i in (0x71, 0x73, 0x70, 0x68):
                            bus.write_byte_data(addr, 0x6B, 0x00)
                            time.sleep(0.02)
                            bus.write_byte_data(addr, 0x1C, 0x00)
                            bus.write_byte_data(addr, 0x1B, 0x00)

                            self.bus = bus
                            self.address = addr
                            self.bus_num = bus_idx
                            self.available = True
                            print(f"[INFO] IMU MPU-9250 detected on bus i2c-{bus_idx} (Address: {hex(addr)}, ID: {hex(who_am_i)})")
                            return
                    except Exception:
                        pass
                bus.close()
            except Exception:
                pass

    def read_sample(self):
        """Perform a single 14-byte burst read starting at register 0x3B."""
        if not self.available or self.bus is None:
            return None
        try:
            data = self.bus.read_i2c_block_data(self.address, 0x3B, 14)
            ax, ay, az, temp, gx, gy, gz = struct.unpack('>hhhhhhh', bytes(data))
            return {
                'ax': round(ax / 16384.0, 5),
                'ay': round(ay / 16384.0, 5),
                'az': round(az / 16384.0, 5),
                'gx': round(gx / 131.0, 5),
                'gy': round(gy / 131.0, 5),
                'gz': round(gz / 131.0, 5),
                'temp': round((temp / 333.87) + 21.0, 2)
            }
        except Exception:
            return None


def _ros_image_to_bgr(msg):
    """Convert sensor_msgs/msg/Image to a BGR image (640x480) without requiring cv_bridge."""
    h = int(msg.height)
    w = int(msg.width)
    if h <= 0 or w <= 0:
        return None
    enc = (msg.encoding or '').lower()
    raw = np.frombuffer(msg.data, dtype=np.uint8)
    step = int(msg.step) if getattr(msg, 'step', 0) else 0

    if enc in ('bgr8', 'rgb8'):
        row_bytes = step if step >= w * 3 else w * 3
        arr = raw[: h * row_bytes].reshape((h, row_bytes))[:, : w * 3].reshape((h, w, 3))
        img = arr.copy() if enc == 'bgr8' else cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    elif enc in ('bgra8', 'rgba8'):
        row_bytes = step if step >= w * 4 else w * 4
        arr = raw[: h * row_bytes].reshape((h, row_bytes))[:, : w * 4].reshape((h, w, 4))
        code = cv2.COLOR_BGRA2BGR if enc == 'bgra8' else cv2.COLOR_RGBA2BGR
        img = cv2.cvtColor(arr, code)
    elif enc in ('mono8', '8uc1'):
        row_bytes = step if step >= w else w
        arr = raw[: h * row_bytes].reshape((h, row_bytes))[:, :w]
        img = cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    else:
        return None

    if (w, h) != (640, 480):
        img = cv2.resize(img, (640, 480), interpolation=cv2.INTER_AREA)
    return img


def _ros_depth_to_colormap(msg):
    """Convert a depth sensor_msgs/msg/Image (16UC1/z16/32FC1) to a JET colormap (640x480)."""
    h = int(msg.height)
    w = int(msg.width)
    if h <= 0 or w <= 0:
        return None
    enc = (msg.encoding or '').lower()
    step = int(msg.step) if getattr(msg, 'step', 0) else 0

    if enc in ('16uc1', 'z16', 'mono16'):
        raw_u8 = np.frombuffer(msg.data, dtype=np.uint8)
        row_bytes = step if step >= w * 2 else w * 2
        depth_u16 = raw_u8[: h * row_bytes].reshape((h, row_bytes))[:, : w * 2].view(np.uint16).reshape((h, w))
        scaled = cv2.convertScaleAbs(depth_u16, alpha=0.03)
    elif enc == '32fc1':
        raw_u8 = np.frombuffer(msg.data, dtype=np.uint8)
        row_bytes = step if step >= w * 4 else w * 4
        depth_f32 = raw_u8[: h * row_bytes].reshape((h, row_bytes))[:, : w * 4].view(np.float32).reshape((h, w))
        depth_mm = np.nan_to_num(depth_f32, nan=0.0, posinf=0.0, neginf=0.0) * 1000.0
        scaled = cv2.convertScaleAbs(depth_mm, alpha=0.03)
    else:
        return None

    colormap = cv2.applyColorMap(scaled, cv2.COLORMAP_JET)
    if (w, h) != (640, 480):
        colormap = cv2.resize(colormap, (640, 480), interpolation=cv2.INTER_NEAREST)
    return colormap


class VideoRecorder:
    def __init__(
        self,
        capture_folder='captures',
        ros2_bridge=None,
        simulate_camera=False,
        camera_source='auto',
        ros_color_topic='/camera/camera/color/image_raw',
        ros_depth_aligned_topic='/camera/camera/aligned_depth_to_color/image_raw',
        ros_depth_raw_topic='/camera/camera/depth/image_rect_raw',
    ):
        """
        Capture and recording manager for video + IMU + ROS 2 Jazzy topics.
        - Supports direct USB camera (pyrealsense2), ROS 2 image topics (camera_source='ros2'),
          or synthetic test frames (simulate_camera=True).
        - Normalizes MP4 headers to the true measured capture rate upon stopping,
          eliminating fast-playback artifacts under CPU load.
        - Frame-synchronizes selected ROS 2 topics with video frames and IMU samples.
        """
        self.capture_folder = capture_folder
        self.ros2_bridge = ros2_bridge
        self.simulate_camera = bool(simulate_camera)
        self.camera_source = (camera_source or 'auto').strip().lower()
        self.ros_color_topic = ros_color_topic
        self.ros_depth_aligned_topic = ros_depth_aligned_topic
        self.ros_depth_raw_topic = ros_depth_raw_topic
        self._camera_mode = None
        self._ros_depth_lock = threading.Lock()
        self._latest_ros_depth_aligned = None
        self._latest_ros_depth_raw = None
        self.is_recording = False
        self.is_finalizing = False

        self.available_sensors = {
            'RGB': 'Camera (RGB)',
            'D_ALIGNED': 'Aligned Depth',
            'D_RAW': 'Raw Unaligned Depth'
        }

        self.recording_modes = {
            'aligned': '1. Aligned Video (RGB + Aligned Depth)',
            'unaligned': '2. Unaligned Video (RGB + Raw Depth)'
        }

        self.active_stream_sensor = 'RGB'
        self.recording_mode = 'aligned'
        self.selected_ros_topics = []

        self.imu = MPU9250Reader()
        self.imu_available = self.imu.available
        self.record_imu = self.imu_available
        self.imu_file = None
        self.imu_writer = None

        # Frame timing and actual FPS tracking
        self.frame_index = 0
        self.recording_start_time = 0.0
        self.recorded_frames_count = 0

        self.video_writers = {}
        self.saved_filenames = []
        self.current_session_id = None
        self.current_mode_tag = 'aligned'
        self.current_timestamp_str = ''
        self.device_serial = None

        os.makedirs(self.capture_folder, exist_ok=True)

        self.pipeline = rs.pipeline() if RS_AVAILABLE else None
        self.config = rs.config() if RS_AVAILABLE else None
        self.pipeline_started = False
        self.align = rs.align(rs.stream.color) if RS_AVAILABLE else None
        self._last_camera_attempt = 0.0

        self.latest_frames = None
        self.lock = threading.Lock()
        self.capture_thread = None

    def check_imu_status(self):
        if not self.imu_available:
            self.imu._detect()
            self.imu_available = self.imu.available
        return self.imu_available

    def _discover_device(self, timeout_sec=2.0):
        if not RS_AVAILABLE:
            return None
        start = time.time()
        ctx = rs.context()
        while time.time() - start < timeout_sec:
            devices = ctx.query_devices()
            if len(devices) > 0:
                dev = devices[0]
                serial = dev.get_info(rs.camera_info.serial_number)
                name = dev.get_info(rs.camera_info.name)
                print(f"[INFO] RealSense detected: {name} (Serial: {serial})")
                return serial
            time.sleep(0.3)
        return None

    def _resolve_camera_mode(self):
        if self.simulate_camera or self.camera_source == 'simulate':
            return 'simulate'
        if self.camera_source == 'ros2':
            return 'ros2'
        if self.camera_source == 'usb':
            return 'usb'
        # 'auto' mode: use ROS 2 topics if already published or if pyrealsense2 is unavailable
        if self.ros2_bridge is not None and getattr(self.ros2_bridge, 'available', False):
            if self.ros2_bridge.has_topic(self.ros_color_topic) or not RS_AVAILABLE:
                return 'ros2'
        return 'usb'

    def _on_ros_depth_aligned(self, msg):
        cm = _ros_depth_to_colormap(msg)
        if cm is not None:
            with self._ros_depth_lock:
                self._latest_ros_depth_aligned = cm

    def _on_ros_depth_raw(self, msg):
        cm = _ros_depth_to_colormap(msg)
        if cm is not None:
            with self._ros_depth_lock:
                self._latest_ros_depth_raw = cm

    def _on_ros_color(self, msg):
        if not self.pipeline_started or self._camera_mode != 'ros2':
            return
        color_image = _ros_image_to_bgr(msg)
        if color_image is None:
            return
        now_ts = time.time()
        try:
            sec = int(msg.header.stamp.sec)
            nsec = int(msg.header.stamp.nanosec)
            hw_timestamp_ms = (sec * 1000.0 + nsec / 1_000_000.0) if (sec or nsec) else ((now_ts * 1000.0) % 1_000_000_000.0)
        except Exception:
            hw_timestamp_ms = (now_ts * 1000.0) % 1_000_000_000.0

        with self._ros_depth_lock:
            d_aligned = self._latest_ros_depth_aligned.copy() if self._latest_ros_depth_aligned is not None else None
            d_raw = self._latest_ros_depth_raw.copy() if self._latest_ros_depth_raw is not None else None

        if d_aligned is None:
            d_aligned = np.zeros((480, 640, 3), dtype=np.uint8)
            cv2.putText(d_aligned, "Waiting for ROS 2 Aligned Depth...", (85, 240), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (180, 200, 220), 2)
        if d_raw is None:
            d_raw = np.zeros((480, 640, 3), dtype=np.uint8)
            cv2.putText(d_raw, "Waiting for ROS 2 Raw Depth...", (105, 240), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (180, 200, 220), 2)

        self._process_and_dispatch_frames(color_image, d_aligned, d_raw, now_ts, hw_timestamp_ms)

    def start_camera(self):
        if self.pipeline_started:
            return

        now = time.time()
        if now - self._last_camera_attempt < 5.0:
            return
        self._last_camera_attempt = now

        mode = self._resolve_camera_mode()

        if mode == 'simulate':
            self._camera_mode = 'simulate'
            self.pipeline_started = True
            self.capture_thread = threading.Thread(target=self._simulated_capture_loop, daemon=True)
            self.capture_thread.start()
            print("[INFO] Camera running in SIMULATION mode (640x480 @ 30 synthetic FPS).")
            return

        if mode == 'ros2':
            if self.ros2_bridge is None:
                print("[WARN] CAMERA_SOURCE=ros2 is set, but ros2_bridge is unavailable.")
                return
            ok = self.ros2_bridge.subscribe_camera_topics(
                self.ros_color_topic,
                self.ros_depth_aligned_topic,
                self.ros_depth_raw_topic,
                self._on_ros_color,
                self._on_ros_depth_aligned,
                self._on_ros_depth_raw,
            )
            if ok:
                self._camera_mode = 'ros2'
                self.pipeline_started = True
                print(
                    f"[INFO] Camera started in ROS 2 mode (RGB={self.ros_color_topic}, "
                    f"AlignedDepth={self.ros_depth_aligned_topic}, RawDepth={self.ros_depth_raw_topic})."
                )
            else:
                print("[WARN] Failed to subscribe to ROS 2 camera topics; retrying in 5s.")
            return

        if not RS_AVAILABLE:
            print("[WARN] pyrealsense2 unavailable; set CAMERA_SOURCE=ros2 or SIMULATE_CAMERA=true.")
            return

        try:
            if not self.device_serial:
                self.device_serial = self._discover_device()
            if not self.device_serial:
                print("[WARN] No RealSense D435 camera detected yet.")
                return

            self.config = rs.config()
            self.config.enable_device(self.device_serial)
            self.config.enable_stream(rs.stream.depth, 640, 480, rs.format.z16, 30)
            self.config.enable_stream(rs.stream.color, 640, 480, rs.format.bgr8, 30)

            profile = self.pipeline.start(self.config)
            self._camera_mode = 'usb'
            self.pipeline_started = True

            device = profile.get_device()
            try:
                color_sensor = device.first_color_sensor()
                if color_sensor.supports(rs.option.auto_exposure_priority):
                    color_sensor.set_option(rs.option.auto_exposure_priority, 0.0)
            except Exception:
                pass

            self.capture_thread = threading.Thread(target=self._capture_loop, daemon=True)
            self.capture_thread.start()
        except Exception as e:
            self.pipeline_started = False
            print(f"[ERROR] Failed to start RealSense camera: {e}")

    def stop_camera(self):
        if self.pipeline_started:
            self.pipeline_started = False
            if self._camera_mode == 'ros2' and self.ros2_bridge is not None:
                self.ros2_bridge.unsubscribe_camera_topics()
            elif self._camera_mode == 'usb' and self.pipeline is not None:
                try:
                    self.pipeline.stop()
                except Exception:
                    pass

            if self.capture_thread is not None and self.capture_thread.is_alive():
                self.capture_thread.join(timeout=1.5)

            self._camera_mode = None
            print("[INFO] Camera stopped.")

    def _process_and_dispatch_frames(self, color_image, aligned_depth_colormap, raw_depth_colormap, now_ts, hw_timestamp_ms):
        """Update latest frame snapshot and write video, IMU, and ROS 2 sync rows when recording."""
        sensor_dict = {'RGB': color_image}
        if aligned_depth_colormap is not None:
            sensor_dict['D_ALIGNED'] = aligned_depth_colormap
        if raw_depth_colormap is not None:
            sensor_dict['D_RAW'] = raw_depth_colormap

        with self.lock:
            self.latest_frames = sensor_dict

            if self.is_recording:
                for stream_key, writer in self.video_writers.items():
                    if stream_key in sensor_dict:
                        writer.write(sensor_dict[stream_key])

                elapsed_s = round(now_ts - self.recording_start_time, 4)
                iso_time = datetime.fromtimestamp(now_ts).strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]

                if self.imu_writer is not None and self.imu_available:
                    imu_data = self.imu.read_sample()
                    if imu_data:
                        self.imu_writer.writerow([
                            self.frame_index,
                            iso_time,
                            elapsed_s,
                            round(hw_timestamp_ms, 2),
                            imu_data['ax'], imu_data['ay'], imu_data['az'],
                            imu_data['gx'], imu_data['gy'], imu_data['gz'],
                            imu_data['temp']
                        ])

                if self.ros2_bridge is not None:
                    self.ros2_bridge.record_frame_sync(
                        self.frame_index,
                        now_ts,
                        elapsed_s,
                        hw_timestamp_ms,
                    )

                self.frame_index += 1
                self.recorded_frames_count += 1

    def _simulated_capture_loop(self):
        """Generate synthetic 640x480 @ 30 FPS frames for headless testing without a USB camera."""
        sim_tick = 0
        while self.pipeline_started:
            loop_start = time.time()
            now_ts = loop_start
            hw_timestamp_ms = (now_ts * 1000.0) % 1_000_000_000.0

            rgb = np.zeros((480, 640, 3), dtype=np.uint8)
            rgb[:, :] = (28, 38, 30)
            cx = int(320 + 180 * np.sin(sim_tick * 0.08))
            cy = int(240 + 100 * np.cos(sim_tick * 0.05))
            cv2.circle(rgb, (cx, cy), 45, (60, 200, 90), -1)
            cv2.putText(rgb, "SIMULATED REALSENSE D435", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            cv2.putText(rgb, datetime.fromtimestamp(now_ts).strftime('%H:%M:%S.%f')[:-3], (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (180, 230, 255), 2)

            depth_base = np.tile(np.linspace(20, 220, 640, dtype=np.uint8), (480, 1))
            cv2.circle(depth_base, (cx, cy), 45, 240, -1)
            depth_aligned = cv2.applyColorMap(depth_base, cv2.COLORMAP_JET)
            depth_raw = cv2.applyColorMap(np.roll(depth_base, 24, axis=1), cv2.COLORMAP_JET)

            self._process_and_dispatch_frames(rgb, depth_aligned, depth_raw, now_ts, hw_timestamp_ms)
            sim_tick += 1

            elapsed = time.time() - loop_start
            sleep_for = max(0.001, (1.0 / 30.0) - elapsed)
            time.sleep(sleep_for)

    def _capture_loop(self):
        while self.pipeline_started:
            try:
                frames = self.pipeline.wait_for_frames(timeout_ms=1000)

                now_ts = time.time()
                hw_timestamp_ms = frames.get_timestamp()

                raw_depth_frame = frames.get_depth_frame()
                color_frame = frames.get_color_frame()

                if not raw_depth_frame or not color_frame:
                    continue

                color_image = np.asanyarray(color_frame.get_data())
                raw_depth_image = np.asanyarray(raw_depth_frame.get_data())

                aligned_depth_colormap = None
                raw_depth_colormap = None

                need_aligned = (
                    self.active_stream_sensor == 'D_ALIGNED'
                    or (self.is_recording and self.recording_mode == 'aligned')
                )
                if need_aligned:
                    aligned_frames = self.align.process(frames)
                    aligned_depth_frame = aligned_frames.get_depth_frame()
                    if aligned_depth_frame:
                        aligned_depth_image = np.asanyarray(aligned_depth_frame.get_data())
                        aligned_depth_colormap = cv2.applyColorMap(
                            cv2.convertScaleAbs(aligned_depth_image, alpha=0.03),
                            cv2.COLORMAP_JET
                        )

                if self.active_stream_sensor == 'D_RAW' or (self.is_recording and self.recording_mode == 'unaligned'):
                    raw_depth_colormap = cv2.applyColorMap(
                        cv2.convertScaleAbs(raw_depth_image, alpha=0.03),
                        cv2.COLORMAP_JET
                    )

                self._process_and_dispatch_frames(
                    color_image,
                    aligned_depth_colormap,
                    raw_depth_colormap,
                    now_ts,
                    hw_timestamp_ms,
                )
            except Exception:
                pass

    def _placeholder_frame(self, text: str) -> bytes:
        img = np.zeros((480, 640, 3), dtype=np.uint8)
        img[:, :] = (24, 30, 41)
        cv2.putText(img, text, (45, 235), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (200, 215, 230), 2)
        cv2.putText(img, "Check USB 3.0 connection or enable SIMULATE_CAMERA=true", (35, 275), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (140, 160, 180), 1)
        success, buffer = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
        return buffer.tobytes() if success else b''

    def get_frame(self):
        if not self.pipeline_started:
            self.start_camera()

        with self.lock:
            if not self.latest_frames:
                active_frame = None
            else:
                frame_ref = self.latest_frames.get(self.active_stream_sensor, self.latest_frames.get('RGB'))
                active_frame = frame_ref.copy() if frame_ref is not None else None

        if active_frame is None:
            return self._placeholder_frame("Waiting for Intel RealSense D435 Camera...")

        success, buffer = cv2.imencode('.jpg', active_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
        if not success:
            return None
        return buffer.tobytes()

    def start_recording(self):
        with self.lock:
            if self.is_recording or self.is_finalizing:
                return

            self.saved_filenames = []
            self.video_writers = {}
            self.frame_index = 0
            self.recorded_frames_count = 0
            self.recording_start_time = time.time()
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')

            if self.recording_mode == 'aligned':
                mode_tag = "aligned"
                streams_to_record = {
                    'RGB': f"RGB_{mode_tag}_{timestamp}.mp4",
                    'D_ALIGNED': f"D_{mode_tag}_{timestamp}.mp4"
                }
            else:
                mode_tag = "unaligned"
                streams_to_record = {
                    'RGB': f"RGB_{mode_tag}_{timestamp}.mp4",
                    'D_RAW': f"D_{mode_tag}_{timestamp}.mp4"
                }

            self.current_session_id = f"{mode_tag}_{timestamp}"
            self.current_mode_tag = mode_tag
            self.current_timestamp_str = timestamp

            for stream_key, filename in streams_to_record.items():
                filepath = os.path.join(self.capture_folder, filename)
                self.video_writers[stream_key] = cv2.VideoWriter(filepath, fourcc, 30.0, (640, 480))
                self.saved_filenames.append(filename)

            self.imu_file = None
            self.imu_writer = None
            if self.imu_available and self.record_imu:
                imu_filename = f"IMU_{mode_tag}_{timestamp}.csv"
                imu_filepath = os.path.join(self.capture_folder, imu_filename)
                self.imu_file = open(imu_filepath, mode='w', newline='', encoding='utf-8')
                self.imu_writer = csv.writer(self.imu_file)
                self.imu_writer.writerow([
                    'frame_index', 'timestamp_iso', 'elapsed_sec', 'realsense_hw_ts_ms',
                    'accel_x_g', 'accel_y_g', 'accel_z_g',
                    'gyro_x_dps', 'gyro_y_dps', 'gyro_z_dps', 'temp_c'
                ])
                self.saved_filenames.append(imu_filename)

            if self.ros2_bridge is not None and self.selected_ros_topics:
                ros_files = self.ros2_bridge.start_topic_recording(
                    list(self.selected_ros_topics),
                    self.capture_folder,
                    mode_tag,
                    timestamp,
                    self.recording_start_time,
                )
                self.saved_filenames.extend(ros_files)

            self.is_recording = True
            print(f"[INFO] Recording started ({self.recording_mode}): {self.saved_filenames}")

    def _remux_to_real_fps(self, filepath, real_fps):
        """
        Rewrite the video file header to the actual measured capture FPS,
        ensuring 1.0x real-time playback without fast-forward or slow-motion drift.
        """
        try:
            temp_path = filepath + ".tmp.mp4"
            cap = cv2.VideoCapture(filepath)
            if not cap.isOpened():
                return

            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')

            out = cv2.VideoWriter(temp_path, fourcc, real_fps, (width, height))
            while True:
                ret, frame = cap.read()
                if not ret:
                    break
                out.write(frame)

            cap.release()
            out.release()

            if os.path.exists(temp_path):
                os.replace(temp_path, filepath)
        except Exception as e:
            print(f"[WARN] Failed to normalize FPS header for {filepath}: {e}")

    def stop_recording(self):
        """
        Stop capture, close IMU and ROS 2 topic CSVs, normalize video FPS headers,
        write metadata.json, and bundle the session into a .ZIP archive.
        """
        with self.lock:
            if not self.is_recording:
                return []

            self.is_recording = False
            self.is_finalizing = True
            total_duration = max(0.1, time.time() - self.recording_start_time)

            for writer in self.video_writers.values():
                writer.release()
            self.video_writers = {}

            if self.imu_file is not None:
                try:
                    self.imu_file.flush()
                    self.imu_file.close()
                except Exception:
                    pass
                self.imu_file = None
                self.imu_writer = None

            saved_filenames = list(self.saved_filenames)
            session_id = self.current_session_id
            mode_tag = self.current_mode_tag
            timestamp_str = self.current_timestamp_str
            frames_count = self.recorded_frames_count
            rec_mode = self.recording_mode
            imu_used = bool(self.imu_available and self.record_imu)
            selected_topics = list(self.selected_ros_topics)
            thumb_frame = (
                self.latest_frames['RGB'].copy()
                if self.latest_frames and 'RGB' in self.latest_frames
                else None
            )

        try:
            ros2_summary = {}
            if self.ros2_bridge is not None:
                ros2_summary = self.ros2_bridge.stop_topic_recording()

            real_fps = round(frames_count / total_duration, 2)
            real_fps = max(5.0, min(30.0, real_fps))
            print(f"[INFO] Recording stopped: {frames_count} frames in {total_duration:.2f}s (actual FPS: {real_fps})")

            video_files = [f for f in saved_filenames if f.endswith('.mp4')]
            if abs(real_fps - 30.0) >= 1.0:
                print(f"[INFO] Normalizing video frame rate to {real_fps} FPS for exact real-time playback...")
                for vfile in video_files:
                    full_vp = os.path.join(self.capture_folder, vfile)
                    self._remux_to_real_fps(full_vp, real_fps)

            metadata_filename = f"metadata_{mode_tag}_{timestamp_str}.json"
            metadata_filepath = os.path.join(self.capture_folder, metadata_filename)
            metadata = {
                'session_id': session_id,
                'recording_mode': rec_mode,
                'simulate_camera': self.simulate_camera,
                'duration_sec': round(total_duration, 3),
                'total_frames': frames_count,
                'real_fps': real_fps,
                'imu_recorded': imu_used,
                'ros_domain_id': getattr(self.ros2_bridge, 'domain_id', None) if self.ros2_bridge else None,
                'selected_ros_topics': selected_topics,
                'ros2_summary': ros2_summary,
                'files': saved_filenames + [metadata_filename],
            }
            with open(metadata_filepath, 'w', encoding='utf-8') as mf:
                json.dump(metadata, mf, ensure_ascii=False, indent=2)
            saved_filenames.append(metadata_filename)

            zip_filename = f"dataset_{session_id}.zip"
            zip_filepath = os.path.join(self.capture_folder, zip_filename)

            if thumb_frame is not None:
                thumb_path = os.path.join(self.capture_folder, f"dataset_{session_id}_thumb.jpg")
                cv2.imwrite(thumb_path, thumb_frame)

            files_to_pack = [f for f in saved_filenames if os.path.exists(os.path.join(self.capture_folder, f))]
            with zipfile.ZipFile(zip_filepath, 'w', compression=zipfile.ZIP_STORED) as zf:
                for fname in files_to_pack:
                    full_p = os.path.join(self.capture_folder, fname)
                    zf.write(full_p, arcname=fname)

            for fname in files_to_pack:
                try:
                    os.remove(os.path.join(self.capture_folder, fname))
                except Exception:
                    pass

            print(f"[INFO] Session packaged successfully into: {zip_filename} ({len(files_to_pack)} files)")
            return [zip_filename]
        finally:
            with self.lock:
                self.is_finalizing = False
