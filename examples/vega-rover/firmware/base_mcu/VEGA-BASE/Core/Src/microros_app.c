/* micro-ROS on the base controller: wheel odometry, raw IMU and battery cut-off state up,
   velocity commands and the software e-stop down. Runs in comTask (FreeRTOS). */
#include <rclc/rclc.h>
#include <rclc/executor.h>
#include <nav_msgs/msg/odometry.h>
#include <geometry_msgs/msg/twist.h>
#include <sensor_msgs/msg/imu.h>
#include <std_msgs/msg/bool.h>

static rcl_node_t node;
static rcl_publisher_t odom_pub, imu_pub;
static rcl_subscription_t cmd_sub, estop_sub;

void StartComTask(void *arg) {
  rclc_node_init_default(&node, "vega_base", "", &support);
  rclc_publisher_init_best_effort(&odom_pub, &node,
      ROSIDL_GET_MSG_TYPE_SUPPORT(nav_msgs, msg, Odometry), "wheel/odom");
  rclc_publisher_init_best_effort(&imu_pub, &node,
      ROSIDL_GET_MSG_TYPE_SUPPORT(sensor_msgs, msg, Imu), "imu/data_raw");
  rclc_subscription_init_default(&cmd_sub, &node,
      ROSIDL_GET_MSG_TYPE_SUPPORT(geometry_msgs, msg, Twist), "cmd_vel");
  rclc_subscription_init_default(&estop_sub, &node,
      ROSIDL_GET_MSG_TYPE_SUPPORT(std_msgs, msg, Bool), "estop");
}
