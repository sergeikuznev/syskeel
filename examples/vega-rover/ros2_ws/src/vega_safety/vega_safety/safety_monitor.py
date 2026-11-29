"""safety_monitor: raises the software e-stop on low battery, an obstacle closer than 0.25 m,
or a stale scan. The hardware e-stop cuts motor power on its own (SAF-001)."""
import rclpy
from rclpy.node import Node
from std_msgs.msg import Bool
from sensor_msgs.msg import BatteryState, LaserScan, Range


class SafetyMonitor(Node):
    def __init__(self):
        super().__init__('safety_monitor')
        self.estop = self.create_publisher(Bool, '/estop', 10)
        self.create_subscription(BatteryState, '/battery_state', self.on_battery, 10)
        self.create_subscription(LaserScan, '/scan', self.on_scan, 10)
        self.create_subscription(Range, '/tof/front', self.on_tof, 10)
