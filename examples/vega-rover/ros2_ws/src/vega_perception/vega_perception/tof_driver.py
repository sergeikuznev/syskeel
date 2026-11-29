"""tof_front: VL53L8CX 8x8 time-of-flight sensor on I2C; publishes the nearest zone as a Range."""
import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Range


class TofFront(Node):
    def __init__(self):
        super().__init__('tof_front')
        self.pub = self.create_publisher(Range, '/tof/front', 10)
