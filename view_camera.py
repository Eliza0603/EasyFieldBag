import time
import sys
import pyrealsense2 as rs
import numpy as np
import cv2


def wait_for_device(timeout_seconds=5):
    """Wait for the RealSense device to be recognized by the system."""
    start = time.time()
    ctx = rs.context()
    while time.time() - start < timeout_seconds:
        devs = ctx.query_devices()
        if len(devs) > 0:
            return devs[0]
        time.sleep(0.3)
    return None


print("[DEBUG] Checking RealSense connections...")
device = wait_for_device(5)

if not device:
    print("[ERROR] No RealSense camera detected.")
    sys.exit(1)

dev_name = device.get_info(rs.camera_info.name)
serial = device.get_info(rs.camera_info.serial_number)
print(f"[DEBUG] Device found: {dev_name} (Serial: {serial})")

# Initialize pipeline
pipeline = rs.pipeline()
config = rs.config()

# Bind the pipeline specifically to this physical camera
config.enable_device(serial)
config.enable_stream(rs.stream.depth, 640, 480, rs.format.z16, 30)
config.enable_stream(rs.stream.color, 640, 480, rs.format.bgr8, 30)

# Create spatial alignment object (Depth -> RGB)
align = rs.align(rs.stream.color)

pipeline_started = False

try:
    print("[DEBUG] Starting pipeline.start(config)...")
    profile = pipeline.start(config)
    pipeline_started = True

    device_running = profile.get_device()

    # --- TEMPORAL SYNC: Disable auto_exposure_priority ---
    try:
        color_sensor = device_running.first_color_sensor()
        if color_sensor.supports(rs.option.auto_exposure_priority):
            color_sensor.set_option(rs.option.auto_exposure_priority, 0.0)
            print("[DEBUG] Temporal Sync Active: Auto-exposure priority disabled (constant FPS).")
    except Exception as ex_sync:
        print(f"[WARN] Failed to set auto-exposure priority: {ex_sync}")

    usb_speed = device_running.get_info(rs.camera_info.usb_type_descriptor)
    print(f"[DEBUG] Hardware Connection: USB {usb_speed}")

    if "3." not in str(usb_speed):
        print("\n[ALERT] Connected in USB 2.x mode. Make sure to use a USB 3.0 port and cable.\n")

    print("[DEBUG] Entering video loop. Press 'q' in the window to exit.")

    while True:
        # wait_for_frames() performs temporal matching of depth and color frames
        frames = pipeline.wait_for_frames(5000)

        # SPATIAL ALIGNMENT: Reprojects depth pixels onto the RGB optical grid
        aligned_frames = align.process(frames)
        depth_frame = aligned_frames.get_depth_frame()
        color_frame = aligned_frames.get_color_frame()

        if not depth_frame or not color_frame:
            continue

        depth_image = np.asanyarray(depth_frame.get_data())
        color_image = np.asanyarray(color_frame.get_data())

        # Depth colormap
        depth_colormap = cv2.applyColorMap(
            cv2.convertScaleAbs(depth_image, alpha=0.03),
            cv2.COLORMAP_JET
        )

        # Stack both images side by side with spatial (x, y) and temporal (t) sync
        images = np.hstack((color_image, depth_colormap))
        cv2.imshow('RealSense D435: Color (Left) & Aligned Depth (Right)', images)

        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

except Exception as e:
    print(f"\n[DEBUG] EXCEPTION CAUGHT: {e}")
    if "busy" in str(e).lower():
        print("\n--> TIP: The device is busy. Run in terminal:")
        print("    sudo fuser -k /dev/video*")
        print("    killall -9 python python3\n")

finally:
    print("\n[DEBUG] Cleaning up and releasing resources...")
    if pipeline_started:
        pipeline.stop()
        print("[DEBUG] Pipeline stopped.")
    cv2.destroyAllWindows()
    print("[DEBUG] Finished.")
