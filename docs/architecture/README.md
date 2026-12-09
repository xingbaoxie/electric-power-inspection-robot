# 车端系统架构图

本目录记录车端 Jetson 与 ROS 2 架构，依据 2026 年 7 月的 `main` 提交 `c16622e` 整理。平台服务由独立工程提供。当前版本的启动、部署与调试以[车端使用与调试手册](../../src/智能巡检平台车端使用与调试手册.md)和[平台通信协议](../protocol/robot-platform-v1.md)为准。

## 状态标记口径

| 标记 | 含义 |
|---|---|
| 已实现 | 基线版本存在可执行节点、源码或明确的本地运行链路 |
| 可选启用 | 基线版本已实现，但 Launch 默认关闭、需要额外硬件/模型/凭据或与其他模式互斥 |
| 外部系统 / 协议已定义 | 基线版本提供协议或客户端，但服务端源码不在本仓库 |
| 后续规划 | README、手册或协议明确说明尚未完成，不能作为已交付功能陈述 |

关键边界：该版本的 RTK 只发布 `/gps/*`，不参与 AMCL、Nav2 或 `map -> odom`；ZED 三维输出不作为 Nav2 二维地图；Agent 不直接调用 `/cmd_vel`、原始 Nav2 goal、删图或改路线；Spring、Robot Bridge、Web 路线编辑和正式检查点检测服务不属于本仓库内部节点。

## 架构图与接口矩阵

| 内容 | SVG | Mermaid 源文件 |
|---|---|---|
| 系统总架构 | [架构图](./01-答辩系统总架构图.svg) | [源文件](./01-答辩系统总架构图.mmd) |
| ROS 2 节点通信拓扑 | [拓扑图](./02-ROS2节点通信拓扑.svg) | [源文件](./02-ROS2节点通信拓扑.mmd) |
| AI Agent 任务闭环 | [时序图](./03-AI-Agent任务闭环时序.svg) | [源文件](./03-AI-Agent任务闭环时序.mmd) |
| 地图与路线平台闭环 | [流程图](./04-地图路线平台闭环.svg) | [源文件](./04-地图路线平台闭环.mmd) |

[通信接口矩阵](./05-通信接口矩阵.md)记录关键接口的发送方、接收方、类型、触发条件和源码位置。

## SVG 生成

Mermaid 源文件使用 UTF-8，推荐在仓库根目录执行：

```bash
npx -y @mermaid-js/mermaid-cli -i docs/architecture/01-答辩系统总架构图.mmd -o docs/architecture/01-答辩系统总架构图.svg -w 1920 -H 1080 -b transparent
npx -y @mermaid-js/mermaid-cli -i docs/architecture/02-ROS2节点通信拓扑.mmd -o docs/architecture/02-ROS2节点通信拓扑.svg -w 1920 -H 1080 -b transparent
npx -y @mermaid-js/mermaid-cli -i docs/architecture/03-AI-Agent任务闭环时序.mmd -o docs/architecture/03-AI-Agent任务闭环时序.svg -w 1920 -H 1080 -b transparent
npx -y @mermaid-js/mermaid-cli -i docs/architecture/04-地图路线平台闭环.mmd -o docs/architecture/04-地图路线平台闭环.svg -w 1920 -H 1080 -b transparent
```

若目标机器没有 `mmdc`，可以使用上述 `npx` 命令临时运行 Mermaid CLI。

## 证据定位

- 节点与默认开关：`src/ylhb_base/launch/`、`src/ylhb_llm/launch/llm.launch.py`、`src/ylhb_mobile_bridge/launch/`、`src/ylhb_perception/launch/perception.launch.py`、`src/ylhb_3d_mapping/launch/zed_spatial_mapping.launch.py`。
- Agent 约束：`src/ylhb_llm/config/robot_capabilities.yaml`、`agent_schema.py`、`agent_policy.py`、`agent_tools.py`、`inspection_agent_runtime.py`、`agent_operation_manager.py`。
- 巡逻闭环：`system_supervisor_node.py`、`patrol_executor_node.py`、`navigation*.launch.py`、Nav2 参数与行为树。
- 地图上传与部署：`map_manager.py`、`map_upload.py`、`platform_store.py`、`platform_cloud_client.py`、`platform_api.py`、`docs/protocol/robot-platform-v1.md`。
- TF：`src/ylhb_base/config/ekf.yaml`、`slam_toolbox_params.yaml`、`urdf/ylhb.urdf.xacro`。

