// VEGA architecture. Edited from the SysKeel page (System, Electrical and Power views). Hand edits are fine,
// but the page rewrites this file in this layout. Boards and their ports come from VEGA_facts.sysml.
package VEGA_arch {
    private import VEGA_facts::*;

    port def PowerRail :> Power;
    port def CsiLink :> Signal { doc /* MIPI CSI-2 camera link */ }

    part def RaspberryPi5 {
        doc /* Main computer */
        port usb_mcu : ~UsbLink;
        port usb_lidar : UsbLink;
        port i2c : I2cBus;
        port csi : ~CsiLink;
        port vin : ~PowerRail;
    }

    part def TB6612 {
        doc /* Dual motor driver */
        port pwm : ~PwmOut;
        port ain1 : ~GpioOut;
        port ain2 : ~GpioOut;
        port bin1 : ~GpioOut;
        port bin2 : ~GpioOut;
        port vm : ~PowerRail;
        port out_a : PowerRail;
        port out_b : PowerRail;
    }

    part def GearMotor {
        doc /* Gear motor, 7.4 V */
        port power : ~PowerRail;
    }

    part def MT6701 {
        doc /* Magnetic wheel encoder */
        port ab : ~EncoderIn;
        port z : ~GpioIn;
    }

    part def ICM42688 {
        doc /* 6-axis IMU */
        port spi : ~SpiBus;
        port cs : ~GpioOut;
        port vcc : ~PowerRail;
    }

    part def RplidarC1 {
        doc /* 2D lidar */
        port usb : ~UsbLink;
    }

    part def VL53L8CX {
        doc /* Time-of-flight sensor, 8×8 zones */
        port i2c : ~I2cBus;
    }

    part def PiCamera3 {
        doc /* Camera, 12 MP */
        port csi : CsiLink;
    }

    part def RFM95W {
        doc /* LoRa radio, 920 MHz */
        port spi : ~SpiBus;
        port nss : ~GpioOut;
        port rst : ~GpioOut;
        port vcc : ~PowerRail;
    }

    part def LiPo2S {
        doc /* LiPo battery, 2S */
        port out : PowerRail;
    }

    part def INA226 {
        doc /* Current and voltage monitor */
        port vin : ~PowerRail;
        port vout : PowerRail;
        port i2c : ~I2cBus;
    }

    part def Buck5V {
        doc /* 5 V regulator */
        port vin : ~PowerRail;
        port vout : PowerRail;
    }

    part def EStop {
        doc /* Emergency stop button */
        port line_in : ~PowerRail;
        port line_out : PowerRail;
    }

    part vega {
        part OBC {
            part base_mcu : VEGA_BASE {
                attribute kind = "mcu";
                attribute part_number = "WeAct STM32F411CEU6 Black Pill";
                attribute supplier = "AliExpress";
                attribute unit_cost = "US$4.20";
                attribute mass_g = "6";
                port vin : ~PowerRail {
                    attribute voltage = "5 V";
                    attribute current = "0.12 A";
                }
                port v3v3 : PowerRail {
                    attribute voltage = "3.3 V";
                    attribute max_current = "0.3 A";
                }
            }
            part computer : RaspberryPi5 {
                attribute kind = "computer";
                attribute part_number = "Raspberry Pi 5, 8 GB";
                attribute manufacturer = "Raspberry Pi Ltd";
                attribute supplier = "Cytron";
                attribute link = "https://www.raspberrypi.com/products/raspberry-pi-5/";
                attribute unit_cost = "RM 389";
                attribute mass_g = "46";
                port i2c : I2cBus {
                    attribute pins = "SDA=GPIO2 (pin 3), SCL=GPIO3 (pin 5)";
                }
                port vin : ~PowerRail {
                    attribute voltage = "5 V";
                    attribute current = "3 A";
                }
            }
        }
        part MOB {
            part driver : TB6612 {
                attribute kind = "driver";
                attribute part_number = "TB6612FNG carrier";
                attribute supplier = "LCSC";
                attribute unit_cost = "¥9.80";
                attribute mass_g = "3";
                port pwm : ~PwmOut {
                    attribute pins = "CH3=PWMA, CH4=PWMB";
                }
                port vm : ~PowerRail {
                    attribute voltage = "7.4 V";
                    attribute current = "2.4 A";
                }
            }
            part motor_l : GearMotor {
                attribute kind = "actuator";
                attribute part_number = "JGA25-370-280RPM";
                attribute supplier = "AliExpress";
                attribute unit_cost = "US$6.90";
                attribute mass_g = "95";
            }
            part motor_r : GearMotor {
                attribute kind = "actuator";
                attribute part_number = "JGA25-370-280RPM";
                attribute supplier = "AliExpress";
                attribute unit_cost = "US$6.90";
                attribute mass_g = "95";
            }
            part enc_l : MT6701 {
                attribute kind = "feedback";
                attribute part_number = "MT6701QT-STD";
                attribute supplier = "LCSC";
                attribute unit_cost = "¥6.50";
                attribute mass_g = "2";
            }
            part enc_r : MT6701 {
                attribute kind = "feedback";
                attribute part_number = "MT6701QT-STD";
                attribute supplier = "LCSC";
                attribute unit_cost = "¥6.50";
                attribute mass_g = "2";
            }
        }
        part GNC {
            part imu : ICM42688 {
                attribute kind = "inertial";
                attribute part_number = "ICM-42688-P";
                attribute manufacturer = "TDK InvenSense";
                attribute supplier = "LCSC";
                attribute unit_cost = "¥18.50";
                attribute mass_g = "1";
                port spi : ~SpiBus {
                    attribute pins = "SCK=SCLK, MISO=SDO, MOSI=SDI";
                }
                port vcc : ~PowerRail {
                    attribute voltage = "3.3 V";
                    attribute current = "0.01 A";
                }
            }
            part lidar : RplidarC1 {
                attribute kind = "perception";
                attribute part_number = "RPLIDAR C1";
                attribute manufacturer = "Slamtec";
                attribute supplier = "Cytron";
                attribute unit_cost = "RM 329";
                attribute mass_g = "110";
            }
            part tof_front : VL53L8CX {
                attribute kind = "perception";
                attribute part_number = "VL53L8CX-SATEL";
                attribute manufacturer = "STMicroelectronics";
                attribute supplier = "Mouser";
                attribute unit_cost = "US$24.50";
                attribute mass_g = "2";
            }
            part camera : PiCamera3 {
                attribute kind = "perception";
                attribute part_number = "Camera Module 3 Wide";
                attribute manufacturer = "Raspberry Pi Ltd";
                attribute supplier = "Cytron";
                attribute unit_cost = "RM 175";
                attribute mass_g = "4";
            }
        }
        part COMM {
            part radio : RFM95W {
                attribute kind = "radio";
                attribute part_number = "RFM95W-915S2";
                attribute manufacturer = "HopeRF";
                attribute supplier = "LCSC";
                attribute unit_cost = "¥38";
                attribute mass_g = "3";
                port vcc : ~PowerRail {
                    attribute voltage = "3.3 V";
                    attribute current = "0.12 A";
                }
            }
        }
        part EPS {
            part battery : LiPo2S {
                attribute kind = "power_source";
                attribute part_number = "2S 5000 mAh 50C, XT60";
                attribute supplier = "local hobby shop";
                attribute unit_cost = "RM 145";
                attribute mass_g = "250";
                port out : PowerRail {
                    attribute voltage = "7.4 V";
                    attribute max_current = "20 A";
                }
            }
            part power_monitor : INA226 {
                attribute kind = "power_monitor";
                attribute part_number = "INA226AIDGSR";
                attribute manufacturer = "Texas Instruments";
                attribute supplier = "LCSC";
                attribute unit_cost = "¥7.20";
                attribute mass_g = "2";
                port vin : ~PowerRail {
                    attribute voltage = "7.4 V";
                }
                port vout : PowerRail {
                    attribute voltage = "7.4 V";
                    attribute max_current = "10 A";
                }
            }
            part buck_5v : Buck5V {
                attribute kind = "power_conversion";
                attribute part_number = "D36V50F5";
                attribute manufacturer = "Pololu";
                attribute supplier = "Mouser";
                attribute unit_cost = "US$24.95";
                attribute mass_g = "8";
                port vin : ~PowerRail {
                    attribute voltage = "7.4 V";
                    attribute current = "2.6 A";
                }
                port vout : PowerRail {
                    attribute voltage = "5 V";
                    attribute max_current = "5.5 A";
                }
            }
        }
        part SAF {
            part estop : EStop {
                attribute kind = "safety";
                attribute part_number = "22 mm latching E-stop, 1 NC";
                attribute supplier = "AliExpress";
                attribute unit_cost = "US$3.80";
                attribute mass_g = "40";
                port line_in : ~PowerRail {
                    attribute voltage = "7.4 V";
                }
                port line_out : PowerRail {
                    attribute voltage = "7.4 V";
                    attribute max_current = "10 A";
                }
            }
        }

        connect OBC.base_mcu.SPI1 to COMM.radio.spi {
            attribute carries = "Telemetry over radio";
        }
        connect OBC.base_mcu.LORA_NSS to COMM.radio.nss;
        connect OBC.base_mcu.LORA_RST to COMM.radio.rst;
        connect OBC.base_mcu.SPI2 to GNC.imu.spi {
            attribute carries = "Acceleration, rotation";
        }
        connect OBC.base_mcu.IMU_CS to GNC.imu.cs;
        connect OBC.base_mcu.TIM3 to MOB.driver.pwm {
            attribute carries = "Motor speed and direction";
        }
        connect OBC.base_mcu.AIN1 to MOB.driver.ain1;
        connect OBC.base_mcu.AIN2 to MOB.driver.ain2;
        connect OBC.base_mcu.BIN1 to MOB.driver.bin1;
        connect OBC.base_mcu.BIN2 to MOB.driver.bin2;
        connect OBC.base_mcu.TIM4 to MOB.enc_l.ab {
            attribute carries = "Left wheel angle";
        }
        connect OBC.base_mcu.ENC_L_Z to MOB.enc_l.z;
        connect OBC.base_mcu.TIM2 to MOB.enc_r.ab {
            attribute carries = "Right wheel angle";
        }
        connect OBC.base_mcu.ENC_R_Z to MOB.enc_r.z;
        connect OBC.base_mcu.USB_OTG_FS to OBC.computer.usb_mcu {
            attribute carries = "ROS 2 messages (micro-ROS)";
            attribute ros = "micro-ROS agent";
            attribute length = "0.15 m";
        }
        connect OBC.computer.usb_lidar to GNC.lidar.usb {
            attribute carries = "Laser scan";
        }
        connect OBC.computer.i2c to GNC.tof_front.i2c {
            attribute carries = "Distance ahead";
        }
        connect OBC.computer.i2c to EPS.power_monitor.i2c {
            attribute carries = "Battery voltage and current";
        }
        connect GNC.camera.csi to OBC.computer.csi {
            attribute carries = "Video";
        }
        connect EPS.battery.out to SAF.estop.line_in {
            attribute gauge = "16 AWG";
            attribute length = "0.25 m";
            attribute connector = "XT60";
        }
        connect SAF.estop.line_out to EPS.power_monitor.vin {
            attribute gauge = "16 AWG";
            attribute length = "0.2 m";
        }
        connect EPS.power_monitor.vout to EPS.buck_5v.vin {
            attribute gauge = "18 AWG";
            attribute length = "0.1 m";
        }
        connect EPS.power_monitor.vout to MOB.driver.vm {
            attribute gauge = "18 AWG";
            attribute length = "0.2 m";
            attribute connector = "XT30";
        }
        connect EPS.buck_5v.vout to OBC.computer.vin {
            attribute gauge = "18 AWG";
            attribute length = "0.15 m";
        }
        connect EPS.buck_5v.vout to OBC.base_mcu.vin {
            attribute gauge = "22 AWG";
            attribute length = "0.15 m";
        }
        connect OBC.base_mcu.v3v3 to GNC.imu.vcc;
        connect OBC.base_mcu.v3v3 to COMM.radio.vcc;
        connect MOB.driver.out_a to MOB.motor_l.power {
            attribute carries = "Left motor power";
            attribute gauge = "20 AWG";
            attribute length = "0.3 m";
        }
        connect MOB.driver.out_b to MOB.motor_r.power {
            attribute carries = "Right motor power";
            attribute gauge = "20 AWG";
            attribute length = "0.3 m";
        }
    }

    allocate ROS::vega_base to vega.OBC.base_mcu;
    allocate ROS::vega_ekf to vega.OBC.computer;
    allocate ROS::battery_monitor to vega.OBC.computer;
    allocate ROS::safety_monitor to vega.OBC.computer;
    allocate ROS::tof_front to vega.OBC.computer;
    allocate ROS::lidar to vega.OBC.computer;
    allocate ROS::path_follower to vega.OBC.computer;

    satisfy 'EPS-001' by vega.EPS.battery;
    satisfy 'EPS-002' by vega.EPS.power_monitor;
    satisfy 'SAF-001' by vega.SAF.estop;
    satisfy 'MOB-002' by vega.MOB.enc_l;
    satisfy 'MOB-002' by vega.MOB.enc_r;

    // ROS2 plan: nodes and the topics they publish (out) and subscribe to (in), drawn on the page.
    // A node with the same name in the code is the same node; the page shows what is planned but not built.
    action lidar {
        doc /* sllidar_ros2 driver (third-party package, launched separately) */
        out item '/scan' : 'sensor_msgs/msg/LaserScan';
    }
    action path_follower {
        doc /* Nav2 controller: follows the inspection route, keeps 0.4 m from walls */
        out item '/cmd_vel' : 'geometry_msgs/msg/Twist';
        in item '/odometry/filtered' : 'nav_msgs/msg/Odometry';
        in item '/scan' : 'sensor_msgs/msg/LaserScan';
    }
}
