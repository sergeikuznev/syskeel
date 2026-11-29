from launch import LaunchDescription
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        Node(package='vega_nav', executable='ekf_node', name='vega_ekf', parameters=['config/ekf.yaml']),
        Node(package='vega_power', executable='battery_monitor', name='battery_monitor'),
        Node(package='vega_safety', executable='safety_monitor', name='safety_monitor', parameters=[{'stop_distance': 0.25}]),
        Node(package='vega_perception', executable='tof_driver', name='tof_front'),
    ])
