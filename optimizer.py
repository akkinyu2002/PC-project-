import argparse
import logging
import os
import signal
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import psutil
import yaml


DEFAULT_CONFIG: Dict[str, Any] = {
    "thresholds": {
        "cpu": 90,
        "ram": 90,
        "gpu": 90,
        "sustain_seconds": 5,
    },
    "sampling": {
        "interval_seconds": 1,
        "top_k": 5,
    },
    "policy": {
        "mode": "suggest",
        "cooldown_seconds": 30,
        "max_kills_per_cycle": 2,
    },
    "weights": {
        "cpu": 0.6,
        "ram": 0.4,
    },
    "whitelist": [
        "System",
        "Idle",
        "explorer.exe",
        "svchost.exe",
        "csrss.exe",
        "winlogon.exe",
    ],
    "blacklist": [],
    "logging": {
        "level": "INFO",
        "file": "optimizer.log",
    },
}

ACTIONS: Tuple[str, ...] = ("nice", "suspend", "terminate")


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def get_gpu_util() -> Optional[int]:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            stderr=subprocess.DEVNULL,
            timeout=2,
        ).decode("utf-8", errors="ignore")
        vals = [int(x.strip()) for x in out.splitlines() if x.strip().isdigit()]
        return max(vals) if vals else None
    except Exception:
        return None


def load_config(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        user_cfg = yaml.safe_load(f) or {}
    cfg = deep_merge(DEFAULT_CONFIG, user_cfg)
    return cfg


def setup_logging(cfg: Dict[str, Any]) -> None:
    level_name = str(cfg["logging"].get("level", "INFO")).upper()
    level = getattr(logging, level_name, logging.INFO)
    log_file = cfg["logging"].get("file", "optimizer.log")

    root = logging.getLogger()
    root.setLevel(level)

    # Replace handlers on reload to avoid duplicate output.
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()

    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")

    fh = logging.FileHandler(log_file)
    fh.setFormatter(formatter)
    root.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setFormatter(formatter)
    root.addHandler(sh)


def snapshot_processes() -> List[Dict[str, Any]]:
    procs: List[Dict[str, Any]] = []
    for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
        try:
            info = p.info
            if info.get("cpu_percent") is None:
                info["cpu_percent"] = 0.0
            if info.get("memory_percent") is None:
                info["memory_percent"] = 0.0
            procs.append(info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return procs


def rank_processes(procs: List[Dict[str, Any]], weights: Dict[str, float]) -> List[Dict[str, Any]]:
    w_cpu = float(weights.get("cpu", 0.6))
    w_ram = float(weights.get("ram", 0.4))

    def score(p: Dict[str, Any]) -> float:
        return (float(p.get("cpu_percent", 0.0)) * w_cpu) + (
            float(p.get("memory_percent", 0.0)) * w_ram
        )

    return sorted(procs, key=score, reverse=True)


def set_low_priority(pid: int) -> bool:
    try:
        p = psutil.Process(pid)
        if os.name == "nt":
            p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            p.nice(10)
        return True
    except Exception:
        return False


def suspend_proc(pid: int) -> bool:
    try:
        psutil.Process(pid).suspend()
        return True
    except Exception:
        return False


def terminate_proc(pid: int, timeout: float = 3.0) -> bool:
    try:
        p = psutil.Process(pid)
        p.terminate()
        try:
            p.wait(timeout=timeout)
        except psutil.TimeoutExpired:
            p.kill()
            p.wait(timeout=timeout)
        return True
    except Exception:
        return False


@dataclass
class CandidateAction:
    pid: int
    name: str
    action: str


class StressDetector:
    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.reconfigure(cfg)

    def reconfigure(self, cfg: Dict[str, Any]) -> None:
        self.cfg = cfg
        interval = float(cfg["sampling"].get("interval_seconds", 1))
        sustain_seconds = int(cfg["thresholds"].get("sustain_seconds", 5))
        samples = max(1, int(round(sustain_seconds / max(interval, 0.1))))
        self.window = deque(maxlen=samples)

    def update(self, cpu: float, ram: float, gpu: Optional[int]) -> bool:
        t = self.cfg["thresholds"]
        stressed = cpu >= float(t.get("cpu", 90)) and ram >= float(t.get("ram", 90))
        if gpu is not None:
            stressed = stressed or gpu >= float(t.get("gpu", 90))
        self.window.append(1 if stressed else 0)
        return len(self.window) == self.window.maxlen and sum(self.window) == self.window.maxlen


class PolicyEngine:
    def __init__(self, cfg: Dict[str, Any]) -> None:
        self.cooldowns: Dict[int, float] = {}
        self.escalation_stage: Dict[int, int] = {}
        self.reconfigure(cfg)

    def reconfigure(self, cfg: Dict[str, Any]) -> None:
        self.cfg = cfg
        self.whitelist = set(str(x).lower() for x in cfg.get("whitelist", []))
        self.blacklist = set(str(x).lower() for x in cfg.get("blacklist", []))

    def is_whitelisted(self, name: str) -> bool:
        return (name or "").lower() in self.whitelist

    def is_blacklisted(self, name: str) -> bool:
        return (name or "").lower() in self.blacklist

    def in_cooldown(self, pid: int, now: float) -> bool:
        cooldown = float(self.cfg["policy"].get("cooldown_seconds", 30))
        last = self.cooldowns.get(pid)
        return last is not None and (now - last) < cooldown

    def mark_action(self, pid: int, now: float, success: bool) -> None:
        if success:
            self.cooldowns[pid] = now
            stage = self.escalation_stage.get(pid, 0)
            self.escalation_stage[pid] = min(stage + 1, len(ACTIONS) - 1)

    def next_action_for(self, pid: int, name: str) -> str:
        if self.is_blacklisted(name):
            return "terminate"
        stage = self.escalation_stage.get(pid, 0)
        stage = max(0, min(stage, len(ACTIONS) - 1))
        return ACTIONS[stage]

    def decide(self, ranked: List[Dict[str, Any]], now: float) -> List[CandidateAction]:
        candidates: List[CandidateAction] = []
        max_kills = int(self.cfg["policy"].get("max_kills_per_cycle", 2))
        used_kills = 0

        for p in ranked:
            pid = int(p.get("pid", -1))
            if pid <= 0:
                continue
            name = str(p.get("name", "unknown"))

            if self.is_whitelisted(name):
                continue
            if self.in_cooldown(pid, now):
                continue

            action = self.next_action_for(pid, name)
            if action == "terminate":
                if used_kills >= max_kills:
                    continue
                used_kills += 1
            candidates.append(CandidateAction(pid=pid, name=name, action=action))
        return candidates


class Executor:
    def __init__(self, mode: str, retries: int = 2, terminate_timeout: float = 3.0) -> None:
        self.mode = mode
        self.retries = max(1, retries)
        self.terminate_timeout = max(0.5, terminate_timeout)

    def run_one(self, action: CandidateAction) -> bool:
        if self.mode == "suggest":
            logging.info("[SUGGEST] %s -> %s (pid=%s)", action.action, action.name, action.pid)
            return False

        for attempt in range(1, self.retries + 1):
            ok = self._apply(action)
            if ok:
                logging.info("[OK] %s -> %s (pid=%s)", action.action, action.name, action.pid)
                return True
            logging.warning(
                "[RETRY %s/%s] %s failed for %s (pid=%s)",
                attempt,
                self.retries,
                action.action,
                action.name,
                action.pid,
            )
            time.sleep(0.25)

        logging.error("[FAIL] %s -> %s (pid=%s)", action.action, action.name, action.pid)
        return False

    def _apply(self, action: CandidateAction) -> bool:
        if action.action == "nice":
            return set_low_priority(action.pid)
        if action.action == "suspend":
            return suspend_proc(action.pid)
        if action.action == "terminate":
            return terminate_proc(action.pid, timeout=self.terminate_timeout)
        return False


class Daemon:
    def __init__(self, config_path: str, mode_override: Optional[str] = None, once: bool = False) -> None:
        self.config_path = config_path
        self.mode_override = mode_override
        self.once = once
        self.stop_event = threading.Event()
        self.config_mtime: Optional[float] = None

        self.cfg = load_config(config_path)
        if self.mode_override:
            self.cfg["policy"]["mode"] = self.mode_override
        setup_logging(self.cfg)

        self.detector = StressDetector(self.cfg)
        self.policy = PolicyEngine(self.cfg)

        self._install_signal_handlers()

    def _install_signal_handlers(self) -> None:
        def _handler(signum, _frame):
            logging.info("Received signal %s, shutting down", signum)
            self.stop_event.set()

        signal.signal(signal.SIGINT, _handler)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _handler)

    def _maybe_reload_config(self) -> None:
        try:
            mtime = os.path.getmtime(self.config_path)
        except OSError:
            logging.error("Config file not found: %s", self.config_path)
            return

        if self.config_mtime is None:
            self.config_mtime = mtime
            return
        if mtime == self.config_mtime:
            return

        try:
            new_cfg = load_config(self.config_path)
            if self.mode_override:
                new_cfg["policy"]["mode"] = self.mode_override
            self.cfg = new_cfg
            self.config_mtime = mtime
            setup_logging(self.cfg)
            self.detector.reconfigure(self.cfg)
            self.policy.reconfigure(self.cfg)
            logging.info("Config reloaded from %s", self.config_path)
        except Exception as e:
            logging.exception("Config reload failed: %s", e)

    def run(self) -> None:
        interval = float(self.cfg["sampling"].get("interval_seconds", 1))
        top_k = int(self.cfg["sampling"].get("top_k", 5))

        psutil.cpu_percent(interval=None)  # prime first sample
        self.config_mtime = os.path.getmtime(self.config_path)
        logging.info("Optimizer started (mode=%s)", self.cfg["policy"].get("mode", "suggest"))

        while not self.stop_event.is_set():
            self._maybe_reload_config()
            interval = float(self.cfg["sampling"].get("interval_seconds", interval))
            top_k = int(self.cfg["sampling"].get("top_k", top_k))
            mode = str(self.cfg["policy"].get("mode", "suggest")).lower()

            cpu = psutil.cpu_percent(interval=interval)
            ram = psutil.virtual_memory().percent
            gpu = get_gpu_util()
            sustained = self.detector.update(cpu, ram, gpu)
            logging.debug("cpu=%.1f ram=%.1f gpu=%s sustained=%s", cpu, ram, gpu, sustained)

            if sustained:
                procs = snapshot_processes()
                ranked = rank_processes(procs, self.cfg["weights"])[:top_k]
                now = time.time()
                actions = self.policy.decide(ranked, now)
                if actions:
                    logging.warning("Stress detected: evaluating %s candidate action(s)", len(actions))
                    executor = Executor(mode=mode)
                    for action in actions:
                        success = executor.run_one(action)
                        self.policy.mark_action(action.pid, now, success)
                else:
                    logging.info("Stress detected, but no eligible processes after policy filters")

            if self.once:
                break
            time.sleep(0.1)

        logging.info("Optimizer stopped")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Lightweight system optimizer daemon")
    parser.add_argument(
        "-c",
        "--config",
        default="config.yaml",
        help="Path to YAML config file (default: config.yaml)",
    )
    parser.add_argument(
        "--mode",
        choices=["suggest", "auto"],
        default=None,
        help="Override policy mode from config",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run exactly one sampling/evaluation cycle, then exit",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    daemon = Daemon(config_path=args.config, mode_override=args.mode, once=args.once)
    daemon.run()


if __name__ == "__main__":
    main()
