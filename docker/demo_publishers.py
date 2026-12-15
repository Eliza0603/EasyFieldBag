#!/usr/bin/env python3
import math
import time
import rclpy
from rclpy.node import Node
from geometry_msgs.msg import Twist
from sensor_msgs.msg import NavSatFix, NavSatStatus
from std_msgs.msg import Float32, Bool


class DemoAgPublishers(Node):
    """Demo node publishing typical agricultural robotics topics on ROS 2 Jazzy."""

    def __init__(self):
        super().__init__('agricultura_demo_publishers')
        self.t0 = time.time()

        self.pub_cmd_vel = self.create_publisher(Twist, '/tractor/cmd_vel', 10)
        self.pub_gps = self.create_publisher(NavSatFix, '/gps/fix', 10)
        self.pub_flow = self.create_publisher(Float32, '/sprayer/flow_rate', 10)
        self.pub_active = self.create_publisher(Bool, '/sprayer/active', 10)

        self.create_timer(0.10, self._pub_cmd_vel_cb)   # 10 Hz
        self.create_timer(0.20, self._pub_gps_cb)       # 5 Hz
        self.create_timer(0.05, self._pub_flow_cb)      # 20 Hz
        self.create_timer(1.00, self._pub_active_cb)    # 1 Hz

        self.get_logger().info(
            'Demo publishers started: /tractor/cmd_vel, /gps/fix, /sprayer/flow_rate, /sprayer/active'
        )

    def _pub_cmd_vel_cb(self):
        t = time.time() - self.t0
        msg = Twist()
        msg.linear.x = 1.8 + 0.2 * math.sin(t * 0.5)
        msg.angular.z = 0.05 * math.cos(t * 0.3)
        self.pub_cmd_vel.publish(msg)

    def _pub_gps_cb(self):
        t = time.time() - self.t0
        msg = NavSatFix()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'gps_link'
        msg.status.status = NavSatStatus.STATUS_FIX
        msg.status.service = NavSatStatus.SERVICE_GPS
        msg.latitude = -22.8170 + 0.00001 * t
        msg.longitude = -47.0697 + 0.000005 * math.sin(t * 0.2)
        msg.altitude = 610.0 + 0.1 * math.sin(t)
        self.pub_gps.publish(msg)

    def _pub_flow_cb(self):
        t = time.time() - self.t0
        msg = Float32()
        msg.data = float(12.5 + 1.5 * math.sin(t * 2.0))
        self.pub_flow.publish(msg)

    def _pub_active_cb(self):
        t = time.time() - self.t0
        msg = Bool()
        msg.data = (int(t) % 10) < 8
        self.pub_active.publish(msg)


def main():
    rclpy.init()
    node = DemoAgPublishers()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
