import os
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    host_arg = DeclareLaunchArgument(
        'host',
        default_value=os.environ.get('DATACAPTURE_HOST', '0.0.0.0'),
        description='Bind host address for the NiceGUI web server'
    )
    port_arg = DeclareLaunchArgument(
        'port',
        default_value=os.environ.get('DATACAPTURE_PORT', '8014'),
        description='HTTP port for the NiceGUI web server'
    )
    capture_folder_arg = DeclareLaunchArgument(
        'capture_folder',
        default_value=os.environ.get('DATACAPTURE_FOLDER', 'captures'),
        description='Directory where ZIP dataset archives and thumbnails are saved'
    )
    simulate_camera_arg = DeclareLaunchArgument(
        'simulate_camera',
        default_value=os.environ.get('SIMULATE_CAMERA', 'false'),
        description='Enable synthetic RGB/Depth frame generator when true'
    )
    camera_source_arg = DeclareLaunchArgument(
        'camera_source',
        default_value=os.environ.get('CAMERA_SOURCE', 'usb'),
        description='Camera source mode: usb (default, standalone), auto, ros2, or simulate'
    )
    ros_color_topic_arg = DeclareLaunchArgument(
        'ros_color_topic',
        default_value=os.environ.get('ROS_COLOR_TOPIC', '/camera/camera/color/image_raw'),
        description='ROS 2 topic for the RGB image stream'
    )
    ros_depth_aligned_topic_arg = DeclareLaunchArgument(
        'ros_depth_aligned_topic',
        default_value=os.environ.get('ROS_DEPTH_ALIGNED_TOPIC', '/camera/camera/aligned_depth_to_color/image_raw'),
        description='ROS 2 topic for depth image aligned to RGB'
    )
    ros_depth_raw_topic_arg = DeclareLaunchArgument(
        'ros_depth_raw_topic',
        default_value=os.environ.get('ROS_DEPTH_RAW_TOPIC', '/camera/camera/depth/image_rect_raw'),
        description='ROS 2 topic for the raw depth image stream'
    )

    datacapture_node = Node(
        package='agricultura_datacapture',
        executable='datacapture_node',
        name='agricultura_datacapture',
        output='screen',
        emulate_tty=True,
        parameters=[{
            'host': ParameterValue(LaunchConfiguration('host'), value_type=str),
            'port': ParameterValue(LaunchConfiguration('port'), value_type=int),
            'capture_folder': ParameterValue(LaunchConfiguration('capture_folder'), value_type=str),
            'simulate_camera': ParameterValue(LaunchConfiguration('simulate_camera'), value_type=bool),
            'camera_source': ParameterValue(LaunchConfiguration('camera_source'), value_type=str),
            'ros_color_topic': ParameterValue(LaunchConfiguration('ros_color_topic'), value_type=str),
            'ros_depth_aligned_topic': ParameterValue(LaunchConfiguration('ros_depth_aligned_topic'), value_type=str),
            'ros_depth_raw_topic': ParameterValue(LaunchConfiguration('ros_depth_raw_topic'), value_type=str),
        }],
    )

    return LaunchDescription([
        host_arg,
        port_arg,
        capture_folder_arg,
        simulate_camera_arg,
        camera_source_arg,
        ros_color_topic_arg,
        ros_depth_aligned_topic_arg,
        ros_depth_raw_topic_arg,
        datacapture_node,
    ])
