import sys
from nicegui import app, ui

from agricultura_datacapture.ros2_bridge import ROS2TopicBridge
from agricultura_datacapture.recorder import VideoRecorder
from agricultura_datacapture.web_app import configure_web_app


def main(args=None):
    """Main entrypoint for the ROS 2 Jazzy plugin + NiceGUI web server."""
    cli_args = args if args is not None else sys.argv

    ros2_bridge = ROS2TopicBridge()
    ros2_bridge.start(recorder_ref=None, node_name='agricultura_datacapture', cli_args=cli_args)

    params = ros2_bridge.get_ros_params()
    host = params['host']
    port = params['port']
    capture_folder = params['capture_folder']
    simulate_camera = params['simulate_camera']

    recorder = VideoRecorder(
        capture_folder=capture_folder,
        ros2_bridge=ros2_bridge,
        simulate_camera=simulate_camera,
        camera_source=params['camera_source'],
        ros_color_topic=params['ros_color_topic'],
        ros_depth_aligned_topic=params['ros_depth_aligned_topic'],
        ros_depth_raw_topic=params['ros_depth_raw_topic'],
    )
    ros2_bridge.recorder_ref = recorder

    configure_web_app(recorder=recorder, ros2_bridge=ros2_bridge, capture_folder=capture_folder)

    def _shutdown():
        if recorder.is_recording:
            try:
                recorder.stop_recording()
            except Exception as e:
                print(f'[WARN] Error finalizing active recording during shutdown: {e}')
        recorder.stop_camera()
        ros2_bridge.stop()

    app.on_shutdown(_shutdown)

    ui.run(
        host=host,
        port=port,
        title='ROS 2 Jazzy Dashboard - RealSense + IMU',
        reload=False,
        show=False,
    )


if __name__ == '__main__':
    main()
