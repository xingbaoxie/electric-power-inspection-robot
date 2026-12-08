"""Persist and supervise ROSOrin mapping jobs, including ownership of the launch group."""
import hmac
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import threading
import time
from uuid import UUID


class OperationError(Exception):
    def __init__(self, status, reason):
        self.status = status
        super().__init__(reason)


def process_key(pid):
    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    if stat[0] == "Z":
        raise ProcessLookupError(pid)
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return f"{boot}:{pid}:{stat[19]}"


class MappingOperations:
    def __init__(self, node, root, token, uploader):
        self.node = node
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.token = token
        self.uploader = uploader
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.root / "operations.sqlite", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS operations (
            id TEXT PRIMARY KEY, operator TEXT NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '', task TEXT NOT NULL DEFAULT '', updated REAL NOT NULL);
          CREATE TABLE IF NOT EXISTS session (id TEXT PRIMARY KEY, pid INTEGER, operator TEXT);
        """)
        self.db.execute("UPDATE operations SET state='FAILED',reason='INTERRUPTED' WHERE state='RUNNING'")
        self.db.commit()

    def auth(self, header):
        if not self.token or not hmac.compare_digest(header, "Bearer " + self.token):
            raise OperationError(401, "UNAUTHORIZED")

    def status(self):
        self.node.update_launches()
        launches = self.node.health()["launches"]
        owned = self.db.execute("SELECT * FROM session LIMIT 1").fetchone()
        if owned:
            try:
                if process_key(owned["pid"]) == owned["id"]:
                    return dict(sessionId=owned["id"], mode="MANAGED_MAPPING", operator=owned["operator"],
                                ready=self.ready())
            except (ProcessLookupError, FileNotFoundError):
                pass
        for launch in launches:
            if launch["mode"] == "厂商建图":
                try:
                    sid = process_key(launch["pid"])
                except (FileNotFoundError, ProcessLookupError):
                    continue
                return dict(sessionId=sid, mode="EXTERNAL_MAPPING", ready=self.ready())
        names = {name for name, _ in self.node.get_node_names_and_namespaces()}
        busy = launches or self.node.publisher_ids() or names.intersection(
            {"amcl", "bt_navigator", "controller_server", "slam_toolbox", "map_server"})
        return dict(sessionId="", mode="EXTERNAL" if busy else "IDLE", ready=False)

    def launch_command(self):
        # Refuse to start a second driver when the former launch exited only partially.
        names = {name for name, _ in self.node.get_node_names_and_namespaces()}
        drivers = names.intersection({"LD19", "ros_robot_controller", "aurora930_node", "ekf_filter_node"})
        topics = self.node.health()["topics"]
        fresh = [topics.get(t, {}).get("ageMs", 99999) <= 2000 for t in ("/scan_raw", "/odom")]
        if all(fresh) and all(self.node.count_publishers(t) == 1 for t in ("/scan_raw", "/odom")):
            return ["ros2", "launch", "/home/ubuntu/ros2_ws/src/slam/launch/include/slam_base.launch.py"]
        if drivers or any(fresh) or self.node.count_publishers("/scan_raw") or self.node.count_publishers("/odom"):
            raise OperationError(409, "BASE_PARTIALLY_ACTIVE")
        if not os.environ.get("ROSORIN_BRINGUP_PROFILE"):
            raise OperationError(409, "BASE_NOT_READY")
        return ["ros2", "launch", "slam", "slam.launch.py", "enable_save:=false"]

    def ready(self):
        live = self.node.live("")
        publishers = self.node.publisher_ids()
        with self.node.lock:
            return bool(live["revision"] and live["pose"] and len(publishers) == 1
                        and self.node.map_publishers == publishers)

    def summary(self, operator):
        with self.lock:
            state = self.status()
            row = self.db.execute("SELECT id FROM operations WHERE operator=? ORDER BY updated DESC LIMIT 1",
                                  (operator,)).fetchone()
            state["lastOperation"] = self.result(row["id"], operator) if row else None
            return state

    def result(self, op_id, operator):
        with self.lock:
            row = self.db.execute("SELECT * FROM operations WHERE id=? AND operator=?", (op_id, operator)).fetchone()
            if not row:
                raise OperationError(404, "OPERATION_NOT_FOUND")
            request = json.loads(row["body"])
            state, reason, asset = row["state"], row["reason"], ""
            if row["task"]:
                upload = self.uploader.store.map_upload(row["task"])
                if upload:
                    asset = upload.get("map_asset_id", "")
                    state = "SUCCEEDED" if asset else upload["status"]
                    reason = upload.get("last_error", "")
            return dict(opId=op_id, kind=request["kind"], state=state, reason=reason, mapAssetId=asset,
                        savedLocally=bool(row["task"] or (self.root / op_id / "saved").exists()))

    def submit(self, op_id, operator, body):
        try:
            if str(UUID(op_id)) != op_id:
                raise ValueError()
        except ValueError:
            raise OperationError(422, "INVALID_REQUEST_ID")
        if not operator or not isinstance(body, dict):
            raise OperationError(422, "INVALID_REQUEST")
        kind, params = body.get("kind"), body.get("params")
        if kind not in ("MAP_START", "MAP_STOP", "MAP_SAVE") or not isinstance(params, dict):
            raise OperationError(422, "INVALID_OPERATION")
        fields = {"MAP_START": set(), "MAP_STOP": {"sessionId"}, "MAP_SAVE": {"sessionId", "name"}}
        if set(params) != fields[kind] or not all(isinstance(v, str) for v in params.values()):
            raise OperationError(422, "INVALID_PARAMETERS")
        if kind == "MAP_SAVE" and not re.fullmatch(r"[\w-]{1,64}", params["name"], re.ASCII):
            raise OperationError(422, "INVALID_MAP_NAME")
        encoded = json.dumps(body, sort_keys=True)
        with self.lock:
            existing = self.db.execute("SELECT * FROM operations WHERE id=?", (op_id,)).fetchone()
            if existing:
                if existing["operator"] != operator or existing["body"] != encoded:
                    raise OperationError(409, "REQUEST_CONFLICT")
                if (kind == "MAP_SAVE" and existing["state"] == "FAILED" and not existing["task"]
                        and (self.root / op_id / "saved").exists()):
                    prefix = self.root / op_id / params["name"]
                    task = self.uploader.enqueue(prefix.with_suffix(".yaml"), prefix.with_suffix(".pgm"))["task_id"]
                    self.db.execute("UPDATE operations SET state='UPLOADING',task=?,reason='' WHERE id=?", (task, op_id))
                    self.db.commit()
                return self.result(op_id, operator)
            if self.db.execute("SELECT 1 FROM operations WHERE state='RUNNING'").fetchone():
                raise OperationError(409, "OPERATION_BUSY")
            state = self.status()
            if kind == "MAP_START":
                if state["mode"] != "IDLE":
                    raise OperationError(409, "MODE_IN_USE")
                self.launch_command()
            else:
                if not state["sessionId"] or state["sessionId"] != params["sessionId"]:
                    raise OperationError(409, "SESSION_CHANGED")
                if state.get("operator", operator) != operator:
                    raise OperationError(409, "OWNER_CONFLICT")
                if kind == "MAP_STOP" and state["mode"] != "MANAGED_MAPPING":
                    raise OperationError(409, "EXTERNAL_SESSION")
                if kind == "MAP_SAVE" and not state["ready"]:
                    raise OperationError(409, "MAP_NOT_READY")
            self.db.execute("INSERT INTO operations(id,operator,body,state,updated) VALUES(?,?,?,'RUNNING',?)",
                            (op_id, operator, encoded, time.time()))
            self.db.commit()
            threading.Thread(target=self.run, args=(op_id, operator, kind, params), daemon=True).start()
            return self.result(op_id, operator)

    def run(self, op_id, operator, kind, params):
        task, reason, status = "", "", "SUCCEEDED"
        try:
            folder = self.root / op_id
            folder.mkdir()
            if kind == "MAP_SAVE":
                prefix = folder / params["name"]
                subprocess.run(["ros2", "run", "nav2_map_server", "map_saver_cli", "-t", "/map",
                                "-f", str(prefix), "--mode", "trinary", "--fmt", "pgm",
                                "--free", "0.196", "--occ", "0.65"], cwd=folder, check=True, timeout=25)
                with self.lock:
                    if self.status()["sessionId"] != params["sessionId"]:
                        raise RuntimeError("SESSION_CHANGED")
                (folder / "saved").touch()
                task = self.uploader.enqueue(prefix.with_suffix(".yaml"), prefix.with_suffix(".pgm"))["task_id"]
                status = "UPLOADING"
            elif kind == "MAP_START":
                with self.lock:
                    if self.status()["mode"] != "IDLE":
                        raise RuntimeError("MODE_IN_USE")
                    command = self.launch_command()
                    launch_env = {**os.environ, "need_compile": "False"}
                    if command[2] == "slam":
                        profile = json.loads(Path(os.environ["ROSORIN_BRINGUP_PROFILE"]).read_text())
                        for key in ("MACHINE_TYPE", "LIDAR_TYPE", "DEPTH_CAMERA_TYPE", "HOST", "MASTER"):
                            launch_env[key] = profile[key]
                    started = time.time()
                    with (folder / "slam.log").open("w") as log:
                        child = subprocess.Popen(command,
                            env=launch_env, start_new_session=True,
                            stdout=log, stderr=subprocess.STDOUT)
                    thread = threading.Thread(target=child.wait, daemon=True)
                    thread.start()
                    key = process_key(child.pid)
                    self.db.execute("DELETE FROM session")
                    self.db.execute("INSERT INTO session VALUES(?,?,?)", (key, child.pid, operator))
                    self.db.commit()
                for _ in range(100):
                    if child.poll() is not None:
                        raise RuntimeError("SLAM_EXITED")
                    if self.ready() and self.node.map_stamp and self.node.map_stamp >= started:
                        break
                    time.sleep(.5)
                else:
                    raise RuntimeError("MAP_NOT_READY")
            else:
                with self.lock:
                    row = self.db.execute("SELECT * FROM session WHERE id=? AND operator=?",
                                          (params["sessionId"], operator)).fetchone()
                    if not row or process_key(row["pid"]) != row["id"] or os.getpgid(row["pid"]) != row["pid"]:
                        raise RuntimeError("OWNER_CHANGED")
                    os.killpg(row["pid"], signal.SIGINT)
                for _ in range(40):
                    try:
                        os.killpg(row["pid"], 0)
                    except ProcessLookupError:
                        break
                    time.sleep(.25)
                else:
                    raise RuntimeError("STOP_NOT_CONFIRMED")
        except Exception as exc:
            status, reason = "FAILED", str(exc)[:240]
        with self.lock:
            self.db.execute("UPDATE operations SET state=?,reason=?,task=?,updated=? WHERE id=?",
                            (status, reason, task, time.time(), op_id))
            self.db.commit()
