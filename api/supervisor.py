"""Runs the headless runner as a supervised child process so the whole product is one command and
one URL. kill() is a real SIGKILL of the real runner, the same as `kill -9` in a terminal."""
import collections
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOISE = ("[INFO]", "[DEBUG]", "stdpbase.cpp", "KiCAD MCP SERVER READY")


class RunnerSupervisor:
    def __init__(self):
        self.proc = None
        self.log = collections.deque(maxlen=400)       # (seq, text)
        self.seq = 0
        self.kills = 0
        self.started_at = None
        self.lock = threading.Lock()

    def _add(self, text):
        with self.lock:
            self.seq += 1
            self.log.append((self.seq, text))

    def _pump(self, proc):
        for line in proc.stdout:
            line = line.rstrip()
            if line and not any(n in line for n in NOISE):
                self._add(line)
        code = proc.wait()
        self._add(f"--- runner pid {proc.pid} exited ({'killed' if code < 0 else code}) ---")

    def start(self):
        if self.alive():
            return False
        cmd = os.environ.get("GF_RUNNER_CMD", f"{sys.executable} -u -m runner.main").split()
        self.proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, start_new_session=True,
                                     env={**os.environ, "PYTHONUNBUFFERED": "1"})
        self.started_at = time.time()
        self._add(f"--- runner started, pid {self.proc.pid} ---")
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()
        return True

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def kill(self):
        """SIGKILL the runner and everything it spawned (the KiCad MCP server)."""
        if not self.alive():
            return False
        self.kills += 1
        self._add(f"--- SIGKILL sent to runner pid {self.proc.pid} (kill -9) ---")
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            self.proc.kill()
        return True

    def status(self):
        return {"alive": self.alive(), "pid": self.proc.pid if self.proc else None,
                "kills": self.kills, "supervised": True,
                "uptime": round(time.time() - self.started_at) if self.alive() else 0}

    def tail(self, after=0):
        with self.lock:
            return [{"seq": s, "text": t} for s, t in self.log if s > after]


supervisor = RunnerSupervisor()
