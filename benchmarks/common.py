"""Measurement helpers shared by the lake benchmarks: memory guard, timing and summaries."""

import os
import resource
import statistics
import subprocess
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

MIN_AVAILABLE_GB = float(os.environ.get("BENCH_MIN_AVAILABLE_GB", "4"))
POSITION_FIELDS = (
    "mmsi, ts, latitude, longitude, sog_knots, cog_deg, heading_deg, nav_status, destination, "
    "eta_raw, source"
)
# The synthetic lake ends with this day; windows end at its midnight.
END_DAY = date(2026, 12, 19)
WINDOW_END = datetime.combine(END_DAY + timedelta(days=1), datetime.min.time())


def available_gb() -> float:
    with open("/proc/meminfo") as meminfo:
        for line in meminfo:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024 / 1024
    raise RuntimeError("MemAvailable missing from /proc/meminfo")


def api_rss_mb() -> float | None:
    """RSS of the live sealanelog-api service, to show it is not starved."""
    try:
        pid = subprocess.run(
            ["systemctl", "--user", "show", "-p", "MainPID", "--value", "sealanelog-api"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        with open(f"/proc/{pid}/status") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except (OSError, subprocess.CalledProcessError, ValueError):
        pass
    return None


def watchdog(interval: float = 0.2) -> None:
    """Exit the process at once when free memory falls below the floor."""

    def watch():
        while True:
            if available_gb() < MIN_AVAILABLE_GB:
                os.write(2, b"watchdog: MemAvailable below floor, aborting\n")
                os._exit(3)
            time.sleep(interval)

    threading.Thread(target=watch, daemon=True).start()


def measure(operation, reps: int, warmup: int = 1) -> dict:
    """Wall and CPU seconds of each timed run, and this process's peak RSS."""
    result = None
    for _ in range(warmup):
        result = operation()
    walls, cpus = [], []
    for _ in range(reps):
        cpu, wall = time.process_time(), time.perf_counter()
        result = operation()
        walls.append(time.perf_counter() - wall)
        cpus.append(time.process_time() - cpu)
    return {
        "walls": walls,
        "cpus": cpus,
        "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
        "result": result,
    }


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def summary(values: list[float]) -> dict:
    return {"median": statistics.median(values), "p95": percentile(values, 0.95)}


def hourly_files(lake: Path, start: datetime, end: datetime) -> list[str]:
    files, hour = [], start
    while hour < end:
        files.append(str(lake / "hourly" / f"dt={hour:%Y-%m-%d}" / f"hour={hour:%H}.parquet"))
        hour += timedelta(hours=1)
    return files


def daily_files(lake: Path, layout: str, start: datetime, end: datetime) -> list[str]:
    files, day = [], start.date()
    while datetime.combine(day, datetime.min.time()) < end:
        files.append(str(lake / layout / f"dt={day:%Y-%m-%d}" / "data.parquet"))
        day += timedelta(days=1)
    return files


def layout_files(lake: Path, layout: str, start: datetime, end: datetime) -> list[str]:
    if layout == "hourly":
        return hourly_files(lake, start, end)
    return daily_files(lake, layout, start, end)
