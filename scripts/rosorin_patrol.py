"""ROSOrin route execution over the same persistent single-goal operations as the web UI."""
import hashlib
import json
import threading
import time
from pathlib import Path
from uuid import uuid4

from ylhb_mobile_bridge.platform_store import PlatformStoreError


class RosorinPatrol:
    supports_local_confirm = False
    reject_recovered_motion = True

    def __init__(self, operations, store, images, robot, boot, capture):
        self.ops, self.store, self.images = operations, store, images
        self.robot, self.boot, self.capture = robot, boot, capture
        self.state = json.loads(store.cloud_state("rosorin_patrol", "{}"))
        self.ops.patrol_active = bool(self.state)
        self.recovering = bool(self.state)
        self.stop = threading.Event()

    def owns_pending_command(self, command_id):
        with self.ops.lock:
            return (self.state.get("control") or {}).get("commandId") == command_id

    def heartbeat_received(self):
        self.ops.single_goal.heartbeat()

    def cloud_status_snapshot(self):
        self.ops.node.update_launches()
        with self.ops.lock:
            start = self.state.get("start", {})
            health = {**self.ops.node.health(), "inspectionImages": self.images.status()}
            if self.state:
                health["patrol"] = {k: self.state.get(k) for k in ("index", "cycle", "goal", "phase", "error")}
            return {"state": self.state.get("mode", "idle"), "health": health,
                    "platformContext": {"active_execution_id": start.get("executionId"),
                                        "active_deployment_id": start.get("deploymentId")}}

    def save(self, state, event=None, cmd=None, receipt=None, **details):
        message = None
        if event:
            source = cmd or self.state["start"]
            if "payload" in details:
                details["payload"]["cycle"] = (state or self.state).get("cycle", 1)
            message = dict(schema_version="1.0", robot_id=self.robot, boot_id=self.boot,
                           event=event, request_id=source["requestId"], command_id=source["commandId"],
                           execution_id=source["executionId"], deployment_id=source["deploymentId"], **details)
        self.store.save_patrol_step(state, message, (cmd["commandId"], receipt) if receipt else None)
        self.state = state
        self.ops.patrol_active = bool(state)

    def check_map(self, deployment):
        mode = self.ops.status()
        asset = self.ops.navigation_asset(verify=True)
        manifest = deployment["manifest"]
        if (not mode.get("ready") or mode["mode"] != "MANAGED_NAVIGATION" or not asset
                or asset["assetId"] != manifest["mapAssetId"] or asset["pgmSha256"] != manifest["mapImageSha256"]):
            raise PlatformStoreError("MAP_MISMATCH", "loaded navigation map does not match deployed revision", 409)
        binding = mode.get("keepout")
        if binding and (binding["routeSha"] != manifest["routeContentSha256"]
                        or binding["deploymentId"] != manifest["deploymentId"]):
            raise PlatformStoreError("KEEPOUT_VERSION_MISMATCH", "reload navigation for this deployment", 409)
        return mode

    def enqueue_cloud_command(self, cmd):
        with self.ops.lock:
            kind = cmd["type"]
            state = self.state
            if kind == "START":
                if state or self.ops.goal_cancellations or self.ops.db.execute(
                        "SELECT 1 FROM operations WHERE state IN ('RUNNING','UNCONFIRMED') LIMIT 1").fetchone():
                    raise PlatformStoreError("ROBOT_BUSY", "an operation still owns navigation", 409)
                deployment = self.store.deployment(cmd["deploymentId"])
                mode = self.check_map(deployment)
                raw = Path(deployment["routePath"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != deployment["manifest"]["routeContentSha256"]:
                    raise PlatformStoreError("ROUTE_CHANGED", "installed route checksum mismatch")
                doc = json.loads(raw)
                route = next((r for r in doc["routes"] if r["id"] == cmd["executorRouteId"]), None)
                if not route or doc.get("schedules"):
                    raise PlatformStoreError("UNSUPPORTED_ROUTE", "route missing or requires schedules")
                if any(z["enabled"] for z in doc.get("keepout_zones", [])) and not mode.get("keepout"):
                    raise PlatformStoreError("KEEPOUT_NOT_LOADED", "load navigation with this deployment", 409)
                targets = {p["id"]: p for p in doc["targets"]}
                points = [targets[i] for i in route["target_ids"]]
                if not points or (any(t.get("capture_photo") for t in points) and
                                  (not cmd.get("taskId") or not self.images.capture_allowed())):
                    raise PlatformStoreError("ACTION_UNAVAILABLE", "no checkpoints or photo capture unavailable")
                state = dict(start=cmd, mode="running", phase="next", index=0, cycle=1,
                             session=mode["sessionId"], owner=mode["operator"], route=route,
                             points=points, home=doc["start_pose"], retries=0)
                self.ops.validate_goal(mode, self.goal_params(state, points[0]))
                self.save(state, "route_started", cmd, "APPLIED")
                return
            if state.get("control") and cmd["commandId"] == state["control"]["commandId"]:
                return
            if not state or cmd["executionId"] != state["start"]["executionId"] or cmd["deploymentId"] != state["start"]["deploymentId"]:
                raise PlatformStoreError("EXECUTION_CONFLICT", "execution or deployment changed", 409)
            allowed = {"PAUSE": ("running",), "TAKEOVER": ("running", "paused"), "CANCEL": ("running", "paused", "manual_takeover"),
                       "RESUME": ("paused", "manual_takeover")}
            if kind not in allowed or state["mode"] not in allowed[kind] or state.get("control"):
                raise PlatformStoreError("CONTROL_CONFLICT", "control incompatible with current execution", 409)
            if kind == "RESUME":
                mode = self.check_map(self.store.deployment(cmd["deploymentId"]))
                if mode["sessionId"] != state["session"] or not self.ops.single_goal.link_ok():
                    raise PlatformStoreError("SESSION_CHANGED", "navigation session or link changed", 409)
            self.save({**state, "control": cmd}, "command_accepted", cmd, "DISPATCHED")

    def goal_params(self, state, point):
        return {**point["pose"], "sessionId": state["session"], "revision": self.ops.node.map_revision,
                "goalWindow": str(time.monotonic_ns())}

    def cancel_goal(self, state):
        pending = self.ops.goal_cancellations.get(state.get("goal"))
        if pending:
            pending.set()

    def interrupt(self, reason, capture_failed=False):
        state = self.state
        if state.get("control"):
            self.save({**state, "control": None}, "command_failed", state["control"], "FAILED", error_message=reason)
        self.save({**self.state, "mode": "paused", "error": reason}, "route_interrupted",
                  payload={"reason": reason, "target_index": state["index"], "capture_failed": capture_failed}, error_message=reason)

    def tick(self):
        with self.ops.lock:
            state = self.state
            if not state:
                self.recovering = False
                return
            goal = state.get("goal")
            control = state.get("control")
            expired = goal and time.monotonic() > state["deadline"]
            lost = not self.ops.single_goal.link_ok()
            if goal:
                result = self.ops.result(goal, state["owner"])
                if result["state"] == "UNCONFIRMED":
                    self.cancel_goal(state)
                    if state.get("error") != "STOP_UNCONFIRMED" or control:
                        self.interrupt("STOP_UNCONFIRMED")
                    return
                if result["state"] == "RUNNING":
                    if control or expired or lost or self.recovering:
                        self.cancel_goal(state)
                    return
                reached = result["state"] == "SUCCEEDED"
                state = {**state, "goal": None}
                if reached:
                    state.update(phase="arrived", reachedAt=time.time(), readyAt=time.monotonic(),
                                 stoppedStamp=self.ops.node.get_clock().now().nanoseconds)
                    if state["index"] < len(state["points"]):
                        point = state["points"][state["index"]]
                        self.save(state, "target_reached", payload={"target_id": point["id"], "target_index": state["index"]})
                    else:
                        self.save(state)
                else:
                    self.save({**state, "phase": "next"})
                    if result["reason"] == "KEEPOUT_FILTER_LOST":
                        self.interrupt("KEEPOUT_FILTER_LOST")
                        return
                    if not (control or lost or self.recovering or result["reason"] == "PLATFORM_LINK_LOST"):
                        self.goal_failed("GOAL_TIMEOUT" if expired else result["reason"] or "GOAL_FAILED")
                        return
                    if result["reason"] == "PLATFORM_LINK_LOST" and not control:
                        self.recovering = False
                        self.interrupt("PLATFORM_LINK_LOST")
                        return
            state = self.state
            if self.recovering or (lost and state["mode"] == "running" and not control):
                self.recovering = False
                if state["mode"] == "running" or control:
                    self.interrupt("RESTART_OR_LINK_LOSS")
                return
            if control:
                kind = control["type"]
                statuses = {"PAUSE": ("paused", "route_paused"), "TAKEOVER": ("manual_takeover", "manual_takeover"),
                            "RESUME": ("running", "route_resumed"), "CANCEL": ("idle", "route_canceled")}
                mode, event = statuses[kind]
                if kind == "RESUME":
                    current = self.check_map(self.store.deployment(control["deploymentId"]))
                    if lost or current["sessionId"] != state["session"]:
                        self.interrupt("SESSION_OR_LINK_CHANGED")
                        return
                if kind == "RESUME" and state["phase"] in ("arrived", "wait_cycle"):
                    state = {**state, "readyAt": time.monotonic(), "reachedAt": time.time()}
                self.save({**state, "mode": mode, "control": None, "error": ""} if kind != "CANCEL" else {},
                          event, control, "APPLIED")
                return
            if state["mode"] != "running":
                return
            index, points, route = state["index"], state["points"], state["route"]
            home = index == len(points)
            point = state["home"] if home else points[index]
            if state["phase"] == "wait_cycle":
                if time.monotonic() >= state["readyAt"]:
                    self.save({**state, "phase": "next", "index": 0, "cycle": state["cycle"] + 1})
                return
            if state["phase"] == "next" and (not home or route.get("return_to_start") or state.get("failure")):
                self.check_map(self.store.deployment(state["start"]["deploymentId"]))
                op = str(uuid4())
                params = self.goal_params(state, point)
                # Persist intent first. A restart reconciles the UUID and never resends blindly.
                self.save({**state, "goal": op, "deadline": time.monotonic() + route.get("goal_timeout_sec", 120)})
                try:
                    self.ops.submit(op, state["owner"], {"kind": "NAV_GOAL", "params": params}, patrol=True)
                except Exception:
                    self.save({**self.state, "goal": None})
                    raise
                return
            if not home:
                if time.monotonic() - state["readyAt"] < point.get("task_duration_sec", 0):
                    return
                evidence = {}
                if point.get("capture_photo"):
                    try:
                        evidence = self.capture(state, point, self.images)
                    except Exception as exc:
                        self.interrupt(str(exc)[:240], capture_failed=True)
                        return
                    if evidence is None:
                        if time.time() - state["reachedAt"] > point.get("task_duration_sec", 0) + 8:
                            self.interrupt("NEW_STATIONARY_FRAME_TIMEOUT", capture_failed=True)
                        return
                self.save({**state, "index": index + 1, "phase": "next", "retries": 0},
                          "target_task_finished", payload={"target_id": point["id"], "target_index": index, **evidence})
                if index + 1 < len(points) or route.get("return_to_start"):
                    return
            if state.get("failure"):
                self.save({}, "route_failed", error_message=state["failure"])
                return
            loop = route.get("loop", {})
            if loop.get("enabled") and (not loop.get("max_cycles") or state["cycle"] < loop["max_cycles"]):
                self.save({**self.state, "phase": "wait_cycle", "readyAt": time.monotonic() + loop.get("wait_sec", 0)})
            else:
                self.save({}, "route_finished")

    def goal_failed(self, reason):
        state = self.state
        if state["index"] < len(state["points"]):
            if state["retries"] < state["route"].get("max_retries_per_checkpoint", 0):
                self.save({**state, "retries": state["retries"] + 1})
                return
            if state["route"].get("failure_policy") == "abort_and_return_home":
                self.save({**state, "index": len(state["points"]), "failure": reason})
                return
        point = state["points"][state["index"]]["id"] if state["index"] < len(state["points"]) else "return_to_start"
        self.save({}, "route_failed", error_message=reason, payload={"target_id": point, "target_index": state["index"]})

    def run(self):
        while not self.stop.wait(0.1):
            try:
                self.tick()
            except Exception as exc:
                with self.ops.lock:
                    if self.state:
                        # A goal still in flight must settle before any resume or new dispatch.
                        if self.state.get("goal"):
                            self.cancel_goal(self.state)
                            if getattr(exc, "status", None) != 404:
                                continue
                            self.save({**self.state, "goal": None})
                        self.interrupt(str(exc)[:240])
