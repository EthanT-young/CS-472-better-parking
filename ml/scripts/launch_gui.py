#!/usr/bin/env python3
"""
Launcher for the Pi scripts in ml/scripts/.

Shows one window with the options for pi_local_count.py and pi_upload_to_server.py,
plus buttons for resource_monitor.py and deploy_live.sh. The chosen settings are
saved to launch_config.json next to this file and reloaded on the next start.

    python3 launch_gui.py

Requires only the Python standard library (tkinter). The scripts it launches need
opencv-python; the monitor needs psutil + matplotlib.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox


SCRIPTS_DIR = Path(__file__).resolve().parent
CONFIG_PATH = SCRIPTS_DIR / "launch_config.json"

LOCAL_SCRIPT = "pi_local_count.py"
UPLOAD_SCRIPT = "pi_upload_to_server.py"
MONITOR_SCRIPT = "resource_monitor.py"
DEPLOY_SCRIPT = "deploy_live.sh"

# Defaults, also written into the config on first run.
DEFAULTS = {
    "mode": "local",  # "local" | "upload"

    "local": {
        "model": "",              # empty -> script default ml/models/parking_detector.pt
        "source": "0",
        "conf": 0.5,
        "imgsz": 640,
        "loop": True,
        "interval": 15.0,
        "save": "",
    },

    "upload": {
        "url": "http://127.0.0.1:8001",
        "source": "0",
        "interval": 15.0,
        "conf": 0.5,
        "camera_id": "",
        "view": "",               # "" | front | elevated
        "classes": "",            # "" -> server default; else "2 3 5 7"
        "once": False,
    },

    "monitor": {
        "auto_open": False,
    },
}


def load_config():
    if CONFIG_PATH.is_file():
        try:
            cfg = json.loads(CONFIG_PATH.read_text())
        except (OSError, json.JSONDecodeError):
            return json.loads(json.dumps(DEFAULTS))  # deep copy
        # Fill in anything missing so older configs don't crash.
        merged = json.loads(json.dumps(DEFAULTS))
        for section, values in cfg.items():
            if isinstance(values, dict) and section in merged:
                merged[section].update(values)
            elif section in merged:
                merged[section] = values
        return merged
    return json.loads(json.dumps(DEFAULTS))


def save_config(cfg):
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")
    except OSError as e:
        messagebox.showerror("Could not save config", str(e))


class Launcher(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Parking Pi Launcher")
        self.geometry("640x680")
        self.minsize(560, 560)

        self.cfg = load_config()
        self.proc = None          # the running child (local/upload)
        self.extra_procs = []     # monitor / deploy subprocesses

        self._build()
        self._load_into_widgets()
        self._refresh_enabled()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- layout ----------

    def _build(self):
        pad = {"padx": 8, "pady": 4}

        # Mode
        mode_frame = ttk.LabelFrame(self, text="Run mode")
        mode_frame.pack(fill="x", **pad)

        self.mode_var = tk.StringVar(value="local")
        ttk.Radiobutton(mode_frame, text="Local (privacy — count on the Pi)",
                        value="local", variable=self.mode_var,
                        command=self._refresh_enabled).pack(anchor="w", padx=8, pady=2)
        ttk.Radiobutton(mode_frame, text="Upload (send frames to serve.py)",
                        value="upload", variable=self.mode_var,
                        command=self._refresh_enabled).pack(anchor="w", padx=8, pady=2)

        # Options notebook
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, **pad)
        self.nb = nb

        self.local_frame = ttk.Frame(nb)
        self.upload_frame = ttk.Frame(nb)
        nb.add(self.local_frame, text="Local options")
        nb.add(self.upload_frame, text="Upload options")

        self._build_local(self.local_frame)
        self._build_upload(self.upload_frame)

        # Buttons
        btns = ttk.Frame(self)
        btns.pack(fill="x", **pad)
        self.start_btn = ttk.Button(btns, text="Start", command=self._start)
        self.stop_btn = ttk.Button(btns, text="Stop", command=self._stop, state="disabled")
        ttk.Button(btns, text="Save config", command=self._save_clicked).pack(side="left", padx=4)
        self.start_btn.pack(side="left", padx=4)
        self.stop_btn.pack(side="left", padx=4)
        ttk.Button(btns, text="Open Resource Monitor", command=self._open_monitor).pack(side="right", padx=4)
        ttk.Button(btns, text="Open Live View", command=self._open_deploy).pack(side="right", padx=4)

        # Status + log
        status_frame = ttk.LabelFrame(self, text="Status")
        status_frame.pack(fill="both", expand=True, **pad)
        self.status_var = tk.StringVar(value="Idle")
        ttk.Label(status_frame, textvariable=self.status_var).pack(anchor="w", padx=8, pady=2)

        log_frame = ttk.LabelFrame(self, text="Output")
        log_frame.pack(fill="both", expand=True, **pad)
        self.log = tk.Text(log_frame, height=12, wrap="word", state="disabled",
                           background="#111", foreground="#ddd", insertbackground="#ddd")
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=4)
        scroll.pack(side="right", fill="y", pady=4, padx=(0, 4))

    def _build_local(self, parent):
        self.local_vars = {}
        rows = [
            ("model", "Model path (blank = default)"),
            ("source", "Camera source (index or RTSP URL)"),
            ("conf", "Confidence (0–1)"),
            ("imgsz", "Inference size (640 / 416 / 320)"),
            ("interval", "Loop interval (seconds)"),
            ("save", "Save annotated frame to (optional)"),
        ]
        for key, label in rows:
            self._row(parent, key, label, self.local_vars)

        self.local_loop_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(parent, text="Loop continuously (--loop)",
                        variable=self.local_loop_var).grid(
            row=len(rows), column=0, columnspan=2, sticky="w", padx=8, pady=4)

    def _build_upload(self, parent):
        self.upload_vars = {}
        rows = [
            ("url", "Backend URL"),
            ("source", "Camera source (index or RTSP URL)"),
            ("interval", "Upload interval (seconds)"),
            ("conf", "Confidence (0–1)"),
            ("camera_id", "Camera id (blank = plain count)"),
            ("classes", "Class IDs (e.g. 2 3 5 7; blank = server default)"),
        ]
        for key, label in rows:
            self._row(parent, key, label, self.upload_vars)

        view_row = len(rows)
        ttk.Label(parent, text="View check (optional)").grid(
            row=view_row, column=0, sticky="w", padx=8, pady=4)
        self.upload_view_var = tk.StringVar(value="")
        cb = ttk.Combobox(parent, textvariable=self.upload_view_var,
                          values=["", "front", "elevated"], state="readonly", width=12)
        cb.grid(row=view_row, column=1, sticky="w", padx=8, pady=4)

        self.upload_once_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(parent, text="Single shot (--once)",
                        variable=self.upload_once_var).grid(
            row=view_row + 1, column=0, columnspan=2, sticky="w", padx=8, pady=4)

    def _row(self, parent, key, label, store):
        r = len(store)
        ttk.Label(parent, text=label).grid(row=r, column=0, sticky="w", padx=8, pady=4)
        var = tk.StringVar()
        entry = ttk.Entry(parent, textvariable=var, width=32)
        entry.grid(row=r, column=1, sticky="we", padx=8, pady=4)
        store[key] = var
        parent.columnconfigure(1, weight=1)

    # ---------- config <-> widgets ----------

    def _load_into_widgets(self):
        self.mode_var.set(self.cfg["mode"])

        for key, var in self.local_vars.items():
            var.set(str(self.cfg["local"].get(key, "")))
        self.local_loop_var.set(bool(self.cfg["local"].get("loop", True)))

        for key, var in self.upload_vars.items():
            var.set(str(self.cfg["upload"].get(key, "")))
        self.upload_view_var.set(str(self.cfg["upload"].get("view", "")))
        self.upload_once_var.set(bool(self.cfg["upload"].get("once", False)))

    def _collect_into_config(self):
        self.cfg["mode"] = self.mode_var.get()

        for key, var in self.local_vars.items():
            raw = var.get().strip()
            default = DEFAULTS["local"][key]
            if isinstance(default, float):
                try:
                    self.cfg["local"][key] = float(raw) if raw else default
                except ValueError:
                    self.cfg["local"][key] = default
            elif isinstance(default, int):
                try:
                    self.cfg["local"][key] = int(raw) if raw else default
                except ValueError:
                    self.cfg["local"][key] = default
            else:
                self.cfg["local"][key] = raw
        self.cfg["local"]["loop"] = bool(self.local_loop_var.get())

        for key, var in self.upload_vars.items():
            raw = var.get().strip()
            default = DEFAULTS["upload"][key]
            if isinstance(default, float):
                try:
                    self.cfg["upload"][key] = float(raw) if raw else default
                except ValueError:
                    self.cfg["upload"][key] = default
            else:
                self.cfg["upload"][key] = raw
        self.cfg["upload"]["view"] = self.upload_view_var.get()
        self.cfg["upload"]["once"] = bool(self.upload_once_var.get())

    def _save_clicked(self):
        self._collect_into_config()
        save_config(self.cfg)
        self.status_var.set(f"Saved config to {CONFIG_PATH.name}")

    def _refresh_enabled(self):
        # Show the tab that matches the mode.
        if self.mode_var.get() == "local":
            self.nb.select(self.local_frame)
        else:
            self.nb.select(self.upload_frame)

    # ---------- launching ----------

    def _build_local_cmd(self):
        c = self.cfg["local"]
        cmd = [sys.executable, "-u", str(SCRIPTS_DIR / LOCAL_SCRIPT)]
        if c.get("model"):
            cmd += ["--model", str(c["model"])]
        if c.get("source"):
            cmd += ["--source", str(c["source"])]
        cmd += ["--conf", str(c.get("conf", 0.5))]
        cmd += ["--imgsz", str(c.get("imgsz", 640))]
        if c.get("loop"):
            cmd += ["--loop", "--interval", str(c.get("interval", 15.0))]
        if c.get("save"):
            cmd += ["--save", str(c["save"])]
        return cmd

    def _build_upload_cmd(self):
        c = self.cfg["upload"]
        cmd = [sys.executable, "-u", str(SCRIPTS_DIR / UPLOAD_SCRIPT)]
        cmd += ["--url", c.get("url") or "http://127.0.0.1:8001"]
        if c.get("source"):
            cmd += ["--source", str(c["source"])]
        cmd += ["--interval", str(c.get("interval", 15.0))]
        cmd += ["--conf", str(c.get("conf", 0.5))]
        if c.get("camera_id"):
            cmd += ["--camera-id", str(c["camera_id"])]
        if c.get("view"):
            cmd += ["--view", str(c["view"])]
        if c.get("classes"):
            cmd += ["--classes", *str(c["classes"]).split()]
        if c.get("once"):
            cmd += ["--once"]
        return cmd

    def _start(self):
        if self.proc is not None and self.proc.poll() is None:
            messagebox.showinfo("Already running", "Stop the current run first.")
            return

        self._collect_into_config()
        save_config(self.cfg)

        cmd = self._build_local_cmd() if self.mode_var.get() == "local" else self._build_upload_cmd()
        self._append_log(f"$ {' '.join(cmd)}\n")
        self.status_var.set("Running…")

        try:
            self.proc = subprocess.Popen(
                cmd,
                cwd=str(SCRIPTS_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,  # so we can SIGINT the whole group
            )
        except OSError as e:
            self.status_var.set("Failed to start")
            messagebox.showerror("Could not start", str(e))
            return

        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()

    def _pump(self, proc):
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            self._append_log(raw.decode(errors="replace"))
        code = proc.wait()
        self._append_log(f"\n[process exited with code {code}]\n")
        self.after(0, self._on_child_exit, code)

    def _on_child_exit(self, code):
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.status_var.set(f"Idle (last exit code {code})")
        self.proc = None

    def _stop(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGINT)
            except ProcessLookupError:
                pass
            self.status_var.set("Stopping…")

    def _open_monitor(self):
        path = SCRIPTS_DIR / MONITOR_SCRIPT
        if not path.is_file():
            messagebox.showerror("Missing file", f"{path.name} not found next to this launcher.")
            return
        try:
            p = subprocess.Popen([sys.executable, str(path)], cwd=str(SCRIPTS_DIR),
                                 start_new_session=True)
        except OSError as e:
            messagebox.showerror("Could not open monitor", str(e))
            return
        self.extra_procs.append(p)
        self._append_log(f"$ {sys.executable} {path.name}\n")

    def _open_deploy(self):
        path = SCRIPTS_DIR / DEPLOY_SCRIPT
        if not path.is_file():
            messagebox.showerror("Missing file", f"{path.name} not found next to this launcher.")
            return
        if not os.access(path, os.X_OK):
            messagebox.showerror("Not executable", f"chmod +x {path}")
            return
        try:
            p = subprocess.Popen(["bash", str(path)], cwd=str(SCRIPTS_DIR),
                                 start_new_session=True)
        except OSError as e:
            messagebox.showerror("Could not open live view", str(e))
            return
        self.extra_procs.append(p)
        self._append_log(f"$ bash {path.name}\n")

    # ---------- logging / shutdown ----------

    def _append_log(self, text):
        def do():
            self.log.configure(state="normal")
            self.log.insert("end", text)
            self.log.see("end")
            self.log.configure(state="disabled")
        self.after(0, do)

    def _on_close(self):
        self._collect_into_config()
        save_config(self.cfg)
        for p in [self.proc, *self.extra_procs]:
            if p is not None and p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        self.destroy()


if __name__ == "__main__":
    try:
        app = Launcher()
        app.mainloop()
    except Exception as e:
        # Tkinter can fail if there's no display; report something useful.
        print(f"Launcher failed: {e}", file=sys.stderr)
        sys.exit(1)