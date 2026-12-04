#!/usr/bin/env python3
"""
Live system resource monitor for Raspberry Pi.
Displays CPU, RAM, GPU (frequency) and Power (Pi 5 only) in a live window.

Place this in ml/scripts/.
Dependencies: pip install psutil matplotlib
"""

import subprocess
import sys
import time
from collections import deque

import matplotlib.pyplot as plt
import matplotlib.animation as animation
import psutil

# --- Configuration ---
HISTORY_SIZE = 60  # Number of data points to show (60 * 1s = 60s window)
UPDATE_INTERVAL_MS = 1000  # Update every 1 second


# --- Helper Functions for Raspberry Pi ---

def is_raspberry_pi():
    try:
        with open("/proc/device-tree/model", "r") as f:
            return "raspberry pi" in f.read().lower()
    except FileNotFoundError:
        return False


def is_pi5():
    try:
        with open("/proc/device-tree/model", "r") as f:
            model = f.read().lower()
            return "raspberry pi 5" in model
    except FileNotFoundError:
        return False


def get_cpu_temp():
    """Read CPU temperature from thermal zone."""
    try:
        with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
            return int(f.read().strip()) / 1000.0
    except (FileNotFoundError, ValueError):
        return None


def get_gpu_freq():
    """Read GPU frequency via vcgencmd as a proxy for activity."""
    try:
        result = subprocess.run(
            ["vcgencmd", "measure_clock", "v3d"],
            capture_output=True, text=True, timeout=1
        )
        # Output: frequency(48)=500000000
        if result.returncode == 0:
            freq_hz = int(result.stdout.strip().split("=")[1])
            return freq_hz / 1_000_000.0  # Convert to MHz
    except (subprocess.TimeoutExpired, ValueError, FileNotFoundError, IndexError):
        return None
    return None


def get_power_pi5():
    """Read total power from PMIC on Raspberry Pi 5."""
    if not is_pi5():
        return None
    try:
        result = subprocess.run(
            ["vcgencmd", "pmic_read_adc"],
            capture_output=True, text=True, timeout=1
        )
        if result.returncode != 0:
            return None

        # Parse the PMIC output, sum current * voltage for rails
        # Example lines:
        # __output__ 3V7_WL_SW_A current(0)=0.09271335A
        # __output__ 1V8_SYS_V volt(10)=1.80317300V
        # We need to pair up _A and _V lines for the same rail prefix.
        # This is a simplified parser that assumes the order or tries to match by prefix.
        # A more robust way is to read specific rails, but this gives a ballpark.

        # For simplicity and robustness, let's just read a few key rails if possible.
        # Actually, the official recommendation is to sum current*voltage for rails that have both.
        # Parsing logic:
        lines = result.stdout.strip().split("\n")
        values = {}
        for line in lines:
            parts = line.split()
            if len(parts) < 3:
                continue
            name_part = parts[1]  # e.g., 3V7_WL_SW_A or 1V8_SYS_V
            value_part = parts[2]  # e.g., current(0)=0.09A or volt(10)=1.8V

            # Extract value
            try:
                value = float(value_part.split("=")[1][:-1])  # remove 'A' or 'V'
            except (ValueError, IndexError):
                continue

            if name_part.endswith("_A"):
                rail = name_part[:-2]
                if rail not in values:
                    values[rail] = {}
                values[rail]["current"] = value
            elif name_part.endswith("_V"):
                rail = name_part[:-2]
                if rail not in values:
                    values[rail] = {}
                values[rail]["voltage"] = value

        total_power = 0.0
        for rail, readings in values.items():
            if "current" in readings and "voltage" in readings:
                total_power += readings["current"] * readings["voltage"]
        return total_power
    except Exception:
        return None


# --- Data Collection ---
# Use deques to keep a rolling window of data
times = deque(maxlen=HISTORY_SIZE)
cpu_history = deque(maxlen=HISTORY_SIZE)
ram_history = deque(maxlen=HISTORY_SIZE)
gpu_history = deque(maxlen=HISTORY_SIZE)
power_history = deque(maxlen=HISTORY_SIZE)

# Warm up psutil cpu_percent
psutil.cpu_percent(interval=None)

fig, axes = plt.subplots(3, 1, figsize=(10, 8), sharex=True)
fig.suptitle("Raspberry Pi Resource Monitor (Live)")

# Define lines (some may be empty if data is unavailable)
line_cpu, = axes[0].plot([], [], "b-", label="CPU %", linewidth=2)
ax_cpu = axes[0]
ax_cpu.set_ylabel("CPU (%)")
ax_cpu.set_ylim(0, 100)
ax_cpu.legend(loc="upper right")
ax_cpu.grid(True, alpha=0.3)

line_ram, = axes[1].plot([], [], "g-", label="RAM %", linewidth=2)
ax_ram = axes[1]
ax_ram.set_ylabel("RAM (%)")
ax_ram.set_ylim(0, 100)
ax_ram.legend(loc="upper right")
ax_ram.grid(True, alpha=0.3)

# GPU and Power are plotted on twin axes if available, or handled separately.
# To keep it simple, we'll have a 3rd subplot for GPU and Power (if available).
ax_misc = axes[2]
ax_misc.set_ylabel("GPU Freq (MHz) / Power (W)")
ax_misc.set_xlabel("Time (s)")
ax_misc.grid(True, alpha=0.3)

line_gpu, = ax_misc.plot([], [], "r-", label="GPU Freq (MHz)", linewidth=2)
ax_misc.legend(loc="upper left")

# If Pi5, add a twin axis for power
ax_power = None
line_power = None
if is_pi5():
    ax_power = ax_misc.twinx()
    line_power, = ax_power.plot([], [], "m--", label="Power (W)", linewidth=2)
    ax_power.set_ylabel("Power (W)")
    ax_power.legend(loc="upper right")


def update(frame):
    # Gather data
    cpu = psutil.cpu_percent(interval=None)
    ram = psutil.virtual_memory().percent
    gpu = get_gpu_freq()
    power = get_power_pi5() if is_pi5() else None

    t = time.time()

    times.append(t)
    cpu_history.append(cpu)
    ram_history.append(ram)
    gpu_history.append(gpu if gpu is not None else 0)  # Fallback to 0 for plotting
    if power is not None:
        power_history.append(power)
    else:
        power_history.append(0)  # Placeholder if power not available

    # Update lines
    # For x-axis, use relative time (seconds from start)
    if len(times) > 0:
        x_data = [i for i in range(len(times))]
    else:
        x_data = []

    line_cpu.set_data(x_data, list(cpu_history))
    line_ram.set_data(x_data, list(ram_history))

    # Update GPU line
    if gpu is not None:
        line_gpu.set_data(x_data, list(gpu_history))
        # Auto-scale GPU axis
        max_gpu = max(gpu_history) if gpu_history else 100
        ax_misc.set_ylim(0, max_gpu * 1.2)
    else:
        line_gpu.set_data(x_data, [0] * len(x_data))
        ax_misc.set_ylim(0, 1)

    # Update Power line if applicable
    if ax_power is not None and power is not None:
        line_power.set_data(x_data, list(power_history))
        max_power = max(power_history) if power_history else 1
        ax_power.set_ylim(0, max_power * 1.2)
    elif ax_power is not None:
        line_power.set_data(x_data, [0] * len(x_data))

    # Update x-axis limits
    for ax in axes:
        ax.set_xlim(0, max(10, len(x_data) - 1))

    # Update title with latest values
    temp = get_cpu_temp()
    temp_str = f" | CPU Temp: {temp:.1f}°C" if temp else ""
    power_str = f" | Power: {power:.2f}W" if power else ""
    fig.suptitle(f"Raspberry Pi Resource Monitor (Live) - CPU: {cpu:.0f}% | RAM: {ram:.0f}%{power_str}{temp_str}")

    return line_cpu, line_ram, line_gpu, line_power if line_power else line_gpu


if __name__ == "__main__":
    if not is_raspberry_pi():
        print("Warning: Not running on a Raspberry Pi. Some metrics (GPU/Power) may not be available.")

    ani = animation.FuncAnimation(
        fig, update, interval=UPDATE_INTERVAL_MS, blit=False, cache_frame_data=False
    )
    plt.tight_layout()
    plt.show()