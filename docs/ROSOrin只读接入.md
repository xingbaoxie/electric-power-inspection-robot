# ROSOrin 遥测、建图与受管巡检

## 只读遥测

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

## 心跳超时检查

先核对设备实际 IP、SSH 目标及端口，确认转发仍指向同一台设备。随后检查宿主机的 `rosorin-observer` 运行状态、车端心跳地址、令牌文件权限及 TLS 信任。能 ping 通只说明 IP 可达；平台上线以收到新心跳为准。

## 可选建图作业

通过 ROSORIN_OPERATIONS_TOKEN_FILE 显式启用操作接口。缺省继续提供只读遥测。令牌为独立随机值，只在管理端 Spring 和车端适配器配置。业务心跳仍保持 acceptCommands=false。

在 observer.py 同目录安装 scripts/rosorin_mapping.py，并让 Python 可导入 ylhb_mobile_bridge.platform_store、patrol_route_store 和 map_upload。ROSORIN_MAPPING_DIR 指向共享卷中的独立持久目录。每次保存按请求 UUID 建目录，SQLite 保存请求内容、操作员、执行状态及上传任务。YLHB_CLOUD_BASE_URL 与 YLHB_CLOUD_CA_FILE 指向支持设备上传的 HTTPS Robot Bridge。车端重用原设备身份；平台证书必须覆盖请求地址。

在只有一组现成驱动且里程和扫描新鲜时，平台启动的建图仅拉起 SLAM。缺少全部驱动时，只有当 ROSORIN_BRINGUP_PROFILE 指向已核对的本机配置 JSON 才允许从干净状态启动厂商整套建图。文件包含 MACHINE_TYPE、LIDAR_TYPE、DEPTH_CAMERA_TYPE、HOST 和 MASTER。部分驱动存活时先核实归属。厂商已开建图可从网页保存地图，上传校验通过后可用于规划，结束权留给原入口；网页受管会话以启动进程、系统启动 ID、进程启动时刻和操作员校验归属。MAP_STOP 只向已核对的受管进程组发 SIGINT。

## 加载已暂存的导航地图

运维先将已确认可用的地图暂存在 ROSORIN_MAPPING_DIR 同级的 navigation/<assetId>/ 目录，保留同名 YAML、PGM。navigation/selected.json 指定 assetId、name（文件名前缀）、yamlSha256、pgmSha256 和 gridSha256。gridSha256 的输入依次为小端格式的宽、高（uint32）、分辨率（float32）、原点 x、y、yaw（float64）和 ROS 顺序的 int8 占据数据。当前版本一次提供一张预置地图。

现场在「建图管理 → 现场建图」点击「加载地图并启动导航」。MAP_LOAD 校验两份文件，确认底盘驱动可由厂商入口完整启动后，将地图绝对路径传给 navigation.launch.py。页面显示「导航地图已核验」需要 map_server 进入 active 且实际 /map 与预期栅格摘要相同。定位另看 AMCL 估计及 TF，导航执行节点另看生命周期。NAV_STOP 以当前操作员和 sessionId 核对启动归属后结束会话。

在当前无命名空间的 ROSOrin 麦轮车上，如果开机后已经有唯一且持续更新的雷达、里程计和 IMU，MAP_LOAD 复用厂商底盘，直接启动 navigation/launch/include/bringup.launch.py，传入相同的导航参数文件和地图 YAML。退出这个会话只结束平台启动的导航进程组。冷启动仍可拉起完整厂商导航。

## 现场设置初始位姿

在「现场建图」加载地图，等待地图核验通过、AMCL 激活。保持小车静止，在自由区域从车身实际位置沿车头方向拖动，核对预览后点「确认初始位姿」。SET_INITIAL_POSE 作业使用当前 sessionId、栅格 revision 和 map 坐标 x、y（米）、yaw（弧度）。车端检查会话归属、地图内容、自由栅格、活动目标和最近里程计，调用 Humble 的 /set_initial_pose 服务。页面回执表示服务已返回且收到时间戳晚于请求的新 /amcl_pose。定位精度需要现场对照车头、墙线和激光回波。若服务或更新超时，先查看当前车标再决定是否重新选点。

## 临时单点导航的联调状态

单点作业沿用现有 /operations 接口。NAV_GOAL 传入 sessionId、revision、x、y、yaw，以及最近一次作业摘要返回的 goalWindow。车端按本机单调时钟校验 10 秒请求窗口。UUID 同时标识作业和 ROS action 目标，同一请求重试只读取原作业。NAV_CANCEL 使用新的请求 UUID，参数为 sessionId、goalId；车端核对操作者和原目标后只取消对应 UUID。查询取消作业时返回原目标的最新状态。刷新页面重新读取作业摘要。

适配器默认关闭单点派发。配置 ROSORIN_SINGLE_GOAL_LINK_TIMEOUT_SEC 表示启用该功能并指定平台心跳成功响应最长间隔（秒）。平台 Bridge 心跳成功会更新时间，单独关闭浏览器不会触发链路失联。超过时限后车端按原 UUID 请求取消，直至 Nav2 返回目标终态。软件使用终态后至少 0.5 秒连续新鲜低速里程样本辅助判断静止，五秒内无法观察则上报停车待确认。ROS 进程重新启动时尝试按原 UUID 取消及查询遗留作业，未知结果需要现场核对。控制程序完全停机期间仍依赖底盘独立的失效停车机制。

此次现场配置的底盘直接订阅 /cmd_vel、/controller/cmd_vel 和 /app/cmd_vel。当前单人现场试走由一名操作员使用网页，手柄及厂商应用不同时操作。多入口统一仲裁和手柄优先接管列入后续改造，独立记录无速度输入、平台掉线及车端进程退出时的车辆响应。试车时记录目标、Nav2 终态、速度、里程及现场实际停车。在部署运行目录中，rosorin_single_goal.py 与 rosorin_mapping.py 应放在同一目录。

### 单独接收已发布的路线包

在已安装 ylhb_mobile_bridge 的 Python 环境运行下列命令。设置 YLHB_CLOUD_BASE_URL 为设备侧 HTTPS Bridge 地址，YLHB_CLOUD_CA_FILE 为签发其证书的 CA 文件，ROSORIN_DEVICE_ID 为设备标识。凭据通过 ROSORIN_DEVICE_TOKEN_FILE 或 YLHB_CLOUD_ROBOT_TOKEN 提供。

```sh
python3 scripts/rosorin_stage_deployment.py "$deployment_id" --store "$deployment_store"
```

「发起部署」使 Bridge 准备好文件。小车收到绑定该部署的 START 时按需下载，也可以用以上命令先只接收文件。冻结的路线、地图 YAML、PGM 和清单按部署 ID 写入独立目录，相同部署重复接收会复用已有文件。加载导航地图和启动巡检由独立操作触发。

### 正式任务适配器与地图准备

将 rosorin_patrol.py、rosorin_stage_map.py、rosorin_single_goal.py 和 rosorin_mapping.py 与容器内的 observer.py 放在同一目录，同时更新本仓库的 ylhb_mobile_bridge Python 包。地图转换使用 Pillow 和 PyYAML。先用只读配置检查依赖、证书、持久目录和单点导航，再单独启用正式任务。本文配置路径均为容器内可见路径。

- 建图管理的「暂存所选版本」操作按地图资产 ID 从设备 HTTPS 接口下载 YAML、PGM，核对两个文件摘要后更新 selected.json；加载导航由单独按钮触发。当前支持 8 位灰度 trinary PGM。
- systemd 用户单元读取 ~/.config/rosorin/observer.env 和临时运行目录中的同名配置，后者覆盖同名参数。部署时保留已验证的设备令牌、作业令牌、心跳地址、容器共享目录、TLS CA、bringup 配置与单点失联超时；用 systemctl --user daemon-reload 重读已安装的单元。
- 正式任务需要 ROSORIN_PATROL_ENABLED=true、YLHB_CLOUD_ENABLED=true、ROSORIN_PATROL_STORE 指向持久共享目录，以及平台允许该设备接收命令。启用后，正式客户端接替只读心跳。部署索引、命令、事件、进度与照片补传都使用该目录；单独预下载时也指定相同目录。配置 YLHB_INSPECTION_IMAGE_UPLOAD_ENABLED=true 后才接收带拍照点的路线。未设置照片磁盘余量时保留 128 MiB。
- 当前支持平台远程启动。带禁行区的路线须先按下节绑定相同部署；自带日程的路线仍会被拒绝。执行前验证导航会话、已加载栅格和冻结路线摘要；同时只能有一个活动导航任务。收到控制或失联时等待当前目标终态和停稳证据。进程重启对账原目标；停车状态未知时保留该作业供处理。

### 按冻结部署加载禁行区

在「路线规划 → 发布部署」中找到已就绪的部署，点「准备导航」进入建图管理，核对机器人、地图和部署。先暂存地图，再点「加载地图并启动导航」。进入页面或暂存文件均不会派发目标。切换路线版本时先退出当前导航会话，再以新部署加载。普通无禁区路线仍可按原方式只加载地图。

车端安装时将 rosorin_keepout.py、rosorin_keepout.launch.py、generate_keepout_mask.py 放入 observer.py 同目录，并同步更新 rosorin_mapping.py、rosorin_patrol.py、rosorin_single_goal.py、rosorin_observer.py 和 Python 包。沿用厂商 Nav2 环境，依赖 nav2_costmap_2d、nav2_map_server、nav2_lifecycle_manager。每次加载在本次 MAP_LOAD 的作业目录生成独立配置，读取厂家主参数和局部 TEB 参数并保留其余插件、底盘尺寸和运动参数。厂商启动脚本结构变化、非麦克纳姆配置或地图原点有旋转时，本适配器会报错。

导航地图就绪后可先定位。带区路线的目标还需确认会话绑定同一部署、同一地图，实际掩膜的格网和摘要匹配，两个 mask 服务均 active，全局、局部 costmap 已订阅会话专属信息与掩膜，并且全局代价图中禁行栅格已出现致命代价。目标执行中丢失过滤器连接或生命周期就绪状态会请求取消当前 UUID。工作台展示绑定部署和过滤器就绪状态。初始化位姿、取消目标和退出导航仍可独立操作。

W09 现场先静态回读配置。在 MentorPi 中加载厂商 ROS 环境后运行以下只读命令，分别记录地图版本、全局和局部过滤器、车体外廓与话题订阅者。

```sh
ros2 param get /global_costmap/global_costmap filters
ros2 param get /local_costmap/local_costmap filters
ros2 param get /global_costmap/global_costmap rosorin_keepout.filter_info_topic
ros2 param get /local_costmap/local_costmap rosorin_keepout.filter_info_topic
ros2 lifecycle get /rosorin_mask_server
ros2 lifecycle get /rosorin_filter_info
ros2 topic list | grep rosorin_keepout
ros2 topic echo /local_costmap/published_footprint --once
```

两个 costmap 必须指向同一会话话题。现场用实际返回的话题做 `ros2 topic info -v`，在 RViz 同时叠加掩膜、两层代价图、footprint 和 /plan；先做已知尺寸和静态边界对照，再由现场人员验证避让与重规划。记录车身外缘到禁区的最小距离。按车体中心规划时，掩膜计入厂商两层 costmap 已配置的外接半径、footprint padding、路线边界余量及半个栅格对角线。配置值仍需与实测车体和安全净距比对。
