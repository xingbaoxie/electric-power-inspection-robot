cmake_minimum_required(VERSION 3.18)
project(rosorin_isolated_container LANGUAGES CXX)

find_package(ament_cmake REQUIRED)
find_package(rclcpp_components REQUIRED)
find_library(PHOTO_PLUGIN photo_at_waypoint HINTS "/opt/ros/humble/lib" REQUIRED)

# Build against the robot's Humble ABI, with only the upstream shutdown fix.
set(src_url "https://raw.githubusercontent.com/ros2/rclcpp")
file(DOWNLOAD "${src_url}/16.0.8/rclcpp_components/src/component_container_isolated.cpp"
  "${CMAKE_CURRENT_BINARY_DIR}/container.cpp"
  EXPECTED_HASH SHA256=0c85b2a5178cd3019f837a297a5cfe817987e230e6eb31c587e4d9a6b6e57e09 TLS_VERIFY ON)
file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/include/rclcpp_components")
file(DOWNLOAD "${src_url}/cfdb3b7dcea4a503c0acaa304d033636beeb1dba/rclcpp_components/include/rclcpp_components/component_manager_isolated.hpp"
  "${CMAKE_CURRENT_BINARY_DIR}/include/rclcpp_components/component_manager_isolated.hpp"
  EXPECTED_HASH SHA256=9f09268d11a70984a3b79e05c073509a788a6f888786d46664c71ec3779f755c TLS_VERIFY ON)

add_executable(component_container_isolated "${CMAKE_CURRENT_BINARY_DIR}/container.cpp")
target_include_directories(component_container_isolated BEFORE PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/include")
ament_target_dependencies(component_container_isolated rclcpp_components)
# NodeBase destroys weak callback references after the waypoint task plugin is released.
target_link_libraries(component_container_isolated "-Wl,--no-as-needed" "${PHOTO_PLUGIN}" "-Wl,--as-needed")
