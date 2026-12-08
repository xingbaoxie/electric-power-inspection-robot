"""Read-only ROSOrin telemetry for the platform bridge, with loopback RGB snapshots."""
import json
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import cv2
import rclpy
from cv_bridge import CvBridge
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image, Imu, LaserScan
from std_msgs.msg import UInt16


class Observer(Node):
    def __init__(self):
        super().__init__("rosorin_platform_observer")
        self.lock = threading.Lock()
        self.seen = {}
        self.rgb = None
        self.battery = None
        self.create_subscription(UInt16, "/ros_robot_controller/battery", self.receive_battery,
                                 qos_profile_sensor_data)
        for topic, kind in [("/odom", Odometry), ("/imu", Imu), ("/scan_raw", LaserScan),
                            ("/ascamera/camera_publisher/rgb0/image", Image)]:
            self.create_subscription(kind, topic, lambda msg, t=topic: self.receive(t, msg),
                                     qos_profile_sensor_data)

    def receive(self, topic, msg):
        with self.lock:
            self.seen[topic] = (time.monotonic(), msg.header.stamp)
            if isinstance(msg, Image):
                self.rgb = (time.monotonic(), msg)

    def receive_battery(self, msg):
        with self.lock:
            self.battery = (time.monotonic(), msg.data)

    def health(self):
        with self.lock:
            topics = {topic: {"ageMs": int((time.monotonic() - seen) * 1000),
                            "sourceStampNs": stamp.sec * 10**9 + stamp.nanosec}
                    for topic, (seen, stamp) in self.seen.items()}
            health = {"topics": topics}
            if self.battery:
                seen, millivolts = self.battery
                health["battery"] = {"millivolts": millivolts, "ageMs": int((time.monotonic() - seen) * 1000)}
            return health


def snapshot_handler(node):
    bridge = CvBridge()

    class Snapshot(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/preview.jpg":
                self.send_error(404)
                return
            with node.lock:
                frame = node.rgb
            if frame is None or time.monotonic() - frame[0] > 2:
                self.send_error(503, "RGB stream stale")
                return
            msg = frame[1]
            image = bridge.imgmsg_to_cv2(msg, "bgr8")
            ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if not ok:
                self.send_error(503, "JPEG unavailable")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(data.nbytes))
            self.send_header("X-Source-Stamp-Ns", str(msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec))
            self.end_headers()
            self.wfile.write(data.tobytes())

    return Snapshot


def main():
    robot = os.environ["ROSORIN_DEVICE_ID"]
    token = Path(os.environ["ROSORIN_DEVICE_TOKEN_FILE"]).read_text().strip()
    url = os.environ["ROSORIN_HEARTBEAT_URL"]
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    rclpy.init()
    node = Observer()
    server = HTTPServer(("127.0.0.1", int(os.getenv("ROSORIN_PREVIEW_PORT", "18086"))), snapshot_handler(node))
    stopped = threading.Event()

    def heartbeat():
        while not stopped.is_set():
            body = {"robotId": robot, "bootId": boot, "softwareVersion": "rosorin-observer/1",
                    "state": "idle", "protocolVersion": "1.0", "latestLocalEventSequence": 0,
                    "acceptCommands": False, "health": node.health(),
                    "capabilities": {"remoteImmediateStart": False, "localConfirmStart": False}}
            req = urllib.request.Request(url, json.dumps(body).encode(), headers={
                "Content-Type": "application/json", "Authorization": "Bearer " + token})
            try:
                with urllib.request.urlopen(req, timeout=2) as response:
                    if json.load(response).get("command"):
                        node.get_logger().error("Unexpected command ignored by observer")
            except (ValueError, OSError) as exc:
                node.get_logger().warning(f"Heartbeat failed: {exc}")
            stopped.wait(3)

    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        rclpy.spin(node)
    finally:
        stopped.set()
        server.shutdown()
        server.server_close()
        node.destroy_node()


if __name__ == "__main__":
    main()
