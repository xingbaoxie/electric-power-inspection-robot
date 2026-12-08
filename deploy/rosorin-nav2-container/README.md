# ROSOrin 导航组件容器

适用于本项目已验证的 MentorPi、ROS 2 Humble、rclcpp_components 16.0.8 和启用 PhotoAtWaypoint 的厂商配置。隔离执行器退出时采用 ROS 2 上游修复，同时在进程生命周期内保留拍照插件，供节点析构时释放回调引用。[上游修复](https://github.com/ros2/rclcpp/commit/cfdb3b7dcea4a503c0acaa304d033636beeb1dba)

在车端容器中进入本目录后编译。CMake 校验两个上游源文件的 SHA-256。离线编译可提前将对应文件放入 build/container.cpp 和 build/include/rclcpp_components/component_manager_isolated.hpp。

```sh
source /opt/ros/humble/setup.bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j2
readelf -d build/component_container_isolated | grep libphoto_at_waypoint.so
```

在导航空闲时部署。实车将产物放在 `/home/ubuntu/shared/rosorin-observer/nav2-container-cfdb3b7/component_container_isolated`。在 `/home/ubuntu/ros2_ws/src/navigation/launch/include/bringup.launch.py` 中，将导航组件容器的 executable 指向该绝对路径。原启动文件备份在上述可执行文件旁的 `bringup.launch.py.original`，回滚时将其复制回厂商启动文件路径。

静止验收时加载已有地图，核对地图栅格指纹和 map_server、amcl、bt_navigator、controller_server 的 active 状态；退出后从该次 MAP_LOAD 作业目录读取 slam.log，确认组件容器报告 process has finished cleanly，并核对作业状态回到 IDLE。
