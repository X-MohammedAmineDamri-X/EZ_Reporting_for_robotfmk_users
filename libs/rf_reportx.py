"""
RFReportX – Library dyal reporting & observability l Robot Framework
================================================================
"""
from __future__ import annotations

import os
import io
import re
import json
import time
import uuid
import math
import gzip
import shutil
import queue
import psutil  # type: ignore
import socket
import getpass
import platform
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

try:
    import requests  # type: ignore
except Exception:  # ila makaynch requests
    requests = None  # type: ignore

from robot.api import logger
from robot.libraries.BuiltIn import BuiltIn


# -----------------------------
# Helpers (fonctions mosa3da)
# -----------------------------

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _read_file_safely(path: str, max_bytes: int = 2_000_000) -> Optional[str]:
    try:
        with open(path, "rb") as f:
            data = f.read(max_bytes)
        try:
            return data.decode("utf-8", errors="replace")
        except Exception:
            # ila kan fichier binaire, n3tih preview b hex
            return data[:4096].hex()
    except Exception:
        return None


def _to_number(x: Any) -> Optional[float]:
    try:
        return float(x)
    except Exception:
        return None


# -----------------------------
# Library principal
# -----------------------------
class RFReportX:
    """Library dyal Robot Framework bach ndiro reporting w observability"""

    ROBOT_LIBRARY_SCOPE = "GLOBAL"
    ROBOT_LISTENER_API_VERSION = 3

    def __init__(
        self,
        output_dir: str = "reportx",
        run_id: Optional[str] = None,
        slack_webhook: Optional[str] = None,
        teams_webhook: Optional[str] = None,
        elastic_url: Optional[str] = None,
        loki_url: Optional[str] = None,
        compress: bool = True,
    ) -> None:
        self.output_dir = output_dir
        self.run_id = run_id or str(uuid.uuid4())
        self.slack_webhook = slack_webhook
        self.teams_webhook = teams_webhook
        self.elastic_url = elastic_url
        self.loki_url = loki_url
        self.compress = compress

        self.ROBOT_LIBRARY_LISTENER = self  # hna kanregisteriw listener

        # data dyal run
        self._run: Dict[str, Any] = {
            "run_id": self.run_id,
            "started": _now_iso(),
            "hostname": socket.gethostname(),
            "user": getpass.getuser(),
            "platform": {
                "system": platform.system(),
                "release": platform.release(),
                "version": platform.version(),
                "python": platform.python_version(),
                "machine": platform.machine(),
            },
            "env": {},
            "project": None,
            "build": {},
            "suites": [],
            "stats": {},
            "attachments": [],
        }
        self._suite_stack: List[Dict[str, Any]] = []
        self._current_test: Optional[Dict[str, Any]] = None
        self._history_path = os.path.join(self.output_dir, "history")
        _ensure_dir(self._history_path)

    # -------------------------
    # Listener hooks (events dyal Robot)
    # -------------------------
    def start_suite(self, data, result):  # robot ki start suite
        suite_doc = {
            "name": data.name,
            "longname": data.longname,
            "starttime": _now_iso(),
            "metadata": dict(data.metadata or {}),
            "tests": [],
            "suites": [],
            "status": None,
            "elapsed": None,
        }
        self._suite_stack.append(suite_doc)

    def end_suite(self, data, result):  # robot ki-sali suite
        suite_doc = self._suite_stack.pop()
        suite_doc["status"] = result.status
        suite_doc["elapsed"] = result.elapsedtime / 1000.0 if result.elapsedtime else None
        if self._suite_stack:
            self._suite_stack[-1]["suites"].append(suite_doc)
        else:
            self._run["suites"].append(suite_doc)

    def start_test(self, data, result):  # robot ki start test
        test_doc = {
            "name": data.name,
            "longname": data.longname,
            "starttime": _now_iso(),
            "tags": list(getattr(data, "tags", []) or []),
            "doc": data.doc,
            "keywords": [],
            "attachments": [],
        }
        self._current_test = test_doc

    def end_test(self, data, result):  # robot ki-sali test
        if not self._suite_stack:
            return
        test_doc = self._current_test or {}
        test_doc.update(
            {
                "status": result.status,
                "message": result.message,
                "elapsed": result.elapsedtime / 1000.0 if result.elapsedtime else None,
                "endtime": _now_iso(),
            }
        )
        self._suite_stack[-1]["tests"].append(test_doc)
        self._current_test = None

    def log_message(self, message):  # log dyal robot
        # ila kan level WARN/ERROR/FAIL n7tto f context dyal test
        if self._current_test is not None and getattr(message, "level", "INFO") in ("WARN", "ERROR", "FAIL"):
            self._current_test.setdefault("logs", []).append(
                {
                    "timestamp": _now_iso(),
                    "level": message.level,
                    "message": message.message,
                }
            )

    def close(self):  # mlli run kay-sali
        self._run["finished"] = _now_iso()
        self._finalize_stats()
        try:
            self._write_history_entry()  # n7afdo run f history
        except Exception as e:
            logger.warn(f"RFReportX: ma9drtch nkteb history: {e}")

    # -------------------------
    # Keywords public
    # -------------------------
    def initialize_reportx(self, env: str = "", project: str = "", **build) -> None:
        # initialisation dyal meta-data dyal run
        if env:
            self._run["env"] = {"name": env}
        if project:
            self._run["project"] = project
        if build:
            self._run["build"].update(build)
        logger.info(f"RFReportX initialized: env={env!r} project={project!r}")

    def set_build_info(self, **info) -> None:
        # zid info 3la build
        self._run["build"].update(info)

    def add_tag_to_current_test(self, tag: str) -> None:
        # zid tag f test li howa kay tsna3 daba
        if self._current_test is not None:
            self._current_test.setdefault("tags", []).append(tag)
            logger.info(f"RFReportX: zidna tag {tag!r} f current test")

    # ---- Attachments ----
    def attach_text(self, key: str, value: str) -> None:
        # attachi text l test wala l run
        att = {"type": "text", "key": key, "value": value, "timestamp": _now_iso()}
        self._attach(att)

    def attach_file(self, path: str, key: Optional[str] = None, inline_preview: bool = True) -> None:
        # attachi fichier mn disk (kat9ra contenu)
        content = _read_file_safely(path)
        att = {
            "type": "file",
            "key": key or os.path.basename(path),
            "path": os.path.abspath(path),
            "content": content,
            "timestamp": _now_iso(),
            "inline": inline_preview,
        }
        self._attach(att)

    def attach_system_info(self) -> None:
        # attachi info dyal system (cpu, mem, env)
        info = {
            "platform": self._run.get("platform", {}),
            "hostname": self._run.get("hostname"),
            "user": self._run.get("user"),
            "env": dict(os.environ),
            "resources": {
                "cpu_percent": psutil.cpu_percent(interval=0.1) if hasattr(psutil, "cpu_percent") else None,
                "virtual_memory": dict(psutil.virtual_memory()._asdict()) if hasattr(psutil, "virtual_memory") else None,
                "disk_usage": dict(psutil.disk_usage("/")._asdict()) if hasattr(psutil, "disk_usage") else None,
            },
            "timestamp": _now_iso(),
        }
        self.attach_text("system_info", json.dumps(info, indent=2))

    def capture_full_failure_context(self) -> None:
        # ila test faila, jma3 screenshots + console logs + robot logs
        self._try_keyword("Capture Page Screenshot")  # Selenium
        self._try_keyword("Take Screenshot")  # Browser
        try:
            sl = BuiltIn().get_library_instance("SeleniumLibrary")
            if sl:
                driver = sl.driver
                try:
                    logs = driver.get_log("browser")
                    txt = "\n".join([f"[{l.get('level')}] {l.get('message')}" for l in logs[-200:]])
                    self.attach_text("browser_console", txt)
                except Exception as e:
                    logger.info(f"RFReportX: makaynch browser console: {e}")
        except Exception:
            pass

        if self._current_test and self._current_test.get("logs"):
            lines = [
                f"{x['timestamp']} {x['level']}: {x['message']}"
                for x in self._current_test["logs"][-50:]
            ]
            self.attach_text("recent_robot_logs", "\n".join(lines))

    # ---- Export ----
    def export_results_json(self, filename: str = "run.json", also_history: bool = True) -> str:
        # nktbo results f JSON file
        self._run.setdefault("finished", _now_iso())
        self._finalize_stats()

        _ensure_dir(self.output_dir)
        out_path = os.path.abspath(os.path.join(self.output_dir, filename))
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(self._run, f, indent=2)
        logger.info(f"RFReportX: ktebna JSON results f {out_path}")

        if also_history:
            try:
                self._write_history_entry()  # zid f history
            except Exception as e:
                logger.warn(f"RFReportX: ma9drtch nkteb history: {e}")

        return out_path

    # ---- Notifications Slack/Teams ----
    def notify_slack(self, message: Optional[str] = None, channel: Optional[str] = None) -> None:
        # send message l Slack webhook
        url = self.slack_webhook or os.getenv("REPORTX_SLACK_WEBHOOK")
        if not url:
            logger.warn("RFReportX: Slack webhook makaynch")
            return
        if requests is None:
            logger.warn("RFReportX: requests makaynch")
            return

        summary = self._summarize_run()
        payload = {"text": message or summary}
        if channel:
            payload["channel"] = channel
        try:
            resp = requests.post(url, json=payload, timeout=10)
            logger.info(f"RFReportX: Slack notify status {resp.status_code}")
        except Exception as e:
            logger.warn(f"RFReportX: Slack notify failed: {e}")

    # ---- Helpers internes ----
    def _attach(self, attachment: Dict[str, Any]) -> None:
        # n7tto attachment f test wla f run
        if self._current_test is not None:
            self._current_test.setdefault("attachments", []).append(attachment)
        else:
            self._run.setdefault("attachments", []).append(attachment)

    def _try_keyword(self, name: str) -> None:
        # njarbo keyword dyal Robot ila kayn
        try:
            status, _ = BuiltIn().run_keyword_and_ignore_error(name)
            logger.info(f"RFReportX: jarbna '{name}' -> {status}")
        except Exception as e:
            logger.info(f"RFReportX: keyword '{name}' makaynch: {e}")

    def _finalize_stats(self) -> None:
        # n7sb stats dyal run (pass/fail)
        passes = fails = 0
        total = 0
        durations = []
        for suite in self._run.get("suites", []):
            for test in suite.get("tests", []):
                total += 1
                if test.get("status") == "PASS":
                    passes += 1
                elif test.get("status") == "FAIL":
                    fails += 1
                if _to_number(test.get("elapsed")):
                    durations.append(float(test["elapsed"]))
        self._run["stats"] = {
            "total": total,
            "pass": passes,
            "fail": fails,
            "pass_rate": round(passes / total, 4) if total else None,
            "avg_duration": round(sum(durations) / len(durations), 3) if durations else None,
            "p95_duration": self._p95(durations) if durations else None,
        }

    def _p95(self, values: List[float]) -> float:
        # n7sb 95 percentile
        if not values:
            return 0.0
        vs = sorted(values)
        idx = int(math.ceil(0.95 * len(vs))) - 1
        return round(vs[max(0, idx)], 3)

    def _write_history_entry(self) -> None:
        # nktbo line f history JSONL
        _ensure_dir(self._history_path)
        ts = datetime.now().strftime("%Y%m%dT%H%M%S")
        fp = os.path.join(self._history_path, f"{ts}_{self.run_id}.jsonl")
        line = json.dumps(self._run) + "\n"
        if self.compress:
            fp += ".gz"
            with gzip.open(fp, "at", encoding="utf-8") as f:
                f.write(line)
        else:
            with open(fp, "a", encoding="utf-8") as f:
                f.write(line)
        logger.info(f"RFReportX: ktebna history {fp}")

    def _summarize_run(self) -> str:
        # ndir resume sghir dyal run
        s = self._run.get("stats", {})
        proj = self._run.get("project")
        env = (self._run.get("env") or {}).get("name")
        return (
            f"Robot run {self.run_id} – project={proj or '-'} env={env or '-'} | "
            f"total={s.get('total', 0)} pass={s.get('pass', 0)} fail={s.get('fail', 0)} "
            f"pass_rate={(s.get('pass_rate') if s.get('pass_rate') is not None else '-')}"
        )


# alias bach timportih b ReportX
ReportX = RFReportX
