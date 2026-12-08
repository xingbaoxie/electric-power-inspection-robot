# ROSOrin 只读观察节点

在 MentorPi 容器内以厂商驱动所用的 ubuntu 用户运行 scripts/rosorin_observer.py。先加载 /home/ubuntu/ros2_ws/install/setup.bash。容器需能导入 rclpy、cv_bridge 和 cv2。节点订阅里程计、雷达、IMU、Aurora RGB 和电池毫伏，不启动驱动，也不发布控制指令。

| 环境变量 | 配置 |
| --- | --- |
| ROSORIN_DEVICE_ID | 在平台 Robot Bridge 注册的专用设备 ID |
| ROSORIN_DEVICE_TOKEN_FILE | 只允许运行用户读取的设备令牌文件路径 |
| ROSORIN_HEARTBEAT_URL | 平台设备心跳完整地址。现场可通过 SSH 反向转发访问 PC 回环地址。 |
| ROSORIN_PREVIEW_PORT | 车端回环 JPEG 接口端口，默认 18086 |

节点每 3 秒上报心跳。state=idle 表示观察节点没有平台作业；厂商导航可独立运行。health.topics 的 ageMs 是距离本地接收的时长，sourceStampNs 来自 ROS 消息头。电池消息无消息头，因此只上报毫伏和接收时长。启动后尚未接收到的传感器没有对应字段。

GET /preview.jpg 按请求编码最近收到的 RGB 帧，返回 X-Source-Stamp-Ns。启动后尚无画面，或最近 2 秒未收到画面，返回 503。服务只监听回环地址。现场用 SSH 本地转发供 PC Spring 访问。停止观察节点即可撤销接入，不需要停止厂商导航。

GET /live 返回 map 坐标系的栅格、TF 位姿、激光点与单路健康。首读返回全图及内容摘要；下次请求带 ?known=<摘要> 时，相同地图只回元数据。栅格采用自上向下的灰度像素，分辨率单位是米/格。静态地图可能仅发布一次。定位超过两秒没有有效 TF 即隐藏车标，激光仅显示能在采集时刻变换到 map 的近期回波。运行入口来自容器 /proc 中识别到的厂商 ros2 launch 命令。运行入口 PID 和设备执行状态分别上报。

厂商桌面的模式切换脚本会终止容器内命令行含 ros 的进程。联调时可在树莓派宿主机的 pi 用户下使用 deploy/rosorin-observer.service 托管观察节点。将单元放入 $XDG_RUNTIME_DIR/systemd/user，在 $XDG_RUNTIME_DIR/rosorin-observer.env 设置 ROSORIN_DEVICE_ID、ROSORIN_DEVICE_TOKEN_FILE、ROSORIN_HEARTBEAT_URL，令牌文件路径相对于容器。先停止已有手工观察实例，再执行 systemctl --user daemon-reload 和 systemctl --user start rosorin-observer。宿主监督仅重启观察节点；停止联调用 systemctl --user stop rosorin-observer。该运行期配置随用户运行目录清理，不负责重建 SSH 隧道。
