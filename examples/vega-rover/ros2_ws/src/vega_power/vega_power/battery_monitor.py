"""battery_monitor: reads the INA226 on the Pi's I2C bus and publishes the pack state at 2 Hz."""
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import BatteryState


class BatteryMonitor(Node):
    def __init__(self):
        super().__init__('battery_monitor')
        self.pub = self.create_publisher(BatteryState, '/battery_state', 10)
        self.timer = self.create_timer(0.5, self.tick)
