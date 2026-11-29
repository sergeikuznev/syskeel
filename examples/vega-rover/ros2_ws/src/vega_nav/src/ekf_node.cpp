// vega_ekf: fuses wheel odometry and the IMU into one pose estimate (planar EKF, 100 Hz).
#include "rclcpp/rclcpp.hpp"
#include "nav_msgs/msg/odometry.hpp"
#include "sensor_msgs/msg/imu.hpp"

class Ekf : public rclcpp::Node {
 public:
  Ekf() : Node("vega_ekf") {
    odom_sub_ = create_subscription<nav_msgs::msg::Odometry>("/wheel/odom", 10, std::bind(&Ekf::on_odom, this, std::placeholders::_1));
    imu_sub_ = create_subscription<sensor_msgs::msg::Imu>("/imu/data_raw", 50, std::bind(&Ekf::on_imu, this, std::placeholders::_1));
    pub_ = create_publisher<nav_msgs::msg::Odometry>("/odometry/filtered", 10);
  }
};
