FROM ros:jazzy-ros-base

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3-pip \
    python3-colcon-common-extensions \
    python3-opencv \
    python3-numpy \
    python3-smbus \
    i2c-tools \
    v4l-utils \
    libusb-1.0-0 \
    libgl1 \
    libglib2.0-0 \
    ros-jazzy-rmw-cyclonedds-cpp \
    ros-jazzy-rmw-fastrtps-cpp \
    ros-jazzy-common-interfaces \
    ros-jazzy-tf2-msgs \
    ros-jazzy-geographic-msgs \
    ros-jazzy-rosbag2-py \
    && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir --break-system-packages --ignore-installed \
    "numpy<2" \
    "nicegui>=1.4.0" \
    "smbus2>=0.4.3" \
    && (pip3 install --no-cache-dir --break-system-packages --ignore-installed "pyrealsense2>=2.55.1" || echo "[INFO] pyrealsense2 unavailable for this architecture; falling back to ROS 2 camera topics mode")

WORKDIR /ros2_ws
COPY . /ros2_ws/src/agricultura_datacapture

RUN cp /ros2_ws/src/agricultura_datacapture/docker/ros_entrypoint.sh /ros_entrypoint.sh \
    && sed -i 's/\r$//' /ros_entrypoint.sh \
    && chmod +x /ros_entrypoint.sh

RUN bash -c "source /opt/ros/jazzy/setup.bash && colcon build --symlink-install"

ENTRYPOINT ["/ros_entrypoint.sh"]
CMD ["ros2", "launch", "agricultura_datacapture", "datacapture.launch.py"]
