# 智能巡检平台 · ROSOrin 车端

本仓库为 ROSOrin / MentorPi 连接巡检平台提供车端适配器。机器人固件、底盘、雷达、IMU、相机、建图和 Nav2 由设备现有 ROS 2 工作空间提供。适配器读取现场遥测，调用现有建图和导航入口，并处理平台任务、巡检照片与事件回传。

## 接入入口

[ROSOrin 接入指南](docs/ROSOrin只读接入.md)说明如何配置只读心跳、实时地图和画面，随后按需启用受管建图、地图加载、导航与正式巡检。

| 路径 | 用途 |
| --- | --- |
| `scripts/rosorin_observer.py` | 订阅雷达、里程、IMU、RGB、电量和地图，提供现场状态接口及平台心跳 |
| `scripts/rosorin_mapping.py`、`rosorin_stage_map.py` | 管理受管建图，保存、上传和加载地图 |
| `scripts/rosorin_single_goal.py`、`rosorin_keepout*.py` | 对接现场 Nav2，管理单点目标和禁行区 |
| `scripts/rosorin_patrol.py`、`rosorin_stage_deployment.py` | 执行正式巡检，接收冻结的路线和地图 |
| `src/ylhb_mobile_bridge/` | 路线校验、持久化队列、云通信、地图及照片上传 |
| `deploy/rosorin-observer.service` | 监督观察进程，启动时加载厂商 ROS 工作空间 |
| `tools/route_map_tool/` | 离线检查和编辑路线 |

## 构建与检查

在设备的 MentorPi 环境使用厂商提供的 ROS 2 Humble。部署目录、设备身份、证书和服务配置以接入指南为准。可在独立工作空间构建共享 Python 包：

```bash
source /home/ubuntu/ros2_ws/install/setup.bash
colcon build --packages-select ylhb_mobile_bridge
source install/setup.bash
python3 scripts/smoke_robot_platform_v1.py
```

离线检查通过后，在已有观察服务上确认心跳、里程、雷达、IMU 和 RGB 数据持续更新。现场导航、巡检和运动验收由现场操作员执行。

## 文档

- [ROSOrin 遥测、建图与受管巡检](docs/ROSOrin只读接入.md)
- [路线 JSON 字段参考](docs/路线JSON字段参考.md)
- [二值禁行区检查](docs/二值禁行区安全地图操作.md)
- [Robot Platform Protocol v1](docs/protocol/robot-platform-v1.md)
