import sys
import os
import re
import json
import time
import shlex
import codecs
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
import ctypes
import tempfile
from collections import deque
from ctypes import wintypes
import logging
import subprocess
from datetime import datetime, date, timedelta
from bisect import bisect_left
from PyQt6.QtCore import Qt, QEvent, QProcess, QProcessEnvironment, QTimer, pyqtSignal, QObject, QThreadPool, QThread, QTime, QDate, QPointF, QRectF
from PyQt6.QtGui import QFont, QFontMetrics, QIcon, QPixmap, QTextCursor, QTextCharFormat, QColor, QTextDocument, QTextDocumentFragment, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QGridLayout, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QPlainTextEdit, QFrame, QDialog,
    QLineEdit, QFileDialog, QCheckBox, QSpinBox, QComboBox,
    QMessageBox, QScrollArea, QFormLayout, QPlainTextDocumentLayout,
    QTabWidget, QGroupBox, QTableWidget, QTableWidgetItem, QHeaderView,
    QSizePolicy, QTimeEdit, QListWidget, QListWidgetItem,
    QDateEdit, QToolTip, QAbstractItemView, QMenu
)

# -------------------------------------------------------------
# DYNAMIC PATHS AND RESOURCE SETUP FOR THE TURING SMART SCREEN
# -------------------------------------------------------------
# When packaged as an .exe, keep settings and history next to the .exe.
BASE_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
CONFIG_FILE = os.path.join(BASE_DIR, "dashboard_config.json")
DEFAULT_TURING_LIB_PATH = os.path.join(BASE_DIR, "turing-smart-screen-python")
DEFAULT_APP_LOG_FILE = os.path.join(BASE_DIR, "dashboard_app.log")
CONSOLAS_PATH = r"C:\Windows\Fonts\consola.ttf"


def _early_setting(key, default):
    """Read one setting from the config file before the rest of the app starts (needed for the imports)."""
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            value = json.load(f).get("settings", {}).get(key)
        return value if value else default
    except Exception:
        return default


# The exe carries its own copy of turing-smart-screen-python (fonts in _MEIPASS/turing).
BUNDLED_TURING_PATH = os.path.join(getattr(sys, "_MEIPASS", ""), "turing") if getattr(sys, "frozen", False) else ""


def effective_lib_path(configured):
    """Your own library folder if it exists, otherwise the built-in copy (exe) or the default folder."""
    configured = str(configured or "").strip()
    if configured and os.path.isdir(os.path.join(configured, "library")):
        return configured
    if BUNDLED_TURING_PATH:
        return BUNDLED_TURING_PATH
    return configured or DEFAULT_TURING_LIB_PATH


TURING_LIB_PATH = effective_lib_path(_early_setting("turing_lib_path", ""))

FONT_REGULAR = "regular"
FONT_BOLD = "bold"
FONT_MONO = "mono"


def same_path(a, b):
    return os.path.normcase(os.path.normpath(a or "")) == os.path.normcase(os.path.normpath(b or ""))


def auto_font_path(lib_path, kind):
    """Default font path (from the Turing folder, or Consolas for monospace)."""
    roboto = os.path.join(lib_path, "res", "fonts", "roboto")
    if kind == FONT_MONO:
        return CONSOLAS_PATH if os.path.isfile(CONSOLAS_PATH) else os.path.join(roboto, "Roboto-Regular.ttf")
    return os.path.join(roboto, "Roboto-Bold.ttf" if kind == FONT_BOLD else "Roboto-Regular.ttf")


def resolve_font_path(config, kind):
    custom = str(config.get(f"font_{kind}") or "").strip()
    if custom:
        return custom
    return auto_font_path(effective_lib_path(config.get("turing_lib_path")), kind)

if TURING_LIB_PATH not in sys.path:
    sys.path.insert(0, TURING_LIB_PATH)

try:
    # The library writes log.log into the working folder, so never use the temporary unpack folder.
    os.chdir(BASE_DIR if TURING_LIB_PATH == BUNDLED_TURING_PATH else TURING_LIB_PATH)
except Exception as e:
    print(f"[Warning] Could not change the working directory to {TURING_LIB_PATH}: {e}")

try:
    from library.lcd.lcd_comm import Orientation
    from library.lcd.lcd_comm_rev_a import LcdCommRevA
    from PIL import Image, ImageDraw, ImageFont

    class SafeLcdCommRevA(LcdCommRevA):
        """The library ends the whole program when the screen is missing; raise an error instead."""
        def openSerial(self):
            error = "no Smart Screen found"
            for _ in range(5):                 # the port disappears briefly while the screen resets
                port = self.auto_detect_com_port() if self.com_port == "AUTO" else self.com_port
                if port:
                    try:
                        self.lcd_serial = serial.Serial(port, 115200, timeout=1, rtscts=True)
                        return
                    except serial.SerialException as exc:
                        error = str(exc)
                time.sleep(1)
            raise RuntimeError(error)

    import serial
    TURING_AVAILABLE = True
except Exception as e:
    TURING_AVAILABLE = False
    print(f"[Warning] Turing Smart Screen library not found: {e}. Screen output is disabled.")

# -------------------------------------------------------------
# TURING SMART SCREEN - LAYOUT AND COLOURS (5" USB MONITOR - 800x480 LANDSCAPE)
# -------------------------------------------------------------
SCR_W, SCR_H = 800, 480
HEADER_H = 64
CARD_W, CARD_H = 382, 124
GRID_X0, GRID_Y0 = 12, 72
COL_GAP, ROW_PITCH = 12, 134
SCREEN_MAX_CARDS = 6
MC_MAX_CLIENTS = 4   # fits the Smart Screen exactly

SC_BG = (20, 25, 34)
SC_CARD = (29, 35, 47)
SC_BORDER = (46, 56, 73)
SC_TEXT = (247, 250, 252)
SC_SUB = (160, 174, 192)
SC_MUTED = (113, 128, 150)
SC_GREEN = (104, 211, 145)
SC_GREEN_BG = (34, 84, 61)
SC_RED = (252, 129, 129)
SC_RED_BG = (116, 42, 42)
SC_AMBER = (236, 201, 75)
SC_AMBER_BG = (96, 76, 24)
SC_NEUTRAL_BG = (45, 55, 72)
SC_BLUE = (99, 179, 237)
SC_LOG_BG = (16, 20, 29)
SC_LOG_BORDER = (40, 49, 65)
SC_LOG_TEXT = (203, 213, 224)
LOG_LINES_ON_SCREEN = 3

SCREEN_TS_RE = re.compile(r'^\s*(?:\[\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\]|\[\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\])\s*')


def fit_text(draw, text, font, max_w):
    """Shorten text with an ellipsis so it fits within max_w pixels."""
    if draw.textlength(text, font=font) <= max_w:
        return text
    while text and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…"


def wrap_text(draw, text, font, max_w):
    """Wrap text over several lines that fit within max_w pixels."""
    rows = []
    cur = ""
    for word in text.split(" "):
        trial = word if not cur else cur + " " + word
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
            continue
        if cur:
            rows.append(cur)
        while len(word) > 1 and draw.textlength(word, font=font) > max_w:
            n = len(word)
            while n > 1 and draw.textlength(word[:n], font=font) > max_w:
                n -= 1
            rows.append(word[:n])
            word = word[n:]
        cur = word
    if cur:
        rows.append(cur)
    return rows or [""]


def wrap_segments(draw, segs, font, max_w, char_w_cache=None):
    """Wrap coloured segments [(text, rgb)] into lines that fit within max_w.

    `char_w_cache` (optional) is a dict that remembers character widths per
    (id(font), ch); this is the biggest CPU saving when rebuilding log tiles."""

    rows, row, x = [], [], 0.0
    key_font = id(font)
    for text, color in segs:
        for ch in text:
            if char_w_cache is not None:
                w = char_w_cache.get((key_font, ch))
                if w is None:
                    w = draw.textlength(ch, font=font)
                    char_w_cache[(key_font, ch)] = w
            else:
                w = draw.textlength(ch, font=font)
            if x + w > max_w and row:
                rows.append(row)
                row, x = [], 0.0
                if ch == " ":
                    continue
            if row and row[-1][1] == color:
                row[-1] = (row[-1][0] + ch, color)
            else:
                row.append((ch, color))
            x += w
    if row:
        rows.append(row)
    return rows or [[("", SC_LOG_TEXT)]]


def text_right(draw, x_right, y, text, font, fill):
    w = draw.textlength(text, font=font)
    draw.text((x_right - w, y), text, font=font, fill=fill)


# -------------------------------------------------------------
# MINECRAFT CLIENT AND LOG MONITOR
# -------------------------------------------------------------
def fmt_since(seconds):
    m = int(seconds // 60)
    if m < 1:
        return "< 1 min"
    if m < 60:
        return f"{m} min"
    return f"{m // 60} h {m % 60:02d} min"


class LogTail:
    """Reads only new lines of a (large) log file and remembers the last location."""
    TAIL_BYTES = 2 * 1024 * 1024

    def __init__(self):
        self.path = None
        self.pos = None
        self.partial = ""
        self.location = None

    def reset(self, path=None):
        self.path = path
        self.pos = None
        self.partial = ""
        self.location = None

    def update(self, path, locations):
        if path != self.path:
            self.reset(path)
        if not path:
            return None
        try:
            size = os.path.getsize(path)
        except OSError:
            self.pos = None
            self.location = None
            return None
        first = False
        if self.pos is None or size < self.pos:      # first time, or the log was rotated
            if self.pos is not None:
                self.location = None
            self.pos = max(0, size - self.TAIL_BYTES)
            self.partial = ""
            first = self.pos > 0
        elif size - self.pos > self.TAIL_BYTES:
            self.pos = size - self.TAIL_BYTES
            self.partial = ""
            first = True

        if size == self.pos:
            return self.location

        try:
            with open(path, "rb") as f:
                f.seek(self.pos)
                data = f.read(size - self.pos)
        except OSError:
            return self.location

        self.pos += len(data)
        lines = (self.partial + data.decode("utf-8", errors="replace")).split("\n")
        self.partial = lines.pop()
        if first and lines:
            lines.pop(0)                              # the first line may be incomplete

        rules = [(loc["name"], [t.lower() for t in loc.get("terms", []) if t]) for loc in locations]
        for line in lines:
            low = line.lower()
            for name, terms in rules:
                if any(t in low for t in terms):
                    self.location = name
                    break
        return self.location


class MinecraftMonitor(QThread):
    """Checks every 30 s whether each Minecraft client process has an ESTABLISHED
    TCP connection to the server, and scans their logs for locations."""


    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.running = True
        self.snapshot = []
        self.server_label = ""
        self._state = {}
        self._tails = {}
        self._loc_state = {}
        self._ips = set()
        self._ips_host = None
        self._ips_time = 0
        self._warned = False
        self._stop_event = threading.Event()

    @staticmethod
    def log_path(client):
        custom = str(client.get("log") or "").strip()
        if custom:
            return custom
        inst = str(client.get("match", "")).strip()
        if not inst:
            return None
        return os.path.join(os.environ.get("APPDATA", ""), "PrismLauncher", "instances",
                            inst, "minecraft", "logs", "latest.log")

    def resolve_ips(self, host):
        if not host:
            return set()
        if host != self._ips_host or time.time() - self._ips_time > 60:
            try:
                self._ips = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
            except OSError:
                pass
            self._ips_host = host
            self._ips_time = time.time()
        return self._ips

    @staticmethod
    def _scan_java_procs():
        """Only java.exe / javaw.exe processes, with their command line."""
        procs = {}
        try:
            for p in psutil.process_iter(["pid", "name"]):
                try:
                    name = p.info.get("name")
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
                if not isinstance(name, str):
                    continue
                if name.lower() not in ("java.exe", "javaw.exe"):
                    continue
                try:
                    cmdline = p.cmdline()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue
                if cmdline:
                    procs[p.info["pid"]] = " ".join(cmdline).lower()
        except Exception:
            pass
        return procs

    def poll(self):
        cfg = self.main_window.config
        clients = cfg.get("mc_clients") or []
        locations = cfg.get("mc_locations") or []
        if not clients:
            self.snapshot = []
            return

        port = int(cfg.get("mc_server_port") or 25565)
        host = (cfg.get("mc_server_host") or "").strip()
        ips = self.resolve_ips(host)
        self.server_label = f"Server: {host or 'any host'}:{port}"

        now = time.time()
        procs = self._scan_java_procs()

        # Only query the TCP table when java processes are actually running.
        established = set()
        if procs:
            try:
                for conn in psutil.net_connections(kind="tcp"):
                    if (conn.status == psutil.CONN_ESTABLISHED and conn.pid in procs and conn.raddr
                            and conn.raddr.port == port and (not ips or conn.raddr.ip in ips)):
                        established.add(conn.pid)
            except (psutil.AccessDenied, OSError):
                pass

        result = []
        for c in clients:
            name = str(c.get("name", "?"))
            key = str(c.get("match", "")).strip().lower()
            pids = [pid for pid, cl in procs.items() if key and key in cl]
            if not pids:
                state = "off"
            elif any(pid in established for pid in pids):
                state = "connected"
            else:
                state = "noconn"

            old = self._state.get(name)
            if old is None or old[0] != state:
                if old is not None:
                    logger.info(f"[Minecraft] {name}: {old[0]} -> {state}")
                self._state[name] = (state, now)

            tail = self._tails.setdefault(name, LogTail())
            if state == "off":
                tail.reset(None)
                loc = ""
            else:
                loc = tail.update(self.log_path(c), locations) or ""
                if state != "connected":
                    loc = ""

            prev = self._loc_state.get(name)
            if prev is None or prev != loc:
                if prev is not None:
                    logger.info(f"[Minecraft] {name}: location '{prev or '-'}' -> '{loc or '-'}'")
                self._loc_state[name] = loc

            result.append({
                "name": name,
                "match": key,
                "state": state,
                "location": loc,
                "since_text": fmt_since(now - self._state[name][1]),
            })
        self.snapshot = result

    def run(self):
        while self.running:
            try:
                self.poll()
            except Exception:
                if not self._warned:
                    logger.exception("[Minecraft] Error while checking clients")
                    self._warned = True
            interval = float(self.main_window.config.get("mc_poll_interval", 30))
            if self._stop_event.wait(max(1.0, interval)):
                break

    def stop(self):
        self.running = False
        self._stop_event.set()
        self.wait()


# -------------------------------------------------------------
# ROOM SENSOR (Smart Life / Tuya) over the local network
# -------------------------------------------------------------
PANEL_MODES = (
    ("auto", "Auto: sensor when all clients are offline"),
    ("minecraft", "Always Minecraft clients"),
    ("sensor", "Always room sensor"),
)


def find_devices_file(configured):
    if configured:
        return configured if os.path.isfile(configured) else None
    home = os.path.expanduser("~")
    for folder in (BASE_DIR, os.path.join(home, "SensorWidget"), home):
        path = os.path.join(folder, "devices.json")
        if os.path.isfile(path):
            return path
    return None


# -------------------------------------------------------------
# SENSOR HISTORY (one CSV file per day)
# -------------------------------------------------------------
HISTORY_DIR = os.path.join(BASE_DIR, "sensor_history")


class SensorHistory:
    """Stores readings in sensor_history/YYYY-MM-DD.csv (time, temperature, humidity)."""
    HEADER = "time,temperature_c,humidity_pct\n"

    def __init__(self, folder=HISTORY_DIR):
        self.folder = folder
        self._cache = {}          # day -> (file stamp, figures)
        self._series = {}         # day -> (file stamp, 5-minute points)

    def path_for(self, day):
        return os.path.join(self.folder, f"{day:%Y-%m-%d}.csv")

    def append(self, when, temp, hum):
        moment = datetime.fromtimestamp(when)
        os.makedirs(self.folder, exist_ok=True)
        path = self.path_for(moment.date())
        new = not os.path.exists(path)
        with open(path, "a", encoding="utf-8", newline="") as f:
            if new:
                f.write(self.HEADER)
            f.write(f"{moment:%H:%M:%S},{float(temp):.1f},{float(hum):.1f}\n")

    def days(self):
        """All days that have a file, oldest first."""
        try:
            names = os.listdir(self.folder)
        except OSError:
            return []
        found = []
        for name in names:
            if not name.lower().endswith(".csv"):
                continue
            try:
                found.append(datetime.strptime(name[:-4], "%Y-%m-%d").date())
            except ValueError:
                pass
        return sorted(found)

    def day_stats(self, day):
        """None, or (count, t_avg, t_min, t_max, h_avg, h_min, h_max) for the whole day."""
        try:
            info = os.stat(self.path_for(day))
        except OSError:
            return None
        stamp = (info.st_mtime_ns, info.st_size)
        cached = self._cache.get(day)
        if cached and cached[0] == stamp:
            return cached[1]
        rows = self.load(day)
        result = None
        if rows:
            temps, hums = [r[1] for r in rows], [r[2] for r in rows]
            result = (len(rows), sum(temps) / len(temps), min(temps), max(temps),
                      sum(hums) / len(hums), min(hums), max(hums))
        self._cache[day] = (stamp, result)
        return result

    def daily(self, end, span):
        """[(day, figures)], newest first, for the 'span' days up to 'end' (0 = everything)."""
        first = end - timedelta(days=min(span, 36500) - 1) if span > 0 else None
        result = []
        for day in reversed(self.days()):
            if day <= end and (first is None or day >= first):
                stats = self.day_stats(day)
                if stats:
                    result.append((day, stats))
        return result

    def series(self, day):
        """Averages per 5 minutes: [(seconds since midnight, temperature, humidity)]."""
        try:
            info = os.stat(self.path_for(day))
        except OSError:
            return []
        stamp = (info.st_mtime_ns, info.st_size)
        cached = self._series.get(day)
        if cached and cached[0] == stamp:
            return cached[1]
        buckets = {}
        for sec, temp, hum in self.load(day):
            buckets.setdefault(sec // 300, []).append((temp, hum))
        points = [(n * 300 + 150, round(sum(t for t, _ in v) / len(v), 2), round(sum(h for _, h in v) / len(v), 2))
                  for n, v in sorted(buckets.items())]
        self._series[day] = (stamp, points)
        return points

    def continuous(self):
        """(first day, number of days, points) with time in seconds since midnight of the first day."""
        days = [d for d in self.days() if d <= date.today() and self.series(d)]
        if not days:
            return None, 0, []
        first = days[0]
        points = [((d - first).days * 86400 + sec, temp, hum) for d in days for sec, temp, hum in self.series(d)]
        return first, (days[-1] - first).days + 1, points

    def load(self, day):
        """[(seconds since midnight, temperature, humidity)], sorted by time."""
        rows = []
        try:
            with open(self.path_for(day), "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        stamp, temp, hum = line.strip().split(",")
                        h, m, sec = (int(v) for v in stamp.split(":"))
                        rows.append((h * 3600 + m * 60 + sec, float(temp), float(hum)))
                    except ValueError:
                        continue          # header or half-written line
        except OSError:
            return []
        return sorted(rows)


def hourly_stats(rows):
    """24 buckets: None, or (count, t_avg, t_min, t_max, h_avg, h_min, h_max)."""
    buckets = [[] for _ in range(24)]
    for sec, temp, hum in rows:
        buckets[min(23, int(sec // 3600))].append((temp, hum))
    result = []
    for b in buckets:
        if not b:
            result.append(None)
            continue
        temps, hums = [t for t, _ in b], [h for _, h in b]
        result.append((len(b), sum(temps) / len(b), min(temps), max(temps),
                       sum(hums) / len(b), min(hums), max(hums)))
    return result


class SensorMonitor(QThread):
    """Reads temperature and humidity locally using tinytuya and devices.json."""
    TEMP_CODES = ("va_temperature", "temp_current")
    HUM_CODES = ("va_humidity", "humidity_value")

    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.running = True
        self.reading = None          # (temperature, humidity, timestamp)
        self.error = "Waiting for first reading..."
        self._address = None         # (device_id, ip, version)
        self._last_logged = None
        self._stop_event = threading.Event()
        self.history = SensorHistory()
        self._history_warned = False

    def _find_sensor(self):
        path = find_devices_file(str(self.main_window.config.get("sensor_devices_file") or "").strip())
        if not path:
            raise RuntimeError("devices.json not found")
        with open(path, "r", encoding="utf-8") as f:
            devices = json.load(f)
        for d in devices:
            numbers = {v.get("code"): k for k, v in (d.get("mapping") or {}).items()}
            temp = next((numbers[c] for c in self.TEMP_CODES if c in numbers), None)
            hum = next((numbers[c] for c in self.HUM_CODES if c in numbers), None)
            if temp and hum:
                return d, temp, hum
        for d in devices:
            if "t & h" in str(d.get("name", "")).lower():
                return d, "1", "2"
        raise RuntimeError("No sensor in devices.json")

    def poll(self):
        try:
            import tinytuya
        except ImportError:
            raise RuntimeError("Run: pip install tinytuya")
        device, temp_no, hum_no = self._find_sensor()
        if not self._address or self._address[0] != device["id"]:
            found = tinytuya.find_device(device["id"])
            if not found.get("ip"):
                raise RuntimeError("Sensor not found on network")
            self._address = (device["id"], found["ip"], float(found.get("version") or 3.3))
        _, ip, version = self._address
        sensor = tinytuya.Device(device["id"], ip, device["key"], version=version)
        sensor.set_socketTimeout(5)
        sensor.set_socketRetryLimit(1)
        reply = sensor.status()
        values = reply.get("dps", {}) if isinstance(reply, dict) else {}
        if temp_no not in values or hum_no not in values:
            self._address = None     # search again next time (the IP may have changed)
            raise RuntimeError("Sensor did not answer")
        divide = float(self.main_window.config.get("sensor_temp_divide") or 10)
        hum = values[hum_no]
        if hum > 100:
            hum = hum / 10
        self.reading = (values[temp_no] / divide, hum, time.time())
        self.error = ""
        self._record()

    def _record(self):
        if not self.main_window.config.get("sensor_history_enabled", True):
            return
        temp, hum, when = self.reading
        try:
            self.history.append(when, temp, hum)
            self._history_warned = False
        except (OSError, ValueError, TypeError) as e:
            if not self._history_warned:
                logger.warning(f"[Sensor] Saving history failed: {e}")
                self._history_warned = True

    def _needed(self):
        cfg = self.main_window.config
        if cfg.get("panel_mode") != "minecraft" or bool(cfg.get("sensor_replaces")):
            return True
        # For the history, also read when the sensor is not shown anywhere.
        return bool(cfg.get("sensor_history_enabled", True)) and find_devices_file(
            str(cfg.get("sensor_devices_file") or "").strip()) is not None

    def run(self):
        while self.running:
            if self._needed():
                try:
                    self.poll()
                except Exception as e:
                    self.error = str(e)
                    if self.error != self._last_logged:
                        logger.warning(f"[Sensor] {self.error}")
                self._last_logged = self.error
            # Short steps, so a mode change is noticed quickly.
            interval = max(10.0, float(self.main_window.config.get("sensor_poll_interval", 60)))
            waited = 0.0
            was_off = not self._needed()
            while self.running and waited < interval:
                if self._stop_event.wait(1.0):
                    return
                waited += 1.0
                if was_off and self._needed():
                    break

    def view(self):
        """(temperature text, humidity text, status text, fresh) for all views."""
        if not self.reading:
            return "--.- \u00b0C", "-- %", self.error, False
        temp, hum, when = self.reading
        stamp = time.strftime("%H:%M", time.localtime(when))
        status = f"Last reading {stamp}" + (f" - {self.error}" if self.error else "")
        return f"{temp:.1f} \u00b0C", f"{hum:.0f} %", status, not self.error

    def stop(self):
        self.running = False
        self._stop_event.set()
        self.wait()


def sensor_sizes(cfg):
    """Font sizes of the sensor view; the default sizes when 'big' is off."""
    if not cfg.get("sensor_big"):
        return {"temp": 44, "hum": 24, "info": 11, "lcd": 40}
    return {"temp": int(cfg.get("sensor_temp_size", 90)), "hum": int(cfg.get("sensor_hum_size", 52)),
            "info": int(cfg.get("sensor_info_size", 16)), "lcd": int(cfg.get("sensor_lcd_size", 60))}


def humidity_level(cfg, hum_text):
    """'good' (blue), 'warn' (yellow) or 'bad' (red) for a text such as '52 %'."""
    try:
        value = float(hum_text.split()[0])
    except (ValueError, IndexError):
        return "good"
    low = float(cfg.get("sensor_hum_good_min", 40))
    high = float(cfg.get("sensor_hum_good_max", 60))
    off = max(low - value, value - high, 0)
    if off == 0:
        return "good"
    return "warn" if off <= float(cfg.get("sensor_hum_margin", 10)) else "bad"


HUM_CSS = {"good": "#63b3ed", "warn": "#ecc94b", "bad": "#fc8181"}


def panel_view(main_window):
    """What the sixth panel shows: 'mc', 'sensor' or None (nothing)."""
    cfg = main_window.config
    mon = getattr(main_window, "mc_monitor", None)
    has_mc = bool(mon and cfg.get("mc_clients"))
    has_sensor = getattr(main_window, "sensor_monitor", None) is not None
    if "@mc" in (getattr(main_window, "replaced_id", ""), getattr(main_window, "clock_id", "")):
        return None                # the Minecraft panel has been replaced
    if getattr(main_window, "replaced_id", ""):
        # The sensor already has its own panel: the sixth panel is for Minecraft again.
        return "mc" if has_mc else None
    mode = cfg.get("panel_mode", "auto")
    if mode == "sensor":
        return "sensor"
    if mode == "minecraft":
        return "mc" if has_mc else None
    if not has_mc:
        return "sensor" if has_sensor else None
    snap = list(mon.snapshot)
    if snap and all(c["state"] == "off" for c in snap) and find_devices_file(
            str(cfg.get("sensor_devices_file") or "").strip()):
        return "sensor"
    return "mc"


# -------------------------------------------------------------
# CPU TEMPERATURE via HWiNFO64 (Gadget reporting in the registry)
# -------------------------------------------------------------
class CpuTempReader:
    """Reads the CPU temperature that HWiNFO64 writes to the registry (no time limit).

    Setup in HWiNFO64: in the Sensors window, enable "Report value in Gadget"
    for the CPU temperature (right-click the sensor) and make sure that
    Settings -> Gadget -> "Enable reporting to Gadget" is on.
    HWiNFO then puts the marked sensors in HKCU\\SOFTWARE\\HWiNFO64\\VSB
    (Sensor0/Label0/Value0/ValueRaw0, ...).

    Returns None when nothing is available (the screen then shows 'CPU --')."""
    REG_PATH = r"SOFTWARE\HWiNFO64\VSB"
    # Label preference order (substring match, lower case)
    PREFERRED = ("cpu package", "cpu (tctl/tdie)", "tctl/tdie", "cpu tctl", "cpu die", "core max", "cpu")

    def __init__(self):
        self._warned = False

    def read(self):
        try:
            return self.parse(self._read_registry())
        except Exception:
            if not self._warned:
                logger.exception("[SmartScreen] Reading the CPU temperature failed")
                self._warned = True
            return None

    def _read_registry(self):
        import winreg
        entries = []
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH)
        except OSError:
            return entries            # HWiNFO is not running, or Gadget reporting is off
        with key:
            i = 0
            while i < 256:
                try:
                    label = winreg.QueryValueEx(key, f"Label{i}")[0]
                except OSError:
                    break
                entry = {"label": str(label or ""), "sensor": "", "value": "", "raw": ""}
                for field, name in (("sensor", "Sensor"), ("value", "Value"), ("raw", "ValueRaw")):
                    try:
                        entry[field] = str(winreg.QueryValueEx(key, f"{name}{i}")[0] or "")
                    except OSError:
                        pass
                entries.append(entry)
                i += 1
        return entries

    @staticmethod
    def _to_float(text):
        m = re.search(r"-?\d+(?:[.,]\d+)?", text or "")
        return float(m.group(0).replace(",", ".")) if m else None

    @classmethod
    def parse(cls, entries):
        """Picks the best temperature from the sensors reported by HWiNFO."""
        temps = []
        for e in entries or []:
            shown = e.get("value", "").strip()
            if not shown.upper().endswith("C"):          # temperatures only (°C)
                continue
            val = cls._to_float(e.get("raw")) if e.get("raw") else None
            if val is None:
                val = cls._to_float(shown)
            if val is None or not (0.0 < val < 130.0):
                continue
            temps.append((e.get("label", "").lower(), e.get("sensor", "").lower(), val))
        if not temps:
            return None

        for key in cls.PREFERRED:
            hits = [v for label, sensor, v in temps if key in label or key in sensor]
            if hits:
                return max(hits)
        return temps[0][2]    # nothing recognisable: take the first reported temperature


def shared_pairs(cfg, known, blocked=()):
    """Valid shared panels as [(id_a, id_b)]; each service takes part at most once."""
    used, pairs = set(blocked), []
    for pair in cfg.get("shared_spots") or []:
        try:
            a, b = (str(v) for v in pair)
        except (TypeError, ValueError):
            continue
        if a != b and a in known and b in known and a not in used and b not in used:
            used.update((a, b))
            pairs.append((a, b))
    return pairs


# -------------------------------------------------------------
# TURING SMART SCREEN WORKER THREAD
# -------------------------------------------------------------
class SmartScreenWorker(QThread):
    # Cosmetic thread: never compete with the Qt UI or your services.
    LOW_PRIORITY = True

    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.running = True
        self.lcd = None
        self._fonts = {}
        self._cache = {}
        self._last_sig = None
        self._applied_brightness = None
        # _wake_event: signals the thread to wake up (both for stop and for
        # in-between updates such as the /screen toggle).
        self._wake_event = threading.Event()
        self._char_w_cache = {}   # (id(font), ch) -> width in pixels
        self._night_warned = False

    # ---- night mode ----
    def _is_night_time(self):
        """True if the current local time is within the night window."""
        cfg = self.main_window.config
        if not cfg.get("screen_night_enabled", False):
            return False
        try:
            start = datetime.strptime(str(cfg.get("screen_night_start", "23:00")), "%H:%M").time()
            end = datetime.strptime(str(cfg.get("screen_night_end", "07:00")), "%H:%M").time()
        except (ValueError, TypeError):
            if not self._night_warned:
                logger.warning("[SmartScreen] Invalid night mode times; night mode off")
                self._night_warned = True
            return False
        now = datetime.now().time()
        if start == end:
            # Ambiguous (0 or 24 hour window): treat as off.
            return False
        if start < end:
            # Same day (e.g. 10:00 to 18:00)
            return start <= now < end
        # Across midnight (e.g. 23:00 to 07:00)
        return now >= start or now < end

    def _compute_target_brightness(self):
        """Decide the target state from the manual override, night mode and setting.

        Priority (high to low):
          1. Manual override (via /screen on a phone)
          2. Night mode (bedtime)
          3. User setting (screen_brightness)"""

        cfg = self.main_window.config
        manual = str(cfg.get("screen_manual_state") or "").lower()
        brightness = max(0, min(100, int(cfg.get("screen_brightness", 30))))

        if manual == "off":
            return 0
        if manual == "on":
            # If the slider is at 0, use a sensible fallback so that
            # "TURN ON" actually does something.
            return brightness if brightness > 0 else 30
        if self._is_night_time():
            return 0
        return brightness

    def request_update(self):
        """Called from the web thread to wake the worker immediately."""
        self._wake_event.set()

    def connect_lcd(self, verbose=True):
        try:
            self.lcd = SafeLcdCommRevA(com_port="AUTO", display_width=SCR_W, display_height=SCR_H)
            self.lcd.InitializeComm()
            self._applied_brightness = None
            self.apply_brightness()
            self.lcd.SetOrientation(orientation=Orientation.LANDSCAPE)
            self._last_sig = None
            self._cache.clear()
            self._char_w_cache.clear()
            logger.info("[SmartScreen] Screen connected.")
            return True
        except Exception:
            if verbose:
                logger.exception("[SmartScreen] Error while initialising the LCD screen")
            self.lcd = None
            return False

    def disconnect_lcd(self):
        if self.lcd is not None:
            try:
                close = getattr(self.lcd, "closeSerial", None)
                if close:
                    close()
            except Exception:
                pass
        self.lcd = None

    def apply_brightness(self):
        """Apply brightness from the manual override, night mode and user setting.

        Returns True when the screen has just 'woken up' (0 to non-zero),
        so the caller can force a full redraw."""

        target = self._compute_target_brightness()

        if target == self._applied_brightness:
            return False

        was_off = (self._applied_brightness == 0)
        try:
            self.lcd.SetBrightness(level=target)
        except Exception:
            logger.exception("[SmartScreen] Could not change the brightness")
            return False
        self._applied_brightness = target

        if was_off and target != 0:
            logger.info(f"[SmartScreen] Screen on, brightness {target}%")
            return True
        if not was_off and target == 0:
            logger.info("[SmartScreen] Screen off (brightness 0)")
        return False

    def run(self):
        if not TURING_AVAILABLE:
            return

        if self.LOW_PRIORITY:
            try:
                k32 = ctypes.windll.kernel32
                k32.GetCurrentThread.restype = ctypes.c_void_p
                k32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
                k32.SetThreadPriority.restype = ctypes.c_int
                # THREAD_PRIORITY_LOWEST = -2
                k32.SetThreadPriority(k32.GetCurrentThread(), -2)
            except Exception:
                pass

        warned = False
        errors = 0
        while self.running:
            if self.lcd is None:
                if self.connect_lcd(verbose=not warned):
                    warned = False
                    errors = 0
                else:
                    warned = True
                    self._sleep(5)
                    continue

            try:
                woke_up = self.apply_brightness()
                if woke_up:
                    # Full redraw on waking (night mode over, or /screen toggle)
                    self._cache.clear()
                    self._last_sig = None
                if self._applied_brightness != 0:
                    self.update_display()
                errors = 0
            except Exception:
                errors += 1
                if errors == 1:
                    logger.exception("[SmartScreen] Error during LCD update")
                if errors >= 3:
                    logger.error("[SmartScreen] Repeated errors, reconnecting...")
                    self.disconnect_lcd()
                    errors = 0

            interval = float(self.main_window.config.get("screen_interval", 20))
            self._sleep(max(1.0, interval))

        try:
            self.show_closed_frame()
        except Exception:
            pass

    def _sleep(self, seconds):
        # Interrupted early by stop() or request_update().
        if self._wake_event.wait(seconds):
            self._wake_event.clear()

    def font(self, kind, size):
        path = resolve_font_path(self.main_window.config, kind)
        key = (path, size)
        f = self._fonts.get(key)
        if f is None:
            try:
                f = ImageFont.truetype(path, size)
            except Exception:
                logger.error(f"[SmartScreen] Could not load the font: {path} (terugval op standaardfont)")
                f = ImageFont.load_default()
            self._fonts[key] = f
        return f

    def blit(self, img, x, y):
        if hasattr(self.lcd, "DisplayPILImage"):
            self.lcd.DisplayPILImage(img, x=x, y=y)
        else:
            path = os.path.join(tempfile.gettempdir(), "turing_tile.png")
            img.save(path)
            self.lcd.DisplayBitmap(path, x=x, y=y)

    def put(self, key, value, builder, x, y):
        if self._cache.get(key) == value:
            return
        self.blit(builder(), x, y)
        self._cache[key] = value

    @staticmethod
    def card_origin(idx):
        col = idx % 2
        row = idx // 2
        return GRID_X0 + col * (CARD_W + COL_GAP), GRID_Y0 + row * ROW_PITCH

    def draw_static(self, cards, mc_idx=None, view="mc"):
        img = Image.new("RGB", (SCR_W, SCR_H), SC_BG)
        d = ImageDraw.Draw(img)

        d.text((16, 8), "CONSOLE", font=self.font(FONT_BOLD, 24), fill=SC_TEXT)
        d.text((16, 40), "Live process monitoring", font=self.font(FONT_REGULAR, 13), fill=SC_SUB)
        d.line((12, HEADER_H, SCR_W - 12, HEADER_H), fill=SC_BORDER, width=1)

        f_name = self.font(FONT_BOLD, 20)
        f_desc = self.font(FONT_REGULAR, 13)

        for idx, c in enumerate(cards[:SCREEN_MAX_CARDS]):
            x, y = self.card_origin(idx)
            d.rounded_rectangle((x, y, x + CARD_W - 1, y + CARD_H - 1), radius=8, fill=SC_CARD, outline=SC_BORDER)

            if c.get("shared"):
                d.line((x + 12, y + 62, x + CARD_W - 13, y + 62), fill=SC_BORDER, width=1)
                for n, m in enumerate(c["shared"]):
                    top = y + 10 + n * 60
                    d.text((x + 18, top), fit_text(d, m["name"], f_name, CARD_W - 18 - 150), font=f_name, fill=SC_TEXT)
                    d.text((x + 18, top + 27), fit_text(d, m["desc"], f_desc, CARD_W - 18 - 150),
                           font=f_desc, fill=SC_SUB)
                continue

            name = fit_text(d, c["name"], f_name, CARD_W - 18 - 150)
            d.text((x + 18, y + 12), name, font=f_name, fill=SC_TEXT)
            desc = fit_text(d, c["desc"], f_desc, CARD_W - 36)
            d.text((x + 18, y + 40), desc, font=f_desc, fill=SC_SUB)

        if mc_idx is not None:
            x, y = self.card_origin(mc_idx)
            d.rounded_rectangle((x, y, x + CARD_W - 1, y + CARD_H - 1), radius=8, fill=SC_CARD, outline=SC_BORDER)
            title = "Room Sensor" if view == "sensor" else "Minecraft Clients"
            d.text((x + 18, y + 12), title, font=f_name, fill=SC_TEXT)

        self.blit(img, 0, 0)

    def build_clock(self, now):
        # HH:MM only (or optionally HH:MM:SS), never seconds by default.
        if self.main_window.config.get("screen_clock_seconds", False):
            time_text = now.strftime("%H:%M:%S")
        else:
            time_text = now.strftime("%H:%M")
        img = Image.new("RGB", (190, 48), SC_BG)
        d = ImageDraw.Draw(img)
        text_right(d, 190, 0, time_text, self.font(FONT_BOLD, 26), SC_TEXT)
        text_right(d, 190, 31, now.strftime("%a %d %b %Y"), self.font(FONT_REGULAR, 13), SC_SUB)
        return img

    def build_summary(self, online, total):
        img = Image.new("RGB", (190, 32), SC_BG)
        d = ImageDraw.Draw(img)
        if total == 0:
            bg, fg, label = SC_NEUTRAL_BG, SC_SUB, "NO SERVICES"
        elif online == total:
            bg, fg, label = SC_GREEN_BG, SC_GREEN, f"{online} / {total} ONLINE"
        elif online == 0:
            bg, fg, label = SC_RED_BG, SC_RED, f"{online} / {total} ONLINE"
        else:
            bg, fg, label = SC_AMBER_BG, SC_AMBER, f"{online} / {total} ONLINE"
        d.rounded_rectangle((0, 0, 189, 31), radius=16, fill=bg)
        d.ellipse((14, 11, 24, 21), fill=fg)
        d.text((34, 6), label, font=self.font(FONT_BOLD, 15), fill=fg)
        return img

    def build_cpu_temp(self, temp):
        """Badge with the CPU temperature: green < 70 C, orange < 85 C, red above."""
        img = Image.new("RGB", (134, 32), SC_BG)
        d = ImageDraw.Draw(img)
        if temp is None:
            bg, fg, label = SC_NEUTRAL_BG, SC_SUB, "CPU --"
        else:
            if temp < 70:
                bg, fg = SC_GREEN_BG, SC_GREEN
            elif temp < 85:
                bg, fg = SC_AMBER_BG, SC_AMBER
            else:
                bg, fg = SC_RED_BG, SC_RED
            label = f"CPU {temp:.0f}\u00b0C"
        d.rounded_rectangle((0, 0, 133, 31), radius=16, fill=bg)
        d.ellipse((14, 11, 24, 21), fill=fg)
        d.text((34, 6), label, font=self.font(FONT_BOLD, 15), fill=fg)
        return img

    def build_mode_badge(self):
        """Small badge in the header that shows the screen mode.

        - AUTO     automatic (night mode + brightness slider active)
        - MAN ON   forced on manually (via /screen on a phone)
        - MAN OFF  forced off manually (via /screen on a phone)"""

        manual = str(self.main_window.config.get("screen_manual_state") or "").lower()
        if manual == "on":
            bg, fg, label = SC_AMBER_BG, SC_AMBER, "MAN ON"
        elif manual == "off":
            bg, fg, label = SC_RED_BG, SC_RED, "MAN OFF"
        else:
            bg, fg, label = SC_NEUTRAL_BG, SC_BLUE, "AUTO"

        img = Image.new("RGB", (88, 28), SC_BG)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((0, 0, 87, 27), radius=14, fill=bg)
        d.ellipse((8, 9, 18, 19), fill=fg)
        d.text((24, 6), label, font=self.font(FONT_BOLD, 13), fill=fg)
        return img

    def build_badge(self, running):
        img = Image.new("RGB", (122, 28), SC_CARD)
        d = ImageDraw.Draw(img)
        bg, fg, label = (SC_GREEN_BG, SC_GREEN, "RUNNING") if running else (SC_RED_BG, SC_RED, "OFFLINE")
        d.rounded_rectangle((0, 0, 121, 27), radius=14, fill=bg)
        d.ellipse((12, 9, 22, 19), fill=fg)
        d.text((32, 6), label, font=self.font(FONT_BOLD, 13), fill=fg)
        return img

    @staticmethod
    def hex_rgb(h):
        return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))

    def build_logs(self, lines, running):
        w, h = CARD_W - 24, 56
        img = Image.new("RGB", (w, h), SC_CARD)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=5, fill=SC_LOG_BG, outline=SC_LOG_BORDER)
        font = self.font(FONT_MONO, 12)

        if not lines:
            msg = "No output yet..." if running else "Offline"
            d.text((8, 6), msg, font=font, fill=SC_MUTED)
            return img

        rows = []
        for segs in lines:
            low = "".join(t for t, _ in segs).lower()
            if any(k in low for k in ("error", "fail", "exception", "traceback", "fatal")):
                base = SC_RED
            elif "warn" in low:
                base = SC_AMBER
            else:
                base = SC_LOG_TEXT

            conv = [(t, base if c.lower() == DEFAULT_FG else self.hex_rgb(c)) for t, c in segs]
            rows.extend(wrap_segments(d, conv, font, w - 16, self._char_w_cache))

        for i, row in enumerate(rows[-LOG_LINES_ON_SCREEN:]):
            x = 8
            for text, color in row:
                d.text((x, 5 + i * 16), text, font=font, fill=color)
                x += d.textlength(text, font=font)
        return img

    def build_mc_head(self, connected, total):
        img = Image.new("RGB", (122, 28), SC_CARD)
        d = ImageDraw.Draw(img)
        if connected == total:
            bg, fg = SC_GREEN_BG, SC_GREEN
        elif connected == 0:
            bg, fg = SC_RED_BG, SC_RED
        else:
            bg, fg = SC_AMBER_BG, SC_AMBER
        d.rounded_rectangle((0, 0, 121, 27), radius=14, fill=bg)
        d.ellipse((12, 9, 22, 19), fill=fg)
        d.text((32, 6), f"{connected} / {total} ONLINE", font=self.font(FONT_BOLD, 13), fill=fg)
        return img

    def build_mc_tile(self, name, state, loc=""):
        w, h = 177, 34
        img = Image.new("RGB", (w, h), SC_CARD)
        d = ImageDraw.Draw(img)
        bg, fg, label = {
            "connected": (SC_GREEN_BG, SC_GREEN, "ONLINE"),
            "noconn":    (SC_AMBER_BG, SC_AMBER, "NO SRV"),
            "off":        (SC_RED_BG, SC_RED, "OFF"),
        }[state]
        if state == "connected" and loc:
            label = loc.upper()[:9]
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=6, fill=bg)
        d.ellipse((10, 12, 20, 22), fill=fg)
        f_label = self.font(FONT_BOLD, 11)
        lw = d.textlength(label, font=f_label)
        d.text((w - 10 - lw, 10), label, font=f_label, fill=fg)
        f_name = self.font(FONT_BOLD, 13)
        d.text((28, 8), fit_text(d, name, f_name, w - 28 - 10 - lw - 6), font=f_name, fill=SC_TEXT)
        return img

    def build_sensor_head(self, fresh):
        img = Image.new("RGB", (122, 28), SC_CARD)
        d = ImageDraw.Draw(img)
        bg, fg, label = (SC_GREEN_BG, SC_GREEN, "LIVE") if fresh else (SC_AMBER_BG, SC_AMBER, "NO DATA")
        d.rounded_rectangle((0, 0, 121, 27), radius=14, fill=bg)
        d.ellipse((12, 9, 22, 19), fill=fg)
        d.text((32, 6), label, font=self.font(FONT_BOLD, 13), fill=fg)
        return img

    @staticmethod
    def draw_droplet(d, x, cy, height, fill):
        """Water drop `height` px tall, left edge at x, vertically centred on cy."""
        r = height * 0.32
        cx, top = x + r, cy - height / 2
        bottom_y = top + height - r          # centre of the round bottom
        d.ellipse((cx - r, bottom_y - r, cx + r, bottom_y + r), fill=fill)
        dist = bottom_y - top
        ty = bottom_y - r * r / dist         # tangent points of the sides
        tx = r * (1 - (r / dist) ** 2) ** 0.5
        d.polygon([(cx, top), (cx + tx, ty), (cx - tx, ty)], fill=fill)

    def temp_color(self):
        return self.hex_rgb(self.main_window.config.get("sensor_temp_color", "#f7fafc"))

    def hum_color(self, hum):
        return {"good": SC_BLUE, "warn": SC_AMBER, "bad": SC_RED}[humidity_level(self.main_window.config, hum)]

    def build_sensor_body(self, temp, hum, status):
        cfg = self.main_window.config
        show_status = not cfg.get("sensor_big") or cfg.get("sensor_lcd_status", True)
        w, h = CARD_W - 24, 80
        img = Image.new("RGB", (w, h), SC_CARD)
        d = ImageDraw.Draw(img)
        size = sensor_sizes(cfg)["lcd"]
        max_h = 58 if show_status else 76
        size = min(size, max_h)
        # Shrink until temperature and humidity fit side by side.
        while size > 20:
            font = self.font(FONT_BOLD, size)
            if d.textlength(temp, font=font) + d.textlength(hum, font=font) + size * 0.7 + 30 <= w:
                break
            size -= 2
        font = self.font(FONT_BOLD, size)
        mid = max_h // 2
        d.text((6, mid), temp, font=font, fill=self.temp_color(), anchor="lm")
        color = self.hum_color(hum)
        d.text((w - 6, mid), hum, font=font, fill=color, anchor="rm")
        drop_h = size * 0.8
        drop_x = w - 6 - d.textlength(hum, font=font) - 8 - drop_h * 0.64
        self.draw_droplet(d, drop_x, mid, drop_h, color)
        if show_status:
            f_status = self.font(FONT_REGULAR, 12)
            d.text((6, 63), fit_text(d, status, f_status, w - 12), font=f_status, fill=SC_SUB)
        return img

    def fit_font(self, d, text, size, max_w, kind=FONT_BOLD):
        font = self.font(kind, size)
        while size > 10 and d.textlength(text, font=font) > max_w:
            size -= 2
            font = self.font(kind, size)
        return font

    def clock_settings(self):
        cfg = self.main_window.config
        return (bool(cfg.get("clock_lcd_date", True)),
                int(cfg.get("clock_lcd_size", 96)), int(cfg.get("clock_lcd_date_size", 17)),
                int(cfg.get("clock_full_size", 290)), int(cfg.get("clock_full_date_size", 40)),
                str(cfg.get("clock_time_color", "#f7fafc")), str(cfg.get("clock_date_color", "#a0aec0")))

    def build_clock_body(self, time_text, date_text):
        show_date, size, date_size, _, _, color, date_color = self.clock_settings()
        w, h = CARD_W - 4, CARD_H - 4          # the clock uses the whole panel
        img = Image.new("RGB", (w, h), SC_CARD)
        d = ImageDraw.Draw(img)
        date_h = date_size + 8 if show_date else 0
        area = h - date_h
        font = self.fit_font(d, time_text, min(size, int(area / 0.8)), w - 16)
        d.text((w / 2, area / 2), time_text, font=font, fill=self.hex_rgb(color), anchor="mm")
        if show_date:
            d.text((w / 2, h - date_h / 2 - 2), date_text, fill=self.hex_rgb(date_color), anchor="mm",
                   font=self.fit_font(d, date_text, date_size, w - 16, FONT_REGULAR))
        return img

    def build_clock_full(self, time_text, date_text):
        show_date, _, _, size, date_size, color, date_color = self.clock_settings()
        img = Image.new("RGB", (SCR_W, SCR_H), SC_BG)
        d = ImageDraw.Draw(img)
        font = self.fit_font(d, time_text, size, SCR_W - 30)
        d.text((SCR_W / 2, 210 if show_date else SCR_H / 2), time_text, font=font,
               fill=self.hex_rgb(color), anchor="mm")
        if show_date:
            d.text((SCR_W / 2, 405), date_text, fill=self.hex_rgb(date_color), anchor="mm",
                   font=self.fit_font(d, date_text, date_size, SCR_W - 30, FONT_REGULAR))
        return img

    def build_sensor_full(self, temp, hum, status, clock):
        cfg = self.main_window.config
        img = Image.new("RGB", (SCR_W, SCR_H), SC_BG)
        d = ImageDraw.Draw(img)

        def centered(y, text, kind, size, fill):
            font = self.font(kind, size)
            while size > 14 and d.textlength(text, font=font) > SCR_W - 40:
                size -= 4
                font = self.font(kind, size)
            d.text((SCR_W / 2, y), text, font=font, fill=fill, anchor="mm")

        d.text((20, 16), "Room Sensor", font=self.font(FONT_BOLD, 26), fill=SC_SUB)
        d.text((SCR_W - 20, 16), clock, font=self.font(FONT_BOLD, 30), fill=SC_TEXT, anchor="ra")
        centered(190, temp, FONT_BOLD, 190, self.temp_color())
        f_hum = self.font(FONT_BOLD, 80)
        drop_h, gap = 72, 18
        left = (SCR_W - (drop_h * 0.64 + gap + d.textlength(hum, font=f_hum))) / 2
        color = self.hum_color(hum)
        self.draw_droplet(d, left, 345, drop_h, color)
        d.text((left + drop_h * 0.64 + gap, 345), hum, font=f_hum, fill=color, anchor="lm")
        if cfg.get("sensor_lcd_status", True):
            centered(445, status, FONT_REGULAR, 20, SC_SUB)
        return img

    def update_display(self):
        if not self.lcd:
            return

        snap = getattr(self.main_window, "screen_snapshot", None) or {"cards": []}
        cards = snap["cards"][:SCREEN_MAX_CARDS]

        mon = getattr(self.main_window, "mc_monitor", None)
        mc = list(mon.snapshot)[:4] if mon else []
        view = panel_view(self.main_window)
        if (view == "sensor" and self.main_window.config.get("sensor_big")
                and self.main_window.config.get("sensor_lcd_full")):
            if self._last_sig != "sensorfull":
                self._last_sig = "sensorfull"
                self._cache.clear()
            temp, hum, status, _ = self.main_window.sensor_monitor.view()
            clock = datetime.now().strftime("%H:%M")
            show = bool(self.main_window.config.get("sensor_lcd_status", True))
            self.put("sensorfull", (temp, hum, status, clock, show, self.hum_color(hum), self.temp_color()),
                     lambda: self.build_sensor_full(temp, hum, status, clock), 0, 0)
            return
        cfg_full = self.main_window.config
        if cfg_full.get("clock_lcd_full") and any(c.get("clock") for c in cards):
            if self._last_sig != "clockfull":
                self._last_sig = "clockfull"
                self._cache.clear()
            time_text, date_text = clock_texts(cfg_full)
            self.put("clockfull", (time_text, date_text) + self.clock_settings(),
                     lambda: self.build_clock_full(time_text, date_text), 0, 0)
            return
        visible = view == "sensor" or (view == "mc" and mc)
        mc_idx = next((i for i, c in enumerate(cards) if c.get("mc")), None) if visible else None

        cfg = self.main_window.config
        sig = (
            tuple((c["name"], c["desc"]) for c in cards),
            tuple((m["name"], m["desc"]) for c in cards for m in c.get("shared", ())),
            tuple(resolve_font_path(cfg, k) for k in (FONT_REGULAR, FONT_BOLD, FONT_MONO)),
            mc_idx,
            view,
            self.clock_settings(),
            cfg.get("sensor_temp_color"),
            tuple(sensor_sizes(cfg).values()),
            bool(cfg.get("sensor_lcd_status", True)),
            tuple(cfg.get(k) for k in ("sensor_hum_good_min", "sensor_hum_good_max", "sensor_hum_margin")),
        )
        if sig != self._last_sig:
            self.draw_static(cards, mc_idx, view)
            self._last_sig = sig
            self._cache.clear()

        now = datetime.now()
        services = [m for c in cards if not (c.get("sensor") or c.get("clock") or c.get("mc"))
                    for m in c.get("shared", [c])]
        online = sum(1 for c in services if c["running"])

        # ---- Clock: HH:MM by default; the cache only expires when the minute (or day) changes.
        clock_fmt = "%H:%M:%S" if cfg.get("screen_clock_seconds", False) else "%H:%M"
        clock_sig = now.strftime(clock_fmt) + "|" + now.strftime("%d%m%Y")
        self.put("clock", clock_sig,
                 lambda: self.build_clock(now), SCR_W - 12 - 190, 8)
        self.put("summary", (online, len(services)),
                 lambda: self.build_summary(online, len(services)), 310, 16)

        # ---- CPU temperature (to the right of the title).
        cpu_temp = getattr(self.main_window, "cpu_temp", None)
        cpu_sig = "--" if cpu_temp is None else round(cpu_temp)   # never None: put() treats None as "already drawn"
        self.put("cputemp", cpu_sig,
                 lambda: self.build_cpu_temp(cpu_temp), 168, 16)

        # ---- Mode badge (AUTO / MAN ON / MAN OFF), directly in the header.
        manual_state = str(cfg.get("screen_manual_state") or "").lower()
        self.put("mode_badge", manual_state,
                 lambda: self.build_mode_badge(), 505, 18)

        for idx, c in enumerate(cards):
            x, y = self.card_origin(idx)
            if c.get("mc"):
                continue
            if c.get("shared"):
                for n, m in enumerate(c["shared"]):
                    self.put(("badge", idx, n), m["running"],
                             lambda r=m["running"]: self.build_badge(r),
                             x + CARD_W - 12 - 122, y + 18 + n * 60)
                continue
            if c.get("clock"):
                time_text, date_text = clock_texts(cfg)
                self.put(("clockbody", idx), (time_text, date_text),
                         lambda t=time_text, d=date_text: self.build_clock_body(t, d), x + 2, y + 2)
                continue
            if c.get("sensor"):
                temp, hum, status, fresh = self.main_window.sensor_monitor.view()
                self.put("sensorhead", fresh, lambda: self.build_sensor_head(fresh),
                         x + CARD_W - 12 - 122, y + 12)
                self.put("sensorbody", (temp, hum, status),
                         lambda: self.build_sensor_body(temp, hum, status), x + 12, y + 42)
                continue
            running = c["running"]

            self.put(("badge", idx), running,
                     lambda r=running: self.build_badge(r),
                     x + CARD_W - 12 - 122, y + 12)

            logs = tuple(tuple(seg) for seg in c["logs"])
            self.put(("logs", idx), (logs, running),
                     lambda l=logs, r=running: self.build_logs(l, r),
                     x + 12, y + 62)

        if mc_idx is not None and view == "sensor":
            x, y = self.card_origin(mc_idx)
            temp, hum, status, fresh = self.main_window.sensor_monitor.view()
            self.put("sensorhead", fresh, lambda: self.build_sensor_head(fresh),
                     x + CARD_W - 12 - 122, y + 12)
            self.put("sensorbody", (temp, hum, status),
                     lambda: self.build_sensor_body(temp, hum, status), x + 12, y + 42)
        elif mc_idx is not None:
            x, y = self.card_origin(mc_idx)
            connected = sum(1 for c in mc if c["state"] == "connected")
            self.put("mchead", (connected, len(mc)),
                     lambda: self.build_mc_head(connected, len(mc)),
                     x + CARD_W - 12 - 122, y + 12)
            for i, c in enumerate(mc):
                tx = x + 12 + (i % 2) * 181
                ty = y + 46 + (i // 2) * 38
                self.put(("mctile", i), (c["name"], c["state"], c["location"]),
                         lambda c=c: self.build_mc_tile(c["name"], c["state"], c["location"]),
                         tx, ty)

    def show_closed_frame(self):
        if not self.lcd:
            return
        img = Image.new("RGB", (SCR_W, SCR_H), SC_BG)
        d = ImageDraw.Draw(img)
        f1 = self.font(FONT_BOLD, 32)
        f2 = self.font(FONT_REGULAR, 16)
        t1, t2 = "DASHBOARD OFFLINE", "Start the Operations Command Console to connect"
        d.text(((SCR_W - d.textlength(t1, font=f1)) / 2, 200), t1, font=f1, fill=SC_RED)
        d.text(((SCR_W - d.textlength(t2, font=f2)) / 2, 248), t2, font=f2, fill=SC_SUB)
        self.blit(img, 0, 0)

    def stop(self):
        self.running = False
        self._wake_event.set()
        self.wait()

# -------------------------------------------------------------
# SYSTEM CONFIGURATION AND LOGGING SETUP
# -------------------------------------------------------------
APP_LOG_FILE = _early_setting("app_log_file", DEFAULT_APP_LOG_FILE)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

class LogEmitter(QObject):
    log_signal = pyqtSignal(str)

log_emitter = LogEmitter()

class QtLogHandler(logging.Handler):
    def emit(self, record):
        try:
            msg = self.format(record)
            log_emitter.log_signal.emit(msg)
        except Exception:
            pass

logger = logging.getLogger("ServerManagerApp")
logger.setLevel(logging.INFO)

try:
    os.makedirs(os.path.dirname(APP_LOG_FILE) or BASE_DIR, exist_ok=True)
    file_handler = logging.FileHandler(APP_LOG_FILE, encoding="utf-8")
except Exception:
    APP_LOG_FILE = DEFAULT_APP_LOG_FILE
    file_handler = logging.FileHandler(APP_LOG_FILE, encoding="utf-8")
file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S"))
logger.addHandler(file_handler)

qt_handler = QtLogHandler()
qt_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%H:%M:%S"))
logger.addHandler(qt_handler)

logger.info("=== Operations Command Console Started ===")
if TURING_AVAILABLE:
    logger.info("[SmartScreen] Library loaded (%s).", "built-in" if TURING_LIB_PATH == BUNDLED_TURING_PATH else "external folder")
else:
    logger.info("[SmartScreen] Library not available; screen output is disabled.")

ANSI_ESCAPE_RE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

# -------------------------------------------------------------
# ANSI COLOR SUPPORT (SGR sequences -> Qt colors)
# -------------------------------------------------------------
DEFAULT_FG = "#e2e8f0"
TIMESTAMP_FG = "#64748b"
TERMINAL_BG = "#10141d"

ANSI_TOKEN_RE = re.compile(r'\x1B\[([0-?]*)([ -/]*)([@-~])|\x1B[@-Z\\-_]')
ANSI_PARTIAL_RE = re.compile(r'\x1B(?:\[[0-?]*[ -/]*)?$')

ANSI_NORMAL = ["#4a5568", "#f56565", "#48bb78", "#ecc94b", "#63b3ed", "#b794f4", "#4fd1c5", "#e2e8f0"]
ANSI_BRIGHT = ["#718096", "#fc8181", "#68d391", "#faf089", "#90cdf4", "#d6bcfa", "#81e6d9", "#ffffff"]

def xterm256_to_hex(n: int) -> str:
    n = max(0, min(255, n))
    if n < 8:
        return ANSI_NORMAL[n]
    if n < 16:
        return ANSI_BRIGHT[n - 8]
    if n < 232:
        n -= 16
        levels = [0, 95, 135, 175, 215, 255]
        return "#{:02x}{:02x}{:02x}".format(levels[n // 36], levels[(n // 6) % 6], levels[n % 6])
    v = 8 + 10 * (n - 232)
    return "#{:02x}{:02x}{:02x}".format(v, v, v)

def blend_hex(fg: str, bg: str, amount: float) -> str:
    f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#{:02x}{:02x}{:02x}".format(*[int(f[i] + (b[i] - f[i]) * amount) for i in range(3)])

def new_ansi_state():
    return {"fg": None, "bold": False, "dim": False}

def apply_sgr(state: dict, params: str):
    if not params:
        codes = [0]
    else:
        codes = [int(p) if p.isdigit() else 0 for p in re.split(r'[;:]', params)]

    i = 0
    while i < len(codes):
        c = codes[i]
        if c == 0:
            state.update(new_ansi_state())
        elif c == 1:
            state["bold"] = True
        elif c == 2:
            state["dim"] = True
        elif c == 22:
            state["bold"] = False
            state["dim"] = False
        elif 30 <= c <= 37:
            state["fg"] = ANSI_NORMAL[c - 30]
        elif c == 39:
            state["fg"] = None
        elif 90 <= c <= 97:
            state["fg"] = ANSI_BRIGHT[c - 90]
        elif c == 38 or c == 48:
            if i + 1 < len(codes) and codes[i + 1] == 5 and i + 2 < len(codes):
                if c == 38:
                    state["fg"] = xterm256_to_hex(codes[i + 2])
                i += 2
            elif i + 1 < len(codes) and codes[i + 1] == 2 and i + 4 < len(codes):
                if c == 38:
                    r, g, b = (max(0, min(255, v)) for v in codes[i + 2:i + 5])
                    state["fg"] = "#{:02x}{:02x}{:02x}".format(r, g, b)
                i += 4
        i += 1

def state_to_style(state: dict):
    color = state["fg"] or DEFAULT_FG
    if state["dim"]:
        color = blend_hex(color, TERMINAL_BG, 0.45)
    return color, state["bold"]

# -------------------------------------------------------------
# FAST C-LEVEL PORT LOOKUP
# -------------------------------------------------------------
# Optimisation: define the struct once at module level instead of per call.
class MIB_TCPROW_OWNER_PID(ctypes.Structure):
    _fields_ = [
        ("dwState", wintypes.DWORD),
        ("dwLocalAddr", wintypes.DWORD),
        ("dwLocalPort", wintypes.DWORD),
        ("dwRemoteAddr", wintypes.DWORD),
        ("dwRemotePort", wintypes.DWORD),
        ("dwOwningPid", wintypes.DWORD),
    ]


def get_pids_for_port(target_port: int):
    pids = []
    try:
        iphlpapi = ctypes.windll.iphlpapi
        buf_size = wintypes.DWORD(0)

        iphlpapi.GetExtendedTcpTable(None, ctypes.byref(buf_size), False, 2, 5, 0)

        for _ in range(3):
            buf = ctypes.create_string_buffer(buf_size.value)
            status = iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(buf_size), False, 2, 5, 0)
            if status == 0:
                num_entries = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD)).contents.value
                offset = ctypes.sizeof(wintypes.DWORD)
                row_size = ctypes.sizeof(MIB_TCPROW_OWNER_PID)

                for _ in range(num_entries):
                    row = MIB_TCPROW_OWNER_PID.from_buffer_copy(buf[offset:offset+row_size])
                    port = ((row.dwLocalPort >> 8) & 0xFF) | ((row.dwLocalPort & 0xFF) << 8)
                    if port == target_port and row.dwState == 2:
                        if row.dwOwningPid > 4 and row.dwOwningPid not in pids:
                            pids.append(row.dwOwningPid)
                    offset += row_size
                break
            elif status == 122:
                continue
            else:
                break
    except Exception as e:
        logger.error(f"TCP Table lookup failed for port {target_port}: {e}")
    return pids

CONFIG_VERSION = 2

DEFAULT_CONFIG = {
    "config_version": CONFIG_VERSION,
    "font_size": 10,
    "font_family": "Consolas",
    "auto_scroll": True,
    "timestamps": True,
    "confirm_stop": False,
    "kill_timeout_ms": 1500,
    "window_opacity": 100,
    "clear_on_start": False,
    "beep_on_crash": True,
    "auto_restart_crashes": False,
    "max_log_lines": 2500,
    "ansi_colors": True,
    "default_log_dir": os.path.join(BASE_DIR, "logs"),
    "screen_interval": 20,
    "screen_brightness": 30,
    "screen_clock_seconds": False,
    "screen_night_enabled": False,
    "screen_night_start": "23:00",
    "screen_night_end": "07:00",
    "screen_manual_state": "",   # "" = auto, "on" = forced on, "off" = forced off
    "turing_lib_path": "",          # empty = built-in (exe) or the folder next to the app
    "app_log_file": DEFAULT_APP_LOG_FILE,
    "font_regular": "",
    "font_bold": "",
    "font_mono": "",
    "mc_server_host": "",
    "mc_server_port": 25565,
    "mc_poll_interval": 30,
    "mc_clients": [],      # add your own in Settings -> Minecraft
    "mc_locations": [],
    "screen_page_seconds": 8,
    "panel_mode": "auto",          # auto / minecraft / sensor
    "sensor_devices_file": "",     # empty = find devices.json automatically
    "sensor_poll_interval": 60,
    "sensor_history_enabled": True,   # keep readings in the sensor_history folder
    "sensor_temp_divide": 10,
    "sensor_big": False,
    "sensor_temp_size": 90,        # window + web (px)
    "sensor_hum_size": 52,
    "sensor_info_size": 16,
    "sensor_lcd_size": 60,         # small screen (px)
    "sensor_lcd_status": True,
    "sensor_lcd_full": False,
    "sensor_hum_good_min": 40,     # blue within this range
    "sensor_hum_good_max": 60,
    "clock_replaces": "",          # id of the service whose spot the clock takes
    "clock_lcd_size": 96,          # digit size on the small screen (px)
    "clock_lcd_date": True,
    "clock_lcd_full": False,
    "clock_time_size": 110,        # window + web (px)
    "clock_date_size": 22,
    "clock_lcd_date_size": 17,
    "clock_full_size": 290,
    "clock_full_date_size": 40,
    "clock_time_color": "#f7fafc",
    "clock_date_color": "#a0aec0",
    "shared_spots": [],            # pairs of service ids that share one panel (no logs)
    "panel_order": [],             # order of the panels (service ids and "@mc")
    "sensor_replaces": "",         # id of the service whose spot the sensor takes
    "sensor_temp_color": "#f7fafc",   # white (#f7fafc) or grey (#a0aec0)
    "sensor_hum_margin": 10,       # yellow up to this far outside, then red
    "web_enabled": True,
    "web_host": "127.0.0.1",   # "0.0.0.0" = reachable from your network (there is no password)
    "web_port": 3754,
}

DEFAULT_SERVICES = []   # add your own with "Add Process"


def _migrate_config(config):
    """Run one-time migrations based on `config_version`."""
    try:
        loaded_version = int(config.get("config_version", 1))
    except (TypeError, ValueError):
        loaded_version = 1

    if loaded_version < 2:
        if config.get("screen_interval") == 2:
            config["screen_interval"] = 20
        if config.get("mc_poll_interval") == 5:
            config["mc_poll_interval"] = 30

    if loaded_version < CONFIG_VERSION:
        config["config_version"] = CONFIG_VERSION
        return True
    return False


def load_all_data():
    config = DEFAULT_CONFIG.copy()
    services = DEFAULT_SERVICES.copy()
    migrated = False
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                config.update(data.get("settings") or {})
                saved_services = data.get("services", [])
                if saved_services:
                    services = saved_services
                migrated = _migrate_config(config)
            logger.info("Configuration loaded.")
        except Exception as e:
            logger.error(f"Error loading {CONFIG_FILE}: {e}")
    else:
        config["config_version"] = CONFIG_VERSION

    if migrated:
        try:
            save_all_data(config, services)
            logger.info("Configuration migrated and saved.")
        except Exception:
            pass

    return config, services


_save_lock = threading.Lock()

def save_all_data(config, services):
    """Write config + services atomically (with a lock because of web-thread access)."""
    with _save_lock:
        tmp_file = CONFIG_FILE + ".tmp"
        try:
            config["config_version"] = CONFIG_VERSION
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump({"settings": config, "services": services}, f, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_file, CONFIG_FILE)
            logger.info("Configuration saved.")
        except Exception as e:
            logger.error(f"Error saving {CONFIG_FILE}: {e}")
            try:
                if os.path.exists(tmp_file):
                    os.remove(tmp_file)
            except OSError:
                pass

# -------------------------------------------------------------
# EXPANDED LOG DIALOG
# -------------------------------------------------------------
class QrDialog(QDialog):
    """Draws a QR code from console output as a clean black-on-white image."""
    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"QR code \u2014 {name}")
        self.setStyleSheet("QDialog { background-color: #ffffff; } QLabel { color: #1a202c; }")
        layout = QVBoxLayout(self)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.image)
        note = QLabel("Scan with the app on your phone. A new code from the program replaces this one.")
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(note)

    def set_matrix(self, matrix):
        size, border = len(matrix), 4
        scale = max(4, 420 // (size + 2 * border))
        pixmap = QPixmap((size + 2 * border) * scale, (size + 2 * border) * scale)
        pixmap.fill(QColor("#ffffff"))
        painter = QPainter(pixmap)
        for y, row in enumerate(matrix):
            for x, dark in enumerate(row):
                if dark:
                    painter.fillRect((x + border) * scale, (y + border) * scale, scale, scale, QColor("#000000"))
        painter.end()
        self.image.setPixmap(pixmap)


class ExpandedLogDialog(QDialog):
    def __init__(self, service_card, parent=None):
        super().__init__(parent)
        self.card = service_card
        self.setWindowTitle(f"Log Terminal — {self.card.config['name']}")
        self.resize(1000, 700)
        self.setStyleSheet("""
            QDialog { background-color: #1a202c; color: #f7fafc; }
            QPlainTextEdit {
                background-color: #0d1117;
                color: #e2e8f0;
                border: 1px solid #2d3748;
                border-radius: 8px;
                padding: 8px;
                font-family: Consolas;
            }
        """)

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        title = QLabel(f"Service Terminal: {self.card.config['name']}")
        title.setStyleSheet("font-size: 15px; font-weight: bold; color: #63b3ed;")
        header.addWidget(title)
        header.addStretch()

        self.autoscroll_box = QCheckBox("Lock to Bottom")
        self.autoscroll_box.setChecked(True)
        self.autoscroll_box.setStyleSheet("color: #cbd5e0;")
        header.addWidget(self.autoscroll_box)

        export_btn = QPushButton("💾 Save to File")
        export_btn.setStyleSheet("background-color: #2b6cb0; color: white; padding: 4px 10px; border-radius: 4px;")
        export_btn.clicked.connect(self.export_logs)
        header.addWidget(export_btn)
        layout.addLayout(header)

        self.log_area = QPlainTextEdit()
        self.log_area.setReadOnly(True)
        self.log_area.setFont(QFont(self.card.main_window.config["font_family"], self.card.main_window.config["font_size"] + 1))

        self.log_area.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.log_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.detached = False
        self.log_area.setDocument(self.card.log_terminal.document())
        layout.addWidget(self.log_area)

        reply_row = QHBoxLayout()
        self.reply_edit = QLineEdit()
        self.reply_edit.setPlaceholderText("Type a reply to the program (for example Y) and press Enter")
        self.reply_edit.setStyleSheet("background-color: #2d3748; color: white; border: 1px solid #4a5568;"
                                      " border-radius: 4px; padding: 6px;")
        self.reply_edit.returnPressed.connect(self.send_reply)
        reply_row.addWidget(self.reply_edit)
        send_btn = QPushButton("Send")
        send_btn.setStyleSheet("background-color: #38a169; color: white; padding: 6px 14px; border-radius: 4px;")
        send_btn.clicked.connect(self.send_reply)
        reply_row.addWidget(send_btn)
        qr_btn = QPushButton("Show QR code")
        qr_btn.setStyleSheet("background-color: #4a5568; color: white; padding: 6px 14px; border-radius: 4px;")
        qr_btn.clicked.connect(lambda _=False: self.card.show_qr(self))
        reply_row.addWidget(qr_btn)
        layout.addLayout(reply_row)
        for button in (export_btn, send_btn, qr_btn):
            button.setAutoDefault(False)          # Enter only sends the reply

        QTimer.singleShot(0, self.scroll_to_bottom)
        self.card.batch_flushed.connect(self.on_batch_flushed)

    def send_reply(self):
        if self.card.send_input(self.reply_edit.text()):
            self.reply_edit.clear()

    def scroll_to_bottom(self):
        sb = self.log_area.verticalScrollBar()
        sb.setValue(sb.maximum())

    def on_batch_flushed(self):
        if self.autoscroll_box.isChecked():
            self.scroll_to_bottom()

    def disconnect_signals(self):
        if self.detached:
            return
        self.detached = True
        try:
            self.card.batch_flushed.disconnect(self.on_batch_flushed)
        except (TypeError, RuntimeError):
            pass
        fragment = QTextDocumentFragment(self.card.log_terminal.document())
        blank = QTextDocument(self.log_area)
        blank.setDocumentLayout(QPlainTextDocumentLayout(blank))
        self.log_area.setDocument(blank)
        self.card.reset_log_document(fragment)

    def closeEvent(self, event):
        self.disconnect_signals()
        super().closeEvent(event)

    def reject(self):
        self.disconnect_signals()
        super().reject()

    def export_logs(self):
        filename, _ = QFileDialog.getSaveFileName(self, "Export Log", f"{self.card.config['name']}_log.txt", "Text Files (*.txt)")
        if filename:
            with open(filename, "w", encoding="utf-8") as f:
                f.write(self.log_area.toPlainText())
            logger.info(f"Exported logs for {self.card.config['name']} to {filename}")
            QMessageBox.information(self, "Export Complete", "Log exported successfully!")

# -------------------------------------------------------------
# SENSOR HISTORY: GRAPHS AND WINDOW
# -------------------------------------------------------------
class HistoryChart(QWidget):
    """Temperature (top) and humidity (bottom) over 24 hours or one chosen hour."""
    LEFT, RIGHT, TOP, GAP, BOTTOM = 62, 16, 24, 32, 26

    def __init__(self, config_getter):
        super().__init__()
        self.config_getter = config_getter
        self.rows = []
        self.hour = None          # None = whole day
        self.max_gap = 300        # a longer interruption = gap in the line
        self.setMinimumHeight(300)
        self.setMouseTracking(True)

    def set_data(self, rows, hour, max_gap):
        self.rows, self.hour, self.max_gap = rows, hour, max_gap
        self.update()

    def span(self):
        return (0, 86400) if self.hour is None else (self.hour * 3600, (self.hour + 1) * 3600)

    def visible_rows(self):
        start, end = self.span()
        return [r for r in self.rows if start <= r[0] < end]

    def x_of(self, sec):
        start, end = self.span()
        return self.LEFT + (sec - start) / (end - start) * (self.width() - self.LEFT - self.RIGHT)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#10141d"))
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        rows = self.visible_rows()
        if not rows:
            p.setPen(QColor("#64748b"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "No readings for this day" if self.hour is None else "No readings in this hour")
            return
        height = (self.height() - self.TOP - self.GAP - self.BOTTOM) / 2
        cfg = self.config_getter()
        good = (float(cfg.get("sensor_hum_good_min", 40)), float(cfg.get("sensor_hum_good_max", 60)))
        self.draw_plot(p, rows, 1, self.TOP, height, "Temperature (\u00b0C)", "#f6ad55", None)
        self.draw_plot(p, rows, 2, self.TOP + height + self.GAP, height, "Humidity (%)", "#63b3ed", good)

    def draw_plot(self, p, rows, column, top, height, title, color, band):
        width = self.width() - self.LEFT - self.RIGHT
        values = [r[column] for r in rows]
        low, high = min(values), max(values)
        pad = max((high - low) * 0.15, 0.5 if column == 1 else 2)
        low, high = low - pad, high + pad

        def y_of(v):
            return top + (high - v) / (high - low) * height

        if band:                                   # green zone = good humidity
            a, b = max(band[0], low), min(band[1], high)
            if b > a:
                p.fillRect(QRectF(self.LEFT, y_of(b), width, y_of(a) - y_of(b)), QColor(72, 187, 120, 30))

        p.setPen(QColor(color))
        p.drawText(QPointF(self.LEFT, top - 8), title)
        for i in range(5):
            v = low + (high - low) * i / 4
            y = y_of(v)
            p.setPen(QColor("#283141"))
            p.drawLine(QPointF(self.LEFT, y), QPointF(self.LEFT + width, y))
            p.setPen(QColor("#a0aec0"))
            p.drawText(QRectF(0, y - 8, self.LEFT - 8, 16),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{v:.1f}")

        start, end = self.span()
        step = 3600 if self.hour is None else 600
        every = 1 if width >= 800 else 2
        for n, sec in enumerate(range(start, end + 1, step)):
            x = self.x_of(sec)
            p.setPen(QColor("#1c2431"))
            p.drawLine(QPointF(x, top), QPointF(x, top + height))
            if n % every == 0:
                label = f"{sec // 3600:02d}" if self.hour is None else f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}"
                p.setPen(QColor("#a0aec0"))
                p.drawText(QRectF(x - 22, top + height + 3, 44, 14), Qt.AlignmentFlag.AlignCenter, label)

        segments, previous = [], None
        for r in rows:
            if previous is None or r[0] - previous > self.max_gap:
                segments.append([])
            segments[-1].append(QPointF(self.x_of(r[0]), y_of(r[column])))
            previous = r[0]
        p.setPen(QPen(QColor(color), 2))
        for seg in segments:
            if len(seg) > 1:
                p.drawPolyline(QPolygonF(seg))
            else:
                p.drawEllipse(seg[0], 1.5, 1.5)

    def mouseMoveEvent(self, event):
        rows = self.visible_rows()
        x = event.position().x()
        if rows:
            sec, temp, hum = min(rows, key=lambda r: abs(self.x_of(r[0]) - x))
            if abs(self.x_of(sec) - x) <= 12:
                QToolTip.showText(event.globalPosition().toPoint(),
                                  f"{sec // 3600:02d}:{(sec % 3600) // 60:02d}\n{temp:.1f} \u00b0C\n{hum:.0f} %", self)
                return
        QToolTip.hideText()


class DailyChart(QWidget):
    """Per day: the average as a line, with a bar from minimum to maximum."""
    LEFT, RIGHT, TOP, GAP, BOTTOM = 62, 16, 24, 32, 26

    def __init__(self, config_getter):
        super().__init__()
        self.config_getter = config_getter
        self.stats = []           # [(day, figures)], oldest first
        self.setMinimumHeight(300)
        self.setMouseTracking(True)

    def set_data(self, stats):
        self.stats = sorted(stats)
        self.update()

    def slot(self):
        days = (self.stats[-1][0] - self.stats[0][0]).days + 1
        return (self.width() - self.LEFT - self.RIGHT) / days

    def x_of(self, day):
        return self.LEFT + ((day - self.stats[0][0]).days + 0.5) * self.slot()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#10141d"))
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        if not self.stats:
            p.setPen(QColor("#64748b"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No readings in this period")
            return
        height = (self.height() - self.TOP - self.GAP - self.BOTTOM) / 2
        cfg = self.config_getter()
        good = (float(cfg.get("sensor_hum_good_min", 40)), float(cfg.get("sensor_hum_good_max", 60)))
        self.draw_plot(p, 1, self.TOP, height, "Temperature (\u00b0C): daily average and min\u2013max", "#f6ad55", None)
        self.draw_plot(p, 4, self.TOP + height + self.GAP, height,
                       "Humidity (%): daily average and min\u2013max", "#63b3ed", good)

    def draw_plot(self, p, column, top, height, title, color, band):
        width = self.width() - self.LEFT - self.RIGHT
        low = min(st[column + 1] for _, st in self.stats)
        high = max(st[column + 2] for _, st in self.stats)
        pad = max((high - low) * 0.1, 0.5 if column == 1 else 2)
        low, high = low - pad, high + pad

        def y_of(v):
            return top + (high - v) / (high - low) * height

        if band:
            a, b = max(band[0], low), min(band[1], high)
            if b > a:
                p.fillRect(QRectF(self.LEFT, y_of(b), width, y_of(a) - y_of(b)), QColor(72, 187, 120, 30))

        p.setPen(QColor(color))
        p.drawText(QPointF(self.LEFT, top - 8), title)
        for i in range(5):
            v = low + (high - low) * i / 4
            p.setPen(QColor("#283141"))
            p.drawLine(QPointF(self.LEFT, y_of(v)), QPointF(self.LEFT + width, y_of(v)))
            p.setPen(QColor("#a0aec0"))
            p.drawText(QRectF(0, y_of(v) - 8, self.LEFT - 8, 16),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{v:.1f}")

        first, days = self.stats[0][0], (self.stats[-1][0] - self.stats[0][0]).days + 1
        every = max(1, int(58 / self.slot()) + 1)
        p.setPen(QColor("#a0aec0"))
        for n in range(0, days, every):
            day = first + timedelta(days=n)
            p.drawText(QRectF(self.x_of(day) - 30, top + height + 3, 60, 14),
                       Qt.AlignmentFlag.AlignCenter, f"{day:%d %b}")

        bar = QColor(color)
        bar.setAlpha(90)
        thick = max(1.0, min(14.0, self.slot() * 0.5))
        previous = None
        for day, st in self.stats:
            x = self.x_of(day)
            p.fillRect(QRectF(x - thick / 2, y_of(st[column + 2]), thick,
                              max(2.0, y_of(st[column + 1]) - y_of(st[column + 2]))), bar)
            point = QPointF(x, y_of(st[column]))
            p.setPen(QPen(QColor(color), 2))
            if previous and (day - previous[0]).days == 1:       # missing day = gap
                p.drawLine(previous[1], point)
            p.setBrush(QColor(color))
            p.drawEllipse(point, 2.5, 2.5)
            previous = (day, point)

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self.stats:
            day, st = min(self.stats, key=lambda d: abs(self.x_of(d[0]) - x))
            if abs(self.x_of(day) - x) <= max(8.0, self.slot() / 2):
                QToolTip.showText(event.globalPosition().toPoint(),
                                  f"{day:%a %d %b %Y}\n"
                                  f"Temp avg {st[1]:.1f} \u00b0C  (min {st[2]:.1f}, max {st[3]:.1f})\n"
                                  f"Humidity avg {st[4]:.0f} %  (min {st[5]:.0f}, max {st[6]:.0f})", self)
                return
        QToolTip.hideText()


class TimelineChart(QWidget):
    """Continuous line across all days; sits in a QScrollArea and draws only the visible part."""
    TOP, GAP, BOTTOM = 24, 32, 30

    def __init__(self, config_getter):
        super().__init__()
        self.config_getter = config_getter
        self.first, self.day_count, self.points, self.times = None, 0, [], []
        self.per_day, self.max_gap = 700, 600
        self.hover = None             # reading under the mouse
        self.setMouseTracking(True)

    def set_data(self, first, day_count, points, per_day, max_gap):
        self.first, self.day_count, self.points = first, day_count, points
        self.times = [pt[0] for pt in points]
        self.hover = None
        self.per_day, self.max_gap = per_day, max_gap
        # Stop an hour after the last reading, so the right-hand end is not empty.
        end = self.times[-1] + 3600 if points else 0
        self.setFixedWidth(max(1, int(end / 86400 * per_day)))
        self.update()

    def plot_height(self):
        return (self.height() - self.TOP - self.GAP - self.BOTTOM) / 2

    def bounds(self, column):
        """Fixed scale across all data, so it does not jump while scrolling."""
        values = [pt[column] for pt in self.points]
        low, high = min(values), max(values)
        pad = max((high - low) * 0.1, 0.5 if column == 1 else 2)
        return low - pad, high + pad

    def tops(self):
        return ((1, self.TOP, "#f6ad55"), (2, self.TOP + self.plot_height() + self.GAP, "#63b3ed"))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = event.rect()
        p.fillRect(clip, QColor("#10141d"))
        if not self.points:
            return
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        height = self.plot_height()
        scale = self.per_day / 86400
        left, right = clip.left() - 60, clip.right() + 60
        cfg = self.config_getter()
        step = next((h for h in (1, 2, 3, 6, 12) if self.per_day * h / 24 >= 45), 24)
        start = bisect_left(self.times, left / scale)
        end = bisect_left(self.times, right / scale)
        visible = self.points[max(0, start - 1):end + 1]
        for column, top, color in self.tops():
            low, high = self.bounds(column)

            def y_of(v):
                return top + (high - v) / (high - low) * height

            if column == 2:
                a = max(float(cfg.get("sensor_hum_good_min", 40)), low)
                b = min(float(cfg.get("sensor_hum_good_max", 60)), high)
                if b > a:
                    p.fillRect(QRectF(clip.left(), y_of(b), clip.width(), y_of(a) - y_of(b)), QColor(72, 187, 120, 30))
            p.setPen(QColor("#283141"))
            for i in range(5):
                y = y_of(low + (high - low) * i / 4)
                p.drawLine(QPointF(clip.left(), y), QPointF(clip.right() + 1, y))
            for n in range(max(0, int(left // self.per_day)), min(self.day_count, int(right // self.per_day) + 1)):
                for hour in range(0, 24, step):
                    x = n * self.per_day + hour / 24 * self.per_day
                    p.setPen(QPen(QColor("#64748b" if hour == 0 else "#1c2431")))
                    p.drawLine(QPointF(x, top), QPointF(x, top + height))
                    p.setPen(QColor("#f7fafc" if hour == 0 else "#a0aec0"))
                    text = f"{self.first + timedelta(days=n):%a %d %b}" if hour == 0 else f"{hour:02d}:00"
                    p.drawText(QPointF(x + 3, top + height + 13), text)
            path, previous = [], None
            p.setPen(QPen(QColor(color), 2))
            for pt in visible + [None]:
                if pt is None or (previous is not None and pt[0] - previous > self.max_gap):
                    if len(path) > 1:
                        p.drawPolyline(QPolygonF(path))
                    elif path:
                        p.drawEllipse(path[0], 1.5, 1.5)
                    path = []
                if pt is not None:
                    path.append(QPointF(pt[0] * scale, y_of(pt[column])))
                    previous = pt[0]
            if self.hover:
                p.setPen(QPen(QColor("#ffffff"), 1.5))
                p.setBrush(QColor(color))
                p.drawEllipse(QPointF(self.hover[0] * scale, y_of(self.hover[column])), 4.5, 4.5)
                p.setBrush(Qt.BrushStyle.NoBrush)
        if self.hover:
            x = self.hover[0] * scale
            p.setPen(QPen(QColor("#cbd5e0"), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, self.TOP), QPointF(x, self.TOP + 2 * height + self.GAP))

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self.points:
            scale = self.per_day / 86400
            i = bisect_left(self.times, x / scale)
            near = self.points[max(0, i - 1):i + 1]
            sec, temp, hum = min(near, key=lambda pt: abs(pt[0] * scale - x))
            close = abs(sec * scale - x) <= 12
            self.set_hover((sec, temp, hum) if close else None)
            if close:
                day = self.first + timedelta(days=int(sec // 86400))
                rest = int(sec % 86400) - 150
                QToolTip.showText(event.globalPosition().toPoint(),
                                  f"{day:%a %d %b}  {rest // 3600:02d}:{rest % 3600 // 60:02d}\n"
                                  f"{temp:.1f} \u00b0C\n{hum:.0f} %\n(5-minute average)", self)
                return
        QToolTip.hideText()


    def set_hover(self, reading):
        if reading != self.hover:
            self.hover = reading
            self.update()

    def leaveEvent(self, event):
        self.set_hover(None)
        super().leaveEvent(event)


class TimelineAxis(QWidget):
    """Fixed scale on the left of the scrolling timeline."""
    def __init__(self, chart):
        super().__init__()
        self.chart = chart
        self.setFixedWidth(48)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#10141d"))
        if not self.chart.points:
            return
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        height = self.chart.plot_height()
        for column, top, color in self.chart.tops():
            low, high = self.chart.bounds(column)
            p.setPen(QColor(color))
            p.drawText(QPointF(4, top - 8), "\u00b0C" if column == 1 else "%")
            p.setPen(QColor("#a0aec0"))
            for i in range(5):
                y = top + height * (4 - i) / 4
                p.drawText(QRectF(0, y - 8, self.width() - 6, 16),
                           Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                           f"{low + (high - low) * i / 4:.1f}")


class TimelineView(QWidget):
    def __init__(self, config_getter):
        super().__init__()
        self.chart = TimelineChart(config_getter)
        self.axis = TimelineAxis(self.chart)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.chart)
        self.scroll.setWidgetResizable(True)          # height follows the window, width is fixed
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollBar:horizontal { height: 20px; background: #2d3748; border-radius: 4px; }"
            "QScrollBar::handle:horizontal { background: #718096; border-radius: 4px; min-width: 40px; }"
            "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }")
        self.scroll.viewport().installEventFilter(self)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        axis_column = QVBoxLayout()
        axis_column.addWidget(self.axis)
        axis_column.setContentsMargins(0, 0, 0, 20)     # same height as the graph above the scrollbar
        row.addLayout(axis_column)
        row.addWidget(self.scroll)
        self.setMinimumHeight(340)

    def eventFilter(self, obj, event):
        if event.type() == event.Type.Wheel:           # the mouse wheel scrolls sideways
            bar = self.scroll.horizontalScrollBar()
            delta = event.angleDelta().y() or event.angleDelta().x()
            bar.setValue(bar.value() - delta)
            return True
        return super().eventFilter(obj, event)


class SensorHistoryDialog(QDialog):
    COLUMNS = ("Hour", "Temp avg", "Temp min", "Temp max", "Humidity avg", "Humidity min",
               "Humidity max", "Readings")

    def __init__(self, main_window):
        super().__init__(main_window)
        self.main_window = main_window
        self.history = main_window.sensor_monitor.history
        self.hour = None
        self._shown = None
        self._day_list = None
        self.setWindowTitle("Room Sensor History")
        self.resize(1000, 800)
        self.setStyleSheet("""
            QDialog { background-color: #1a202c; color: #f7fafc; }
            QLabel { color: #cbd5e0; }
            QPushButton { background-color: #4a5568; color: white; font-weight: bold;
                          border-radius: 4px; padding: 6px 12px; }
            QPushButton:hover { background-color: #5a6678; }
            QPushButton:disabled { background-color: #2d3748; color: #718096; }
            QDateEdit, QComboBox { background-color: #2d3748; border: 1px solid #4a5568;
                                   color: white; padding: 4px; border-radius: 4px; }
            QTableWidget { background-color: #10141d; color: #e2e8f0; gridline-color: #283141;
                           border: 1px solid #2d3748; }
            QTableWidget::item:selected { background-color: #2b6cb0; color: white; }
            QHeaderView::section { background-color: #2d3748; color: #cbd5e0; padding: 4px;
                                   border: none; font-weight: bold; }
        """)

        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.prev_btn = QPushButton("\u25c0 Previous day")
        self.prev_btn.clicked.connect(lambda: self.shift_day(-1))
        bar.addWidget(self.prev_btn)
        self.date_edit = QDateEdit(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("ddd dd MMM yyyy")
        self.date_edit.setMaximumDate(QDate.currentDate())
        self.date_edit.setMinimumWidth(170)
        self.date_edit.dateChanged.connect(self.change_day)
        bar.addWidget(self.date_edit)
        self.next_btn = QPushButton("Next day \u25b6")
        self.next_btn.clicked.connect(lambda: self.shift_day(1))
        bar.addWidget(self.next_btn)
        today_btn = QPushButton("Today")
        today_btn.clicked.connect(self.go_today)
        bar.addWidget(today_btn)
        bar.addStretch()
        bar.addWidget(QLabel("Recorded days:"))
        self.day_box = QComboBox()
        self.day_box.setMinimumWidth(160)
        self.day_box.activated.connect(self.pick_recorded)
        bar.addWidget(self.day_box)
        layout.addLayout(bar)

        view = QHBoxLayout()
        view.addWidget(QLabel("View:"))
        self.view_box = QComboBox()
        self.view_box.addItem("Hourly (one day)", "hour")
        self.view_box.addItem("Per day (multiple days)", "day")
        self.view_box.addItem("Continuous (scroll sideways)", "line")
        self.view_box.currentIndexChanged.connect(self.change_view)
        view.addWidget(self.view_box)
        self.range_label = QLabel("Show:")
        view.addWidget(self.range_label)
        self.range_box = QComboBox()
        for text, span in (("Last 7 days", 7), ("Last 14 days", 14), ("Last 30 days", 30), ("All recorded days", 0)):
            self.range_box.addItem(text, span)
        self.range_box.currentIndexChanged.connect(self.change_view)
        view.addWidget(self.range_box)
        self.zoom_label = QLabel("Zoom:")
        view.addWidget(self.zoom_label)
        self.zoom_box = QComboBox()
        for text, width in (("Several days", 300), ("About one day", 900), ("Detailed", 2400)):
            self.zoom_box.addItem(text, width)
        self.zoom_box.setCurrentIndex(1)
        self.zoom_box.currentIndexChanged.connect(self.change_view)
        view.addWidget(self.zoom_box)
        view.addStretch()
        layout.addLayout(view)
        self.row_days = []

        info = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setStyleSheet("font-size: 13px; font-weight: bold;")
        info.addWidget(self.summary)
        info.addStretch()
        self.all_btn = QPushButton("Show all 24 hours")
        self.all_btn.clicked.connect(self.show_all)
        info.addWidget(self.all_btn)
        layout.addLayout(info)

        self.chart = HistoryChart(lambda: self.main_window.config)
        layout.addWidget(self.chart, 3)
        self.daily_chart = DailyChart(lambda: self.main_window.config)
        layout.addWidget(self.daily_chart, 3)
        self.timeline = TimelineView(lambda: self.main_window.config)
        layout.addWidget(self.timeline, 3)
        self._jump = None            # "end" or a day the timeline has to move to
        self._moving = False
        self.timeline.scroll.horizontalScrollBar().valueChanged.connect(self.follow_scroll)

        hint = self.hint = QLabel()
        hint.setStyleSheet("color: #a0aec0; font-size: 11px;")
        layout.addWidget(hint)

        self.table = QTableWidget(24, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.cellClicked.connect(self.zoom_hour)
        layout.addWidget(self.table, 2)

        self.timer = QTimer(self)
        self.timer.setInterval(10000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.change_view()

    def daily_mode(self):
        return self.view_box.currentData() == "day"

    def line_mode(self):
        return self.view_box.currentData() == "line"

    def go_today(self):
        self.date_edit.setDate(QDate.currentDate())
        if self.line_mode():
            self._jump = "end"
            self.refresh()

    def follow_scroll(self, value):
        """Scrolled by hand: the date at the top follows the day in the middle."""
        chart = self.timeline.chart
        if self._moving or not self.line_mode() or not chart.first:
            return
        middle = value + self.timeline.scroll.viewport().width() / 2
        day = chart.first + timedelta(days=min(chart.day_count - 1, int(middle // chart.per_day)))
        self.date_edit.blockSignals(True)
        self.date_edit.setDate(QDate(day.year, day.month, day.day))
        self.date_edit.blockSignals(False)
        self.day_box.setCurrentIndex(self.day_box.findData(day.isoformat()))
        self.next_btn.setEnabled(day < date.today())

    def refresh_line(self, day):
        first, count, points = self.history.continuous()
        per_day = self.zoom_box.currentData()
        chart, bar = self.timeline.chart, self.timeline.scroll.horizontalScrollBar()
        state = ("line", first, count, per_day, len(points), points[-1] if points else None)
        jump, self._jump = self._jump, None
        if state != self._shown:
            self._shown = state
            at_end = bar.value() >= bar.maximum() - 5
            old = bar.value()
            interval = float(self.main_window.config.get("sensor_poll_interval", 60))
            self._moving = True
            chart.set_data(first, count, points, per_day, max(600.0, interval * 3))
            QApplication.processEvents()               # update the scroll range
            bar.setValue(bar.maximum() if at_end else old)
            self._moving = False
            self.timeline.axis.update()
            self.summary.setText(f"{count} day(s), from {first:%a %d %b %Y}. Scroll sideways to follow it."
                                 if points else "No readings recorded yet.")
        if jump and first:
            self._moving = True
            if jump == "end":
                bar.setValue(bar.maximum())
            else:
                middle = ((jump - first).days + 0.5) * per_day
                bar.setValue(int(middle - self.timeline.scroll.viewport().width() / 2))
            self._moving = False

    def change_view(self, *_):
        daily = self.daily_mode()
        line = self.line_mode()
        self.zoom_label.setVisible(line)
        self.zoom_box.setVisible(line)
        self.timeline.setVisible(line)
        self.table.setVisible(not line)
        self._jump = ("end" if self.selected_day() >= date.today() else self.selected_day()) if line else None
        self.range_label.setVisible(daily)
        self.range_box.setVisible(daily)
        self.chart.setVisible(not daily and not line)
        self.daily_chart.setVisible(daily)
        self.all_btn.setVisible(not daily and not line)
        self.hint.setText("Drag the scrollbar or use the mouse wheel. Hover to read values."
                          if line else "Click a day to open its hourly view. The date above is the last day shown."
                          if daily else "Click an hour in the table to zoom the graph to that hour.")
        self.table.setHorizontalHeaderLabels(("Day" if daily else "Hour",) + self.COLUMNS[1:])
        self.hour = None
        self._shown = None
        self.table.clearSelection()
        self.refresh()

    def selected_day(self):
        d = self.date_edit.date()
        return date(d.year(), d.month(), d.day())

    def shift_day(self, step):
        self.date_edit.setDate(self.date_edit.date().addDays(step))

    def change_day(self, *_):
        if self.line_mode():
            self._jump = self.selected_day()
        self.show_all()

    def pick_recorded(self, index):
        day = self.day_box.itemData(index)
        if day:
            self.date_edit.setDate(QDate.fromString(day, "yyyy-MM-dd"))

    def show_all(self):
        self.hour = None
        self.table.clearSelection()
        self.refresh()

    def zoom_hour(self, row, _column):
        if self.daily_mode():
            day = self.row_days[row]
            self.date_edit.setDate(QDate(day.year, day.month, day.day))
            self.view_box.setCurrentIndex(0)
            return
        self.hour = row
        self.refresh()

    @staticmethod
    def stat_cells(stat):
        if not stat:
            return ["\u2013"] * 6 + ["0"]
        count, t_avg, t_min, t_max, h_avg, h_min, h_max = stat
        return [f"{t_avg:.1f} \u00b0C", f"{t_min:.1f} \u00b0C", f"{t_max:.1f} \u00b0C",
                f"{h_avg:.0f} %", f"{h_min:.0f} %", f"{h_max:.0f} %", str(count)]

    def fill_table(self, lines):
        self.table.setRowCount(len(lines))
        for row, cells in enumerate(lines):
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, item)

    def refresh_daily(self, day):
        span = self.range_box.currentData()
        stats = self.history.daily(day, span)
        state = ("day", day, span, tuple(stats))
        if state == self._shown:
            return
        self._shown = state
        self.table.clearSelection()
        self.row_days = [d for d, _ in stats]
        self.daily_chart.set_data(stats)
        self.fill_table([[f"{d:%a %d %b %Y}"] + self.stat_cells(st) for d, st in stats])
        if stats:
            total = sum(st[0] for _, st in stats)
            self.summary.setText(
                f"{len(stats)} day(s) with readings, {stats[-1][0]:%d %b} \u2013 {stats[0][0]:%d %b}"
                f"     Temperature {min(st[2] for _, st in stats):.1f} \u2013 {max(st[3] for _, st in stats):.1f} \u00b0C"
                f" (avg {sum(st[1] * st[0] for _, st in stats) / total:.1f})"
                f"     Humidity {min(st[5] for _, st in stats):.0f} \u2013 {max(st[6] for _, st in stats):.0f} %"
                f" (avg {sum(st[4] * st[0] for _, st in stats) / total:.0f})")
        else:
            self.summary.setText("No readings in this period.")

    def refresh(self):
        self.date_edit.setMaximumDate(QDate.currentDate())     # after midnight
        day = self.selected_day()
        self.next_btn.setEnabled(day < date.today())
        self.all_btn.setEnabled(self.hour is not None)

        days = self.history.days()
        if days != self._day_list:
            self._day_list = days
            self.day_box.clear()
            for d in reversed(days):
                self.day_box.addItem(f"{d:%a %d %b %Y}", d.isoformat())
        self.day_box.setCurrentIndex(self.day_box.findData(day.isoformat()))

        if self.daily_mode():
            self.refresh_daily(day)
            return
        if self.line_mode():
            self.refresh_line(day)
            return

        rows = self.history.load(day)
        state = (day, self.hour, len(rows), rows[-1] if rows else None)
        if state == self._shown:
            return
        self._shown = state

        interval = float(self.main_window.config.get("sensor_poll_interval", 60))
        self.chart.set_data(rows, self.hour, max(300.0, interval * 3))

        if rows:
            temps, hums = [r[1] for r in rows], [r[2] for r in rows]
            self.summary.setText(
                f"Temperature {min(temps):.1f} \u2013 {max(temps):.1f} \u00b0C (avg {sum(temps) / len(temps):.1f})"
                f"     Humidity {min(hums):.0f} \u2013 {max(hums):.0f} % (avg {sum(hums) / len(hums):.0f})")
        elif not self.main_window.config.get("sensor_history_enabled", True):
            self.summary.setText("History recording is off (Settings \u2192 Sensor).")
        else:
            self.summary.setText("No readings for this day.")

        self.fill_table([[f"{hour:02d}:00 \u2013 {hour:02d}:59"] + self.stat_cells(stat)
                         for hour, stat in enumerate(hourly_stats(rows))])
        if self.hour is not None:
            self.table.selectRow(self.hour)


# -------------------------------------------------------------
# INTERNAL APP LOGS VIEWER
# -------------------------------------------------------------
class InternalAppLogViewer(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("System Journal — Dashboard Internal Logs")
        self.resize(850, 560)
        self.setStyleSheet("""
            QDialog { background-color: #171d26; color: #f7fafc; }
            QPlainTextEdit {
                background-color: #0e1217;
                color: #94a3b8;
                border: 1px solid #2d3748;
                border-radius: 6px;
                padding: 8px;
                font-family: Consolas;
                font-size: 11px;
            }
        """)

        layout = QVBoxLayout(self)
        top_row = QHBoxLayout()
        title = QLabel("Dashboard Internal Operations Log")
        title.setStyleSheet("font-size: 13px; font-weight: bold; color: #60a5fa;")
        top_row.addWidget(title)
        top_row.addStretch()

        self.autoscroll_box = QCheckBox("Lock to Bottom")
        self.autoscroll_box.setChecked(True)
        self.autoscroll_box.setStyleSheet("color: #cbd5e0;")
        top_row.addWidget(self.autoscroll_box)

        clear_btn = QPushButton("Clear App Log")
        clear_btn.setStyleSheet("background-color: #2d3748; color: #cbd5e0; padding: 4px 8px; border-radius: 4px;")
        clear_btn.clicked.connect(self.clear_file)
        top_row.addWidget(clear_btn)
        layout.addLayout(top_row)

        self.text_area = QPlainTextEdit()
        self.text_area.setReadOnly(True)
        self.text_area.setMaximumBlockCount(3000)
        layout.addWidget(self.text_area)

        if os.path.exists(APP_LOG_FILE):
            try:
                with open(APP_LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
                    self.text_area.setPlainText(f.read())
                sb = self.text_area.verticalScrollBar()
                sb.setValue(sb.maximum())
            except Exception:
                pass

        log_emitter.log_signal.connect(self.append_log)

    def append_log(self, text):
        self.text_area.appendPlainText(text)
        if self.autoscroll_box.isChecked():
            sb = self.text_area.verticalScrollBar()
            sb.setValue(sb.maximum())

    def disconnect_signals(self):
        try:
            log_emitter.log_signal.disconnect(self.append_log)
        except (TypeError, RuntimeError):
            pass

    def closeEvent(self, event):
        self.disconnect_signals()
        super().closeEvent(event)

    def reject(self):
        self.disconnect_signals()
        super().reject()

    def clear_file(self):
        reply = QMessageBox.question(self, "Clear Log", "Erase dashboard_app.log on disk?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            open(APP_LOG_FILE, "w").close()
            self.text_area.clear()
            logger.info("Cleared internal app log contents.")

# -------------------------------------------------------------
# CONSOLE TEXT: DECODING AND QR CODES
# -------------------------------------------------------------
def _console_fallback(error):
    """Some programs write block characters in the old Windows console code page instead of UTF-8."""
    blocks = {0xDB: "\u2588", 0xDF: "\u2580", 0xDC: "\u2584"}
    return "".join(blocks.get(b, "\ufffd") for b in error.object[error.start:error.end]), error.end


codecs.register_error("console", _console_fallback)


class QrScanner:
    """Finds a QR code drawn with half-block characters (a filled half = a dark square)."""
    def __init__(self):
        self.partial = ""
        self.rows = []

    def feed(self, text):
        """Returns the newest complete code as a list of rows of booleans, or None."""
        lines = (self.partial + text).split("\n")
        self.partial = lines.pop()[-2000:]
        found = None
        for line in lines:
            line = line.rstrip("\r")
            width = len(line)
            if not (25 <= width <= 181 and width % 2 and set(line) <= set(" \u2588\u2580\u2584") and line.strip()):
                self.rows = []          # also skips the blank border rows around the code
                continue
            if self.rows and len(self.rows[0]) != width:
                self.rows = []
            self.rows.append(line)
            if len(self.rows) == (width - 3) // 2:     # border of 2 squares, 2 rows of squares per line
                size = width - 4
                matrix = []
                for row in self.rows:
                    matrix.append([ch in "\u2588\u2580" for ch in row[2:-2]])
                    matrix.append([ch in "\u2588\u2584" for ch in row[2:-2]])
                found, self.rows = matrix[:size], []
        return found


# -------------------------------------------------------------
# HIGH-EFFICIENCY SERVICE CARD
# -------------------------------------------------------------
class ServiceCard(QFrame):
    batch_flushed = pyqtSignal()
    async_log_signal = pyqtSignal(str, str)
    PLACEHOLDER_TEXT = "[No output yet. Waiting for process logs...]"
    SILENT_EXE_TEXT = "[Process is running silently (No console output produced by this executable)]"
    FAST_EXIT_SECONDS = 20   # Some apps wait about 10 s before closing; a limit of 10 was too tight and caused an endless restart loop
    MAX_FAST_RESTARTS = 5

    def __init__(self, config, main_window):
        super().__init__()
        self.config = config
        self.main_window = main_window
        self.process = None
        self.uptime_seconds = 0
        self.is_placeholder_active = False

        self.at_line_start = True
        self.log_batch_queue = []

        self.screen_lines = deque(maxlen=10)
        self.web_lock = threading.Lock()
        self.web_buf = deque(maxlen=4000)      # (seq, text, colour, bold)
        self.web_seq = 0
        self.web_epoch = 0
        self.web_placeholder = None            # (text, colour) or None
        self.has_finished = False
        self._silent_shown = False

        self._screen_cur = []      # [(text, colour)] of the line still being received
        self.utf8_decoder = codecs.getincrementaldecoder("utf-8")(errors="console")
        self.qr_scanner, self.qr_matrix, self.qr_dialog = QrScanner(), None, None
        self.ansi_state = new_ansi_state()
        self.ansi_pending = ""

        self.batch_timer = QTimer(self)
        self.batch_timer.setInterval(80)
        self.batch_timer.timeout.connect(self.flush_log_batch)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.update_uptime)

        self.silent_detect_timer = QTimer(self)
        self.silent_detect_timer.setSingleShot(True)
        self.silent_detect_timer.timeout.connect(self.check_silent_output)

        self.stop_requested = False
        self.fast_exit_count = 0
        self.restart_timer = QTimer(self)
        self.restart_timer.setSingleShot(True)
        self.restart_timer.timeout.connect(self.start_service)

        self.async_log_signal.connect(self.enqueue_log)
        self.init_ui()

    def init_ui(self):
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)

        self.status_dot = QLabel()
        self.status_dot.setFixedSize(10, 10)
        self.status_dot.setStyleSheet("background-color: #718096; border-radius: 5px;")
        header.addWidget(self.status_dot)

        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        self.title_label = QLabel(self.config["name"])
        self.title_label.setStyleSheet("font-size: 13px; font-weight: bold; color: #f7fafc;")
        self.sub_label = QLabel(self.config.get("desc", ""))
        self.sub_label.setStyleSheet("font-size: 10px; color: #a0aec0;")
        title_box.addWidget(self.title_label)
        title_box.addWidget(self.sub_label)
        header.addLayout(title_box)

        header.addStretch()

        self.uptime_badge = QLabel("00:00:00")
        self.uptime_badge.setStyleSheet("color: #a0aec0; font-family: Consolas; font-size: 11px;")
        header.addWidget(self.uptime_badge)

        self.badge = QLabel("OFFLINE")
        self.badge.setStyleSheet("background-color: #2d3748; color: #cbd5e0; padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: bold;")
        header.addWidget(self.badge)
        layout.addLayout(header)

        self.log_terminal = QPlainTextEdit()
        self.log_terminal.setReadOnly(True)
        max_lines = self.main_window.config.get("max_log_lines", 2500)
        self.log_terminal.setMaximumBlockCount(max_lines)
        self.apply_font_settings()
        self.log_terminal.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.log_terminal.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.log_terminal.setStyleSheet("""
            QPlainTextEdit {
                background-color: #10141d;
                color: #e2e8f0;
                border: 1px solid #283141;
                border-radius: 4px;
                padding: 4px;
            }
        """)
        layout.addWidget(self.log_terminal)

        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(6)

        self.start_btn = QPushButton("▶ START")
        self.start_btn.setFixedHeight(30)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.setStyleSheet("""
            QPushButton { background-color: #38a169; color: #fff; font-size: 11px; font-weight: bold; border-radius: 4px; border: none; }
            QPushButton:hover { background-color: #48bb78; }
            QPushButton:disabled { background-color: #244332; color: #617c6e; }
        """)
        self.start_btn.clicked.connect(self.start_service)

        self.stop_btn = QPushButton("⏹ STOP")
        self.stop_btn.setFixedHeight(30)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setStyleSheet("""
            QPushButton { background-color: #e53e3e; color: #fff; font-size: 11px; font-weight: bold; border-radius: 4px; border: none; }
            QPushButton:hover { background-color: #f56565; }
            QPushButton:disabled { background-color: #442424; color: #7c5858; }
        """)
        self.stop_btn.clicked.connect(lambda: self.stop_service(confirm=True))

        self.expand_btn = QPushButton("⛶ Expand")
        self.expand_btn.setFixedHeight(30)
        self.expand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.expand_btn.setStyleSheet("""
            QPushButton { background-color: #2b6cb0; color: #fff; font-size: 11px; font-weight: bold; border-radius: 4px; border: none; }
            QPushButton:hover { background-color: #3182ce; }
        """)
        self.expand_btn.clicked.connect(self.open_expanded_logs)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setFixedHeight(30)
        self.clear_btn.setFixedWidth(46)
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setStyleSheet("""
            QPushButton { background-color: #2d3748; color: #cbd5e0; border-radius: 4px; border: none; font-size: 10px; }
            QPushButton:hover { background-color: #4a5568; }
        """)
        self.clear_btn.clicked.connect(self.confirm_clear_logs)

        btn_bar.addWidget(self.start_btn, stretch=3)
        btn_bar.addWidget(self.stop_btn, stretch=3)
        btn_bar.addWidget(self.expand_btn, stretch=2)
        btn_bar.addWidget(self.clear_btn, stretch=1)
        layout.addLayout(btn_bar)

    def refresh_labels(self):
        self.title_label.setText(self.config.get("name", ""))
        self.sub_label.setText(self.config.get("desc", ""))

    def web_append(self, items):
        with self.web_lock:
            for text, color, bold in items:
                self.web_seq += 1
                self.web_buf.append((self.web_seq, text, color, bold))
            self.web_placeholder = None

    def web_reset(self, placeholder=None):
        with self.web_lock:
            self.web_buf.clear()
            self.web_epoch += 1
            self.web_placeholder = placeholder

    def web_export(self, epoch, since):
        with self.web_lock:
            reset = (epoch != self.web_epoch) or since > self.web_seq
            if not reset and since >= self.web_seq:
                return {"epoch": self.web_epoch, "seq": self.web_seq, "reset": False,
                        "segs": [], "placeholder": self.web_placeholder}
            segs = [[t, c, b] for s, t, c, b in self.web_buf if reset or s > since]
            return {"epoch": self.web_epoch, "seq": self.web_seq, "reset": reset,
                    "segs": segs, "placeholder": self.web_placeholder}

    def show_placeholder(self):
        self.is_placeholder_active = True
        self.log_terminal.clear()
        self.web_reset((self.PLACEHOLDER_TEXT, "#64748b"))
        cursor = self.log_terminal.textCursor()
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#64748b"))
        fmt.setFontItalic(True)
        cursor.insertText(self.PLACEHOLDER_TEXT, fmt)

    def check_silent_output(self):
        if self.process and self.process.state() == QProcess.ProcessState.Running and self.is_placeholder_active:
            self.log_terminal.clear()
            self.web_placeholder = (self.SILENT_EXE_TEXT, "#38bdf8")
            cursor = self.log_terminal.textCursor()
            fmt = QTextCharFormat()
            fmt.setForeground(QColor("#38bdf8"))
            fmt.setFontItalic(True)
            cursor.insertText(self.SILENT_EXE_TEXT, fmt)
            self.screen_lines.clear()
            self.add_screen_line("Running silently (no console output)", "#38bdf8")
            self._silent_shown = True

    def confirm_clear_logs(self):
        reply = QMessageBox.question(
            self, "Confirm Clear",
            f"Are you sure you want to clear logs for '{self.config['name']}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.log_batch_queue.clear()
            self.screen_lines.clear()
            self._screen_cur = []
            self.log_terminal.clear()
            self.web_reset()
            self.is_placeholder_active = False
            self.at_line_start = True
            self.silent_detect_timer.stop()
            logger.info(f"Cleared logs for {self.config['name']}")

    def apply_font_settings(self):
        font = QFont(self.main_window.config.get("font_family", "Consolas"), self.main_window.config.get("font_size", 10))
        self.log_terminal.setFont(font)
        self.log_terminal.setMaximumBlockCount(self.main_window.config.get("max_log_lines", 2500))

    def reset_log_document(self, fragment):
        term = self.log_terminal
        new_doc = QTextDocument()
        new_doc.setDocumentLayout(QPlainTextDocumentLayout(new_doc))
        new_doc.setDefaultFont(term.font())
        new_doc.setMaximumBlockCount(self.main_window.config.get("max_log_lines", 2500))
        term.setDocument(new_doc)
        self._log_doc = new_doc
        cursor = term.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertFragment(fragment)
        sb = term.verticalScrollBar()
        sb.setValue(sb.maximum())

    def send_input(self, text):
        """Send one line to the program. The text is not logged; it can be a code or a name."""
        if not self.process or self.process.state() != QProcess.ProcessState.Running:
            self.enqueue_log("[Input] The program is not running.\n", "#ecc94b")
            return False
        self.process.write((text + "\n").encode("utf-8"))
        self.enqueue_log("\n[Input] Reply sent.\n", "#63b3ed")
        self.at_line_start = True
        return True

    def watch_for_qr(self, text):
        matrix = self.qr_scanner.feed(text)
        if matrix:
            first = self.qr_matrix is None
            self.qr_matrix = matrix
            if first:
                self.show_qr()
            elif self.qr_dialog:
                self.qr_dialog.set_matrix(matrix)
        elif self.qr_matrix and "Successfully logged on" in text:
            self.clear_qr()

    def show_qr(self, parent=None):
        if not self.qr_matrix:
            self.enqueue_log("[QR] No QR code has been shown by this program.\n", "#ecc94b")
            return
        # A child of the window in front, so it stays usable while the log window is open.
        parent = parent or QApplication.activeModalWidget() or self.main_window
        if self.qr_dialog:
            self.qr_dialog.close()
        self.qr_dialog = QrDialog(self.config.get("name", ""), parent)
        self.qr_dialog.set_matrix(self.qr_matrix)
        self.qr_dialog.finished.connect(self.forget_qr_dialog)
        self.qr_dialog.show()

    def forget_qr_dialog(self, *_):
        self.qr_dialog = None

    def clear_qr(self):
        self.qr_matrix = None
        self.qr_scanner = QrScanner()
        dialog, self.qr_dialog = self.qr_dialog, None
        if dialog:
            try:
                dialog.close()
            except RuntimeError:          # already destroyed together with its parent window
                pass

    def open_expanded_logs(self):
        dialog = ExpandedLogDialog(self, self.main_window)
        dialog.exec()

    def clean_port_instant(self, port, from_async_thread=False):
        if not port:
            return
        pids = get_pids_for_port(port)
        for pid in pids:
            if from_async_thread:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=CREATE_NO_WINDOW,
                        timeout=2.0
                    )
                except Exception:
                    pass
            else:
                QProcess.startDetached("taskkill", ["/PID", str(pid), "/T", "/F"])

            msg = f"[Port Manager] Port {port} freed (PID: {pid})\n"
            if from_async_thread:
                try:
                    self.async_log_signal.emit(msg, "#ecc94b")
                except (RuntimeError, TypeError):
                    pass
            else:
                self.enqueue_log(msg, "#ecc94b")

    def kill_stale_instances(self):
        """Stop leftover instances of the same .exe (e.g. after a self-restart or a dashboard crash).

        Only processes with exactly the same exe path are stopped, never this card's own process."""

        if not PSUTIL_AVAILABLE:
            return
        cmd = str(self.config.get("cmd", ""))
        if not cmd.lower().endswith(".exe") or not os.path.isabs(cmd):
            return
        own_pid = self.process.processId() if self.process else 0
        killed = []
        for p in psutil.process_iter(["pid", "exe"]):
            try:
                exe = p.info.get("exe")
                if not exe or p.info["pid"] == own_pid or not same_path(exe, cmd):
                    continue
                for child in p.children(recursive=True):
                    try:
                        child.kill()
                    except psutil.Error:
                        pass
                p.kill()
                killed.append(p.info["pid"])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if killed:
            if psutil.wait_procs([psutil.Process(pid) for pid in killed if psutil.pid_exists(pid)], timeout=3):
                pass
            msg = f"[Stale Instance] Killed leftover process(es) of this program (PID: {', '.join(map(str, killed))})\n"
            logger.warning(f"'{self.config['name']}': {msg.strip()}")
            self.enqueue_log(msg, "#ecc94b")
            time.sleep(0.5)   # give Windows time to release the folder lock

    def build_environment(self):
        env = QProcessEnvironment.systemEnvironment()
        extra = self.config.get("env") or {}
        if isinstance(extra, dict):
            for key, value in extra.items():
                key = str(key).strip()
                if key:
                    env.insert(key, str(value))
        return env, extra

    def start_service(self):
        if self.process and self.process.state() != QProcess.ProcessState.NotRunning:
            return

        if self.main_window.config.get("clear_on_start", False):
            self.log_terminal.clear()

        self.restart_timer.stop()
        self.stop_requested = False

        self.show_placeholder()
        self._silent_shown = False
        self.silent_detect_timer.start(2500)
        self.at_line_start = True
        self.utf8_decoder.reset()
        self.clear_qr()
        self.ansi_state = new_ansi_state()
        self.ansi_pending = ""

        if self.config.get("port_to_clean"):
            logger.info(f"Checking port {self.config['port_to_clean']} for '{self.config['name']}'")
            self.clean_port_instant(self.config["port_to_clean"], from_async_thread=False)

        if self.config.get("kill_stale"):
            self.kill_stale_instances()

        if self.process:
            try:
                self.process.readyReadStandardOutput.disconnect()
                self.process.started.disconnect()
                self.process.finished.disconnect()
                self.process.errorOccurred.disconnect()
            except (TypeError, RuntimeError):
                pass
            self.process.deleteLater()

        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)

        if self.config.get("cwd") and os.path.exists(self.config["cwd"]):
            self.process.setWorkingDirectory(self.config["cwd"])

        env, extra = self.build_environment()
        self.process.setProcessEnvironment(env)
        if extra:
            logger.info(f"'{self.config['name']}' environment overrides: {', '.join(f'{k}={v}' for k, v in extra.items())}")

        self.process.readyReadStandardOutput.connect(self.handle_output)
        self.process.started.connect(self.on_started)
        self.process.finished.connect(self.on_finished)
        self.process.errorOccurred.connect(self.on_process_error)

        logger.info(f"Starting service '{self.config['name']}' -> {self.config['cmd']} {self.config.get('args', [])}")
        self.add_screen_line("--- Starting... ---", "#a0aec0")
        self.process.start(self.config["cmd"], self.config.get("args", []))

    def stop_service(self, confirm=True, wait_timeout=True):
        if self.restart_timer.isActive():
            self.restart_timer.stop()
            self.enqueue_log("[Restart] Pending relaunch cancelled.\n", "#ecc94b")
            logger.info(f"Cancelled pending relaunch of '{self.config['name']}'")

        if not self.process or self.process.state() == QProcess.ProcessState.NotRunning:
            return

        if confirm and self.main_window.config.get("confirm_stop", False):
            reply = QMessageBox.question(self, "Stop Service", f"Are you sure you want to stop {self.config['name']}?",
                                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return

        self.stop_requested = True

        self.stop_btn.setEnabled(False)
        self.stop_btn.setText("⏳ STOPPING...")
        self.stop_btn.setStyleSheet("background-color: #b91c1c; color: white; font-size: 10px; font-weight: bold; border-radius: 4px;")

        self.silent_detect_timer.stop()
        pid = self.process.processId()
        self.enqueue_log(f"\n[Teardown] Stopping process tree (PID: {pid})...\n", "#f87171")
        logger.info(f"Stopping service '{self.config['name']}' (PID: {pid})")

        def background_stop():
            if pid > 0:
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=CREATE_NO_WINDOW,
                        timeout=3.0
                    )
                except Exception:
                    pass
            if self.config.get("port_to_clean"):
                self.clean_port_instant(self.config["port_to_clean"], from_async_thread=True)
            try:
                self.async_log_signal.emit("[Teardown] Service fully stopped.\n", "#4ade80")
            except (RuntimeError, TypeError):
                pass

        QThreadPool.globalInstance().start(background_stop)

        proc = self.process
        if wait_timeout:
            timeout = self.main_window.config.get("kill_timeout_ms", 1500)

            def force_kill():
                try:
                    if proc.state() != QProcess.ProcessState.NotRunning:
                        proc.kill()
                except RuntimeError:
                    pass

            QTimer.singleShot(timeout, force_kill)
        else:
            proc.kill()

    def enqueue_log(self, text, color="#e2e8f0", bold=False):
        self.log_batch_queue.append((text, color, bold))
        if not self.batch_timer.isActive():
            self.batch_timer.start()

    def flush_log_batch(self):
        if not self.log_batch_queue:
            self.batch_timer.stop()
            return

        items = self.log_batch_queue
        self.log_batch_queue = []
        self.web_append(items)

        if self.is_placeholder_active:
            self.log_terminal.clear()
            self.is_placeholder_active = False
            self.silent_detect_timer.stop()

        self.log_terminal.setUpdatesEnabled(False)
        cursor = self.log_terminal.textCursor()
        cursor.beginEditBlock()
        cursor.movePosition(QTextCursor.MoveOperation.End)

        current_key = None
        current_fmt = QTextCharFormat()
        buffer = []

        for text, color_hex, bold in items:
            key = (color_hex, bold)
            if key != current_key:
                if buffer:
                    cursor.insertText("".join(buffer), current_fmt)
                    buffer = []
                current_key = key
                current_fmt = QTextCharFormat()
                current_fmt.setForeground(QColor(color_hex))
                current_fmt.setFontItalic(False)
                current_fmt.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
            buffer.append(text)

        if buffer:
            cursor.insertText("".join(buffer), current_fmt)

        cursor.endEditBlock()
        self.log_terminal.setUpdatesEnabled(True)

        if self.main_window.config.get("auto_scroll", True):
            sb = self.log_terminal.verticalScrollBar()
            sb.setValue(sb.maximum())

        self.batch_flushed.emit()

    def handle_output(self):
        chunks = []
        while self.process.bytesAvailable() > 0:
            chunks.append(bytes(self.process.readAllStandardOutput()))
        if not chunks:
            return

        raw_data = b"".join(chunks)
        text = self.utf8_decoder.decode(raw_data)
        if not text:
            return
        self.watch_for_qr(text)

        if '\r' in text:
            text = text.replace('\r\n', '\n')
            lines = text.split('\n')
            text = '\n'.join([l.split('\r')[-1] for l in lines])

        segments = self.parse_ansi_segments(text)
        if not segments:
            return

        self.capture_screen_segments(segments)

        if self.main_window.config.get("timestamps", True):
            now_str = datetime.now().strftime("[%H:%M:%S] ")
            stamped = []
            for seg_text, color, bold in segments:
                for line in seg_text.splitlines(keepends=True):
                    if self.at_line_start and line.strip():
                        stamped.append((now_str, TIMESTAMP_FG, False))
                    stamped.append((line, color, bold))
                    if line.strip() or line.endswith('\n'):
                        self.at_line_start = line.endswith('\n')
            segments = stamped
        else:
            self.at_line_start = segments[-1][0].endswith('\n')

        for seg_text, color, bold in segments:
            self.enqueue_log(seg_text, color, bold)

    def add_screen_line(self, line, color=DEFAULT_FG):
        line = line.replace("\t", "    ").strip()
        for _ in range(2):
            line = SCREEN_TS_RE.sub("", line, count=1)
        line = line.strip()
        if line:
            self.screen_lines.append([(line, color)])

    def commit_screen_line(self):
        segs = [(t.replace("\t", "    ").replace("\r", ""), c) for t, c in self._screen_cur]
        self._screen_cur = []
        for _ in range(2):
            m = SCREEN_TS_RE.match("".join(t for t, _ in segs))
            if not m or not m.end():
                break
            cut = m.end()
            new = []
            for t, c in segs:
                if cut >= len(t):
                    cut -= len(t)
                    continue
                new.append((t[cut:], c))
                cut = 0
            segs = new
        if segs:
            segs[0] = (segs[0][0].lstrip(), segs[0][1])
            segs[-1] = (segs[-1][0].rstrip(), segs[-1][1])
        segs = [(t, c) for t, c in segs if t]
        if segs:
            self.screen_lines.append(segs)

    def capture_screen_segments(self, segments):
        if self._silent_shown:
            self.screen_lines.clear()
            self._silent_shown = False
        for seg_text, color, _bold in segments:
            parts = seg_text.split("\n")
            for i, part in enumerate(parts):
                if part:
                    self._screen_cur.append((part, color))
                if i < len(parts) - 1:
                    self.commit_screen_line()
        if sum(len(t) for t, _ in self._screen_cur) > 300:
            self.commit_screen_line()

    def parse_ansi_segments(self, text):
        if not self.main_window.config.get("ansi_colors", True):
            self.ansi_pending = ""
            text = ANSI_ESCAPE_RE.sub('', text)
            return [(text, DEFAULT_FG, False)] if text else []

        if self.ansi_pending:
            text = self.ansi_pending + text
            self.ansi_pending = ""

        partial = ANSI_PARTIAL_RE.search(text)
        if partial:
            self.ansi_pending = partial.group(0)
            text = text[:partial.start()]

        segments = []
        pos = 0

        def emit(chunk):
            if chunk:
                color, bold = state_to_style(self.ansi_state)
                segments.append((chunk, color, bold))

        for m in ANSI_TOKEN_RE.finditer(text):
            emit(text[pos:m.start()])
            if m.group(3) == 'm':
                apply_sgr(self.ansi_state, m.group(1) or "")
            pos = m.end()
        emit(text[pos:])
        return segments

    def on_started(self):
        logger.info(f"'{self.config['name']}' ONLINE (PID: {self.process.processId()})")
        self.badge.setText("RUNNING")
        self.badge.setStyleSheet("background-color: #22543d; color: #68d391; border-radius: 4px; padding: 2px 6px; font-weight: bold;")
        self.status_dot.setStyleSheet("background-color: #48bb78; border-radius: 5px;")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.stop_btn.setText("⏹ STOP")
        self.stop_btn.setStyleSheet("""
            QPushButton { background-color: #e53e3e; color: #fff; font-size: 11px; font-weight: bold; border-radius: 4px; }
            QPushButton:hover { background-color: #f56565; }
        """)
        self.uptime_seconds = 0
        self.timer.start()

    def on_finished(self, exit_code, exit_status):
        self.silent_detect_timer.stop()
        self.timer.stop()
        self.has_finished = True
        logger.info(f"'{self.config['name']}' terminated (Code: {exit_code})")
        self.add_screen_line(f"--- Process exited (code {exit_code}) ---", "#fc8181" if exit_code else "#a0aec0")
        self.badge.setText("OFFLINE")
        self.badge.setStyleSheet("background-color: #742a2a; color: #fc8181; border-radius: 4px; padding: 2px 6px; font-weight: bold;")
        self.status_dot.setStyleSheet("background-color: #718096; border-radius: 5px;")
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setText("⏹ STOP")
        self.stop_btn.setStyleSheet("""
            QPushButton { background-color: #e53e3e; color: #fff; font-size: 11px; font-weight: bold; border-radius: 4px; }
            QPushButton:disabled { background-color: #442424; color: #7c5858; }
        """)

        if self.stop_requested:
            self.stop_requested = False
            self.fast_exit_count = 0
            self.enqueue_log(f"\n--- Process stopped (exit code {exit_code}) ---\n", "#a0aec0")
            return

        restart_codes = self.config.get("restart_exit_codes") or []
        requested_restart = exit_code in restart_codes

        if exit_code != 0 and self.uptime_seconds < self.FAST_EXIT_SECONDS:
            self.fast_exit_count += 1
        else:
            self.fast_exit_count = 0

        self.enqueue_log(
            f"\n--- Process terminated with exit code {exit_code} ---\n",
            "#a0aec0" if (exit_code == 0 or requested_restart) else "#f87171",
            bold=(exit_code != 0 and not requested_restart)
        )

        beep_enabled = self.main_window.config.get("beep_on_crash", True)

        if requested_restart:
            logger.info(f"'{self.config['name']}' requested a restart (exit code {exit_code})")
            if self.fast_exit_count >= self.MAX_FAST_RESTARTS:
                self.give_up_restarting(f"asked for a restart {self.fast_exit_count} times in a row within {self.FAST_EXIT_SECONDS}s of starting", beep_enabled)
                return
            self.enqueue_log(f"[Restart] Service asked to restart (exit code {exit_code}). Relaunching in 1 second...\n", "#ecc94b")
            self.restart_timer.start(1000)
            return

        if exit_code != 0 and beep_enabled:
            QApplication.beep()

        if exit_code != 0 and self.main_window.config.get("auto_restart_crashes", False):
            if self.fast_exit_count >= self.MAX_FAST_RESTARTS:
                self.give_up_restarting(f"crashed {self.fast_exit_count} times in a row within {self.FAST_EXIT_SECONDS}s of starting", False)
                return
            delay_ms = min(60000, 3000 * 2 ** max(0, self.fast_exit_count - 1))
            logger.info(f"Triggering auto-restart for {self.config['name']} in {delay_ms}ms")
            self.enqueue_log(f"[Auto-Restart] Relaunching in {delay_ms / 1000:g} seconds...\n", "#ecc94b")
            self.restart_timer.start(delay_ms)

    def give_up_restarting(self, reason, beep):
        logger.error(f"'{self.config['name']}' {reason}: not relaunching automatically")
        self.enqueue_log(f"[Restart] Giving up: the service {reason}. Fix the cause, then press START.\n", "#f87171", bold=True)
        self.fast_exit_count = 0
        if beep:
            QApplication.beep()

    def on_process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.silent_detect_timer.stop()
            detail = self.process.errorString() if self.process else "unknown error"
            logger.error(f"'{self.config['name']}' failed to start: {self.config['cmd']} ({detail})")
            self.enqueue_log(f"\n[Error] Could not start '{self.config['cmd']}': {detail}\n", "#f87171", bold=True)
            if self.main_window.config.get("beep_on_crash", True):
                QApplication.beep()

    def update_uptime(self):
        self.uptime_seconds += 1
        hours = self.uptime_seconds // 3600
        minutes = (self.uptime_seconds % 3600) // 60
        seconds = self.uptime_seconds % 60
        self.uptime_badge.setText(f"{hours:02}:{minutes:02}:{seconds:02}")

# -------------------------------------------------------------
# ADD PROCESS DIALOG
# -------------------------------------------------------------
class AddServiceDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add New Service / Script")
        self.resize(480, 380)
        self.setStyleSheet("""
            QDialog { background-color: #1a202c; color: #f7fafc; }
            QLabel { color: #cbd5e0; font-weight: bold; }
            QLineEdit {
                background-color: #2d3748;
                border: 1px solid #4a5568;
                color: white;
                padding: 5px;
                border-radius: 4px;
            }
        """)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit()
        self.desc_edit = QLineEdit()

        path_box = QHBoxLayout()
        self.path_edit = QLineEdit()
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self.browse_target)
        browse_btn.setStyleSheet("background-color: #4a5568; color: white; padding: 5px;")
        path_box.addWidget(self.path_edit)
        path_box.addWidget(browse_btn)

        self.args_edit = QLineEdit()
        self.cwd_edit = QLineEdit()
        self.port_edit = QLineEdit()
        self.port_edit.setPlaceholderText("Optional (e.g. 8000)")
        self.env_edit = QLineEdit()
        self.env_edit.setPlaceholderText("Optional, e.g. NO_SUPERVISOR=1; OTHER=value")

        form.addRow("Service Name:", self.name_edit)
        form.addRow("Description:", self.desc_edit)
        form.addRow("Executable / Script:", path_box)
        form.addRow("Arguments (Optional):", self.args_edit)
        form.addRow("Working Directory:", self.cwd_edit)
        form.addRow("Port Reservation:", self.port_edit)
        form.addRow("Environment (Optional):", self.env_edit)

        self.share_box = QComboBox()
        self.share_box.addItem("Own panel (with logs)", "")
        if parent is not None:
            ids = parent.service_ids()
            cfg = parent.config
            taken = {k for pair in shared_pairs(cfg, ids) for k in pair}
            for key, srv in zip(ids, parent.services):
                if key not in taken:
                    self.share_box.addItem(f"Share with {srv.get('name', '?')} (no logs)", key)
        form.addRow("Panel:", self.share_box)

        layout.addLayout(form)

        btn_row = QHBoxLayout()
        save_btn = QPushButton("Save & Add")
        save_btn.setStyleSheet("background-color: #38a169; color: white; font-weight: bold; padding: 6px;")
        save_btn.clicked.connect(self.save_and_close)
        btn_row.addStretch()
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def browse_target(self):
        file, _ = QFileDialog.getOpenFileName(self, "Select Executable", "", "Executables (*.exe *.bat *.cmd *.py);;All Files (*.*)")
        if file:
            self.path_edit.setText(file)
            if not self.name_edit.text():
                self.name_edit.setText(os.path.basename(file))
            if not self.cwd_edit.text():
                self.cwd_edit.setText(os.path.dirname(file))

    def save_and_close(self):
        if not self.name_edit.text() or not self.path_edit.text():
            QMessageBox.warning(self, "Validation Error", "Name and Target Path are required!")
            return
        self.accept()

    def get_data(self):
        path = self.path_edit.text().strip()
        raw_args = self.args_edit.text().strip()
        args = shlex.split(raw_args, posix=False) if raw_args else []

        if path.lower().endswith((".bat", ".cmd")):
            cmd = "cmd.exe"
            args = ["/d", "/c", f'"{path}"'] + args
        elif path.lower().endswith(".py"):
            cmd = "python"
            args = ["-u", path] + args
        else:
            cmd = path

        port = int(self.port_edit.text()) if self.port_edit.text().isdigit() else None

        env = {}
        for part in re.split(r'[;,]', self.env_edit.text()):
            if '=' in part:
                key, value = part.split('=', 1)
                key = key.strip()
                if key:
                    env[key] = value.strip()

        data = {
            "id": f"srv_{int(time.time())}",
            "name": self.name_edit.text(),
            "desc": self.desc_edit.text() or "Custom User Process",
            "cmd": cmd,
            "args": args,
            "cwd": self.cwd_edit.text() or (os.path.dirname(path) if os.path.exists(path) else ""),
            "port_to_clean": port
        }
        if env:
            data["env"] = env
        return data

# -------------------------------------------------------------
# HELPERS FOR SERVICE COMMANDS (Settings -> Services)
# -------------------------------------------------------------
def _unquote(s):
    s = s.strip()
    return s[1:-1] if len(s) >= 2 and s[0] == '"' and s[-1] == '"' else s

def split_service_command(srv):
    cmd = srv.get("cmd", "")
    args = list(srv.get("args") or [])
    low = cmd.lower()
    if (low in ("cmd.exe", "cmd") and len(args) >= 3 and args[0].lower() == "/d" and args[1].lower() == "/c"
            and _unquote(args[2]).lower().endswith((".bat", ".cmd"))):
        return _unquote(args[2]), args[3:]
    if low in ("python", "python.exe") and len(args) >= 2 and args[0] == "-u":
        return args[1], args[2:]
    return cmd, args

def format_args(args):
    return " ".join(f'"{a}"' if (" " in a and not (a.startswith('"') and a.endswith('"'))) else a for a in args)

def build_command(target, args_text):
    extra = [_unquote(t) for t in shlex.split(args_text, posix=False)] if args_text else []
    low = target.lower()
    if low.endswith((".bat", ".cmd")):
        return "cmd.exe", ["/d", "/c", f'"{target}"'] + extra
    if low.endswith(".py"):
        return "python", ["-u", target] + extra
    return target, extra

# -------------------------------------------------------------
# SETTINGS PANEL
# -------------------------------------------------------------
class SettingsDialog(QDialog):
    def __init__(self, config, services, parent=None, initial_tab=None):
        super().__init__(parent)
        self.config = config.copy()
        self.services = services
        self.service_forms = []
        self.font_edits = {}
        self.setWindowTitle("Global Preferences")
        self.resize(660, 740)
        self.setStyleSheet("""
            QDialog { background-color: #1a202c; color: #f7fafc; }
            QLabel { color: #cbd5e0; font-weight: bold; }
            QSpinBox, QComboBox, QLineEdit, QTimeEdit {
                background-color: #2d3748;
                border: 1px solid #4a5568;
                color: white;
                padding: 5px;
                border-radius: 4px;
            }
            QCheckBox { color: #cbd5e0; font-weight: bold; spacing: 6px; }
            QScrollArea { border: none; background: transparent; }
            QWidget#pageRoot { background-color: #1a202c; }
            QTabWidget::pane { border: 1px solid #2d3748; border-radius: 4px; }
            QTabBar::tab {
                background: #2d3748; color: #cbd5e0; padding: 6px 16px; margin-right: 2px;
                border-top-left-radius: 4px; border-top-right-radius: 4px; font-weight: bold;
            }
            QTabBar::tab:selected { background: #3182ce; color: white; }
            QGroupBox {
                color: #63b3ed; font-weight: bold; border: 1px solid #2d3748;
                border-radius: 6px; margin-top: 12px; padding-top: 10px;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
        """)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.font_size_box = QSpinBox()
        self.font_size_box.setRange(7, 24)
        self.font_size_box.setValue(self.config.get("font_size", 10))
        form.addRow("1. Terminal Font Size:", self.font_size_box)

        self.font_family_box = QComboBox()
        self.font_family_box.addItems(["Consolas", "Courier New", "Lucida Console", "Segoe UI Mono"])
        self.font_family_box.setCurrentText(self.config.get("font_family", "Consolas"))
        form.addRow("2. Terminal Font Family:", self.font_family_box)

        self.autoscroll_box = QCheckBox("Enable continuous scroll-to-bottom")
        self.autoscroll_box.setChecked(self.config.get("auto_scroll", True))
        form.addRow("3. Auto-Scroll Logs:", self.autoscroll_box)

        self.timestamps_box = QCheckBox("Prepend [HH:MM:SS] to incoming stdout/stderr")
        self.timestamps_box.setChecked(self.config.get("timestamps", True))
        form.addRow("4. Add Timestamps:", self.timestamps_box)

        self.confirm_stop_box = QCheckBox("Ask confirmation dialog before stopping service")
        self.confirm_stop_box.setChecked(self.config.get("confirm_stop", False))
        form.addRow("5. Stop Confirmation:", self.confirm_stop_box)

        self.timeout_box = QSpinBox()
        self.timeout_box.setRange(500, 10000)
        self.timeout_box.setSingleStep(500)
        self.timeout_box.setValue(self.config.get("kill_timeout_ms", 1500))
        form.addRow("6. Force Kill Delay (ms):", self.timeout_box)

        self.opacity_box = QSpinBox()
        self.opacity_box.setRange(40, 100)
        self.opacity_box.setSingleStep(5)
        self.opacity_box.setValue(self.config.get("window_opacity", 100))
        form.addRow("7. Window Opacity (%):", self.opacity_box)

        self.clear_start_box = QCheckBox("Automatically clear old logs before launching")
        self.clear_start_box.setChecked(self.config.get("clear_on_start", False))
        form.addRow("8. Clean Slate Start:", self.clear_start_box)

        self.beep_box = QCheckBox("Trigger system sound if process exits with error")
        self.beep_box.setChecked(self.config.get("beep_on_crash", True))
        form.addRow("9. Alert on Crash:", self.beep_box)

        self.auto_restart_box = QCheckBox("Automatically attempt relaunch if crashed")
        self.auto_restart_box.setChecked(self.config.get("auto_restart_crashes", False))
        form.addRow("10. Auto-Restart Crashes:", self.auto_restart_box)

        self.max_lines_box = QSpinBox()
        self.max_lines_box.setRange(500, 50000)
        self.max_lines_box.setSingleStep(500)
        self.max_lines_box.setValue(self.config.get("max_log_lines", 2500))
        form.addRow("11. Max Buffer Lines per Card:", self.max_lines_box)

        self.ansi_box = QCheckBox("Render ANSI colors from process output (otherwise stripped)")
        self.ansi_box.setChecked(self.config.get("ansi_colors", True))
        form.addRow("12. Colored Output:", self.ansi_box)

        self.screen_interval_box = QSpinBox()
        self.screen_interval_box.setRange(1, 60)
        self.screen_interval_box.setSuffix(" s")
        self.screen_interval_box.setValue(int(self.config.get("screen_interval", 20)))
        form.addRow("13. Smart Screen Refresh:", self.screen_interval_box)

        self.screen_brightness_box = QSpinBox()
        self.screen_brightness_box.setRange(0, 100)
        self.screen_brightness_box.setSingleStep(5)
        self.screen_brightness_box.setSuffix(" %")
        self.screen_brightness_box.setValue(int(self.config.get("screen_brightness", 30)))
        form.addRow("14. Smart Screen Brightness:", self.screen_brightness_box)

        self.clock_seconds_box = QCheckBox("Show seconds on the Smart Screen clock (HH:MM:SS)")
        self.clock_seconds_box.setChecked(self.config.get("screen_clock_seconds", False))
        form.addRow("15. Clock Seconds:", self.clock_seconds_box)

        self.night_enabled_box = QCheckBox("Turn off the screen during set hours (bedtime)")
        self.night_enabled_box.setChecked(self.config.get("screen_night_enabled", False))
        form.addRow("16. Night Mode:", self.night_enabled_box)

        self.night_start_edit = QTimeEdit()
        self.night_start_edit.setDisplayFormat("HH:mm")
        t = QTime.fromString(str(self.config.get("screen_night_start", "23:00")), "HH:mm")
        self.night_start_edit.setTime(t if t.isValid() else QTime(23, 0))
        form.addRow("17. Night Starts At:", self.night_start_edit)

        self.night_end_edit = QTimeEdit()
        self.night_end_edit.setDisplayFormat("HH:mm")
        t = QTime.fromString(str(self.config.get("screen_night_end", "07:00")), "HH:mm")
        self.night_end_edit.setTime(t if t.isValid() else QTime(7, 0))
        form.addRow("18. Night Ends At:", self.night_end_edit)

        general = QWidget()
        general.setObjectName("pageRoot")
        general.setLayout(form)
        general_scroll = QScrollArea()
        general_scroll.setWidgetResizable(True)
        general_scroll.setFrameShape(QFrame.Shape.NoFrame)
        general_scroll.setWidget(general)

        self.tabs = QTabWidget()
        self.tabs.addTab(general_scroll, "General")
        self.tabs.addTab(self.build_paths_tab(), "Paths")
        self.tabs.addTab(self.build_services_tab(), "Services")
        self.tabs.addTab(self.build_minecraft_tab(), "Minecraft")
        self.tabs.addTab(self.build_sensor_tab(), "Sensor")
        self.tabs.addTab(self.build_clock_tab(), "Clock")
        self.tabs.addTab(self.build_layout_tab(), "Layout")

        if initial_tab:
            for i in range(self.tabs.count()):
                if self.tabs.tabText(i) == initial_tab:
                    self.tabs.setCurrentIndex(i)

        layout.addWidget(self.tabs)

        save_btn = QPushButton("Apply Settings Instantly")
        save_btn.setStyleSheet("background-color: #3182ce; color: white; font-weight: bold; padding: 8px; border-radius: 4px;")
        save_btn.clicked.connect(self.save)
        layout.addWidget(save_btn)

    def make_path_row(self, value, mode, file_filter="All Files (*.*)"):
        edit = QLineEdit(value)
        btn = QPushButton("Browse...")
        btn.setStyleSheet("background-color: #4a5568; color: white; padding: 5px;")
        btn.clicked.connect(lambda _=False, e=edit, m=mode, f=file_filter: self.browse_into(e, m, f))
        row = QHBoxLayout()
        row.addWidget(edit)
        row.addWidget(btn)
        return edit, row

    def browse_into(self, edit, mode, file_filter):
        start = edit.text().strip()
        if mode == "dir":
            path = QFileDialog.getExistingDirectory(self, "Select Folder", start)
        elif mode == "savefile":
            path, _ = QFileDialog.getSaveFileName(self, "Select File", start, file_filter)
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Select File", start, file_filter)
        if path:
            edit.setText(os.path.normpath(path))

    def build_paths_tab(self):
        page = QWidget()
        page.setObjectName("pageRoot")
        form = QFormLayout(page)

        self.lib_edit, row = self.make_path_row(self.config.get("turing_lib_path") or "", "dir")
        self.lib_edit.setPlaceholderText("empty = built-in" if BUNDLED_TURING_PATH else "empty = folder next to the app")
        form.addRow("Turing library folder:", row)

        font_filter = "Fonts (*.ttf *.otf);;All Files (*.*)"
        for kind, label in ((FONT_REGULAR, "Screen font (regular):"),
                            (FONT_BOLD, "Screen font (bold):"),
                            (FONT_MONO, "Screen font (logs):")):
            edit, row = self.make_path_row(resolve_font_path(self.config, kind), "file", font_filter)
            self.font_edits[kind] = edit
            form.addRow(label, row)

        self.log_dir_edit, row = self.make_path_row(
            self.config.get("default_log_dir", os.path.join(BASE_DIR, "logs")), "dir")
        form.addRow("Log storage folder:", row)

        self.app_log_edit, row = self.make_path_row(
            self.config.get("app_log_file") or DEFAULT_APP_LOG_FILE, "savefile", "Log Files (*.log);;All Files (*.*)")
        form.addRow("Dashboard app log file:", row)

        note = QLabel(
            f"Settings file (fixed location next to the script):\n{CONFIG_FILE}\n\n"
            "Fonts apply immediately. Changes to the Turing library folder and the app log file "
            "take effect after restarting the dashboard."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #a0aec0; font-weight: normal;")
        form.addRow(note)
        return page

    def build_services_tab(self):
        container = QWidget()
        container.setObjectName("pageRoot")
        vbox = QVBoxLayout(container)

        exe_filter = "Executables / Scripts (*.exe *.bat *.cmd *.py);;All Files (*.*)"
        for srv in self.services:
            box = QGroupBox(srv.get("name", "Service"))
            form = QFormLayout(box)

            name_edit = QLineEdit(srv.get("name", ""))
            desc_edit = QLineEdit(srv.get("desc", ""))
            target, extra = split_service_command(srv)
            orig_args = format_args(extra)
            target_edit, target_row = self.make_path_row(target, "file", exe_filter)
            args_edit = QLineEdit(orig_args)
            cwd_edit, cwd_row = self.make_path_row(srv.get("cwd", ""), "dir")
            port_edit = QLineEdit(str(srv["port_to_clean"]) if srv.get("port_to_clean") else "")
            port_edit.setPlaceholderText("Optional (e.g. 8000)")

            form.addRow("Name:", name_edit)
            form.addRow("Description:", desc_edit)
            form.addRow("Executable / Script:", target_row)
            form.addRow("Arguments:", args_edit)
            form.addRow("Working Directory:", cwd_row)
            form.addRow("Port Reservation:", port_edit)
            vbox.addWidget(box)

            self.service_forms.append({
                "service": srv, "name": name_edit, "desc": desc_edit,
                "target": target_edit, "args": args_edit, "cwd": cwd_edit, "port": port_edit,
                "orig_target": target, "orig_args": orig_args,
            })

        note = QLabel("Changes apply the next time a service is started. Running services are not restarted.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #a0aec0; font-weight: normal;")
        vbox.addWidget(note)
        vbox.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(container)
        return scroll

    def build_sensor_tab(self):
        page = QWidget()
        page.setObjectName("pageRoot")
        form = QFormLayout(page)
        self.panel_mode_box = QComboBox()
        for key, label in PANEL_MODES:
            self.panel_mode_box.addItem(label, key)
        self.panel_mode_box.setCurrentIndex(
            max(0, self.panel_mode_box.findData(self.config.get("panel_mode", "auto"))))
        form.addRow("Sixth panel shows:", self.panel_mode_box)
        self.replace_box = QComboBox()
        self.replace_box.addItem("Nothing", "")
        self.replace_box.addItem("Minecraft Clients", "@mc")
        for i, srv in enumerate(self.services):
            self.replace_box.addItem(str(srv.get("name", "?")), str(srv.get("id") or i))
        self.replace_box.setCurrentIndex(
            max(0, self.replace_box.findData(self.config.get("sensor_replaces", ""))))
        form.addRow("Room sensor replaces:", self.replace_box)
        note = QLabel("When the sensor replaces a service, the Minecraft panel always shows the clients. "
                      "Replacing Minecraft Clients hides that panel. "
                      "A running service is replaced once you stop it.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #a0aec0; font-weight: normal;")
        form.addRow(note)
        self.sensor_file_edit, row = self.make_path_row(
            self.config.get("sensor_devices_file", ""), "file", "JSON (*.json)")
        self.sensor_file_edit.setPlaceholderText("empty = find devices.json automatically")
        form.addRow("devices.json:", row)
        self.temp_color_box = QComboBox()
        for name, code in (("White", "#f7fafc"), ("Gray", "#a0aec0")):
            swatch = QPixmap(14, 14)
            swatch.fill(QColor(code))
            self.temp_color_box.addItem(QIcon(swatch), name, code)
        self.temp_color_box.setCurrentIndex(
            max(0, self.temp_color_box.findData(self.config.get("sensor_temp_color", "#f7fafc"))))
        form.addRow("Temperature color:", self.temp_color_box)

        self.big_box = QGroupBox("Big mode")
        self.big_box.setCheckable(True)
        self.big_box.setChecked(bool(self.config.get("sensor_big")))
        big_form = QFormLayout(self.big_box)
        self.size_boxes = {}
        for key, label, default, low, high in (
                ("sensor_temp_size", "Temperature size (window + web):", 90, 30, 130),
                ("sensor_hum_size", "Humidity size (window + web):", 52, 18, 90),
                ("sensor_info_size", "Status text size (window + web):", 16, 9, 30),
                ("sensor_lcd_size", "Number size on small screen:", 60, 30, 76)):
            box = QSpinBox()
            box.setRange(low, high)
            box.setSuffix(" px")
            box.setValue(int(self.config.get(key, default)))
            self.size_boxes[key] = box
            big_form.addRow(label, box)
        self.lcd_status_box = QCheckBox("Show 'Last reading' on small screen")
        self.lcd_status_box.setChecked(bool(self.config.get("sensor_lcd_status", True)))
        self.lcd_full_box = QCheckBox("Sensor fills the whole small screen (hides services)")
        self.lcd_full_box.setChecked(bool(self.config.get("sensor_lcd_full")))
        big_form.addRow(self.lcd_status_box)
        big_form.addRow(self.lcd_full_box)
        form.addRow(self.big_box)
        self.history_box = QCheckBox("Record sensor history (also when the sensor is not shown)")
        self.history_box.setChecked(bool(self.config.get("sensor_history_enabled", True)))
        form.addRow(self.history_box)

        self.hum_boxes = {}
        for key, label, default in (("sensor_hum_good_min", "Good humidity from (blue):", 40),
                                    ("sensor_hum_good_max", "Good humidity up to (blue):", 60),
                                    ("sensor_hum_margin", "Yellow this far outside, then red:", 10)):
            box = QSpinBox()
            box.setRange(0, 100)
            box.setSuffix(" %")
            box.setValue(int(self.config.get(key, default)))
            self.hum_boxes[key] = box
            form.addRow(label, box)
        return page

    def build_clock_tab(self):
        page = QWidget()
        page.setObjectName("pageRoot")
        form = QFormLayout(page)
        self.clock_replace_box = QComboBox()
        for i in range(self.replace_box.count()):
            self.clock_replace_box.addItem(self.replace_box.itemText(i), self.replace_box.itemData(i))
        self.clock_replace_box.setCurrentIndex(
            max(0, self.clock_replace_box.findData(self.config.get("clock_replaces", ""))))
        form.addRow("Clock replaces:", self.clock_replace_box)

        self.clock_size_boxes = {}
        for key, label, default, low, high in CLOCK_SIZES:
            box = QSpinBox()
            box.setRange(low, high)
            box.setSuffix(" px")
            box.setValue(int(self.config.get(key, default)))
            self.clock_size_boxes[key] = box
            form.addRow(label, box)

        self.clock_color_boxes = {}
        for key, label, default in (("clock_time_color", "Time color:", "#f7fafc"),
                                    ("clock_date_color", "Date color:", "#a0aec0")):
            box = QComboBox()
            for name, code in CLOCK_COLORS:
                swatch = QPixmap(14, 14)
                swatch.fill(QColor(code))
                box.addItem(QIcon(swatch), name, code)
            box.setCurrentIndex(max(0, box.findData(self.config.get(key, default))))
            self.clock_color_boxes[key] = box
            form.addRow(label, box)

        self.clock_seconds2_box = QCheckBox("Show seconds")
        self.clock_seconds2_box.setChecked(self.clock_seconds_box.isChecked())
        # Same setting as on the General tab: keep both checkboxes in step.
        self.clock_seconds2_box.toggled.connect(self.clock_seconds_box.setChecked)
        self.clock_seconds_box.toggled.connect(self.clock_seconds2_box.setChecked)
        form.addRow(self.clock_seconds2_box)
        self.clock_date_box = QCheckBox("Show date on small screen")
        self.clock_date_box.setChecked(bool(self.config.get("clock_lcd_date", True)))
        form.addRow(self.clock_date_box)
        self.clock_full_box = QCheckBox("Clock fills the whole small screen (hides services)")
        self.clock_full_box.setChecked(bool(self.config.get("clock_lcd_full")))
        form.addRow(self.clock_full_box)
        note = QLabel("Sizes are maximums: text shrinks when it does not fit.")
        note.setStyleSheet("color: #a0aec0; font-weight: normal;")
        form.addRow(note)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    def build_layout_tab(self):
        page = QWidget()
        page.setObjectName("pageRoot")
        vbox = QVBoxLayout(page)
        hint = QLabel("Each line is one panel. Drag to change the order.\n"
                      "To put two services in one panel (without logs): click one, then press 'Combine with...'.")
        hint.setWordWrap(True)
        vbox.addWidget(hint)

        self.order_list = QListWidget()
        self.order_list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.order_list.setStyleSheet(
            "QListWidget { background-color: #10141d; color: #e2e8f0; border: 1px solid #2d3748; }"
            "QListWidget::item { padding: 8px; } QListWidget::item:selected { background-color: #2b6cb0; }")
        ids = [str(srv.get("id") or i) for i, srv in enumerate(self.services)]
        known = ids + ["@mc"]
        order = [k for k in dict.fromkeys(self.config.get("panel_order") or []) if k in known]
        order += [k for k in known if k not in order]
        replaced = {self.config.get("sensor_replaces"), self.config.get("clock_replaces")}
        partner = {}
        for a, b in shared_pairs(self.config, ids):
            if not {a, b} <= replaced:
                partner[a], partner[b] = b, a
        placed = set()
        for key in order:
            if key in replaced:                     # own line: the spot of the clock or sensor
                self.order_list.addItem(self.panel_item([key]))
            elif key not in placed:
                keys = [key, partner[key]] if key in partner else [key]
                placed.update(keys)
                self.order_list.addItem(self.panel_item(keys))
        vbox.addWidget(self.order_list)

        buttons = QHBoxLayout()
        self.combine_btn = QPushButton("\U0001F517 Combine with...")
        self.split_btn = QPushButton("\u2702 Split")
        up_btn, down_btn = QPushButton("\u25b2 Move up"), QPushButton("\u25bc Move down")
        for b in (self.combine_btn, self.split_btn, up_btn, down_btn):
            b.setStyleSheet("QPushButton { background-color: #4a5568; color: white; padding: 6px 10px;"
                            " border-radius: 4px; font-weight: bold; }"
                            " QPushButton:disabled { background-color: #2d3748; color: #718096; }")
        self.combine_btn.clicked.connect(self.show_combine_menu)
        self.split_btn.clicked.connect(self.split_panel)
        up_btn.clicked.connect(lambda _=False: self.move_panel(-1))
        down_btn.clicked.connect(lambda _=False: self.move_panel(1))
        buttons.addWidget(self.combine_btn)
        buttons.addWidget(self.split_btn)
        buttons.addStretch()
        buttons.addWidget(up_btn)
        buttons.addWidget(down_btn)
        vbox.addLayout(buttons)

        self.order_list.currentRowChanged.connect(self.update_layout_buttons)
        self.replace_box.currentIndexChanged.connect(self.label_panels)
        self.clock_replace_box.currentIndexChanged.connect(self.label_panels)
        self.label_panels()
        return page

    @staticmethod
    def panel_item(keys):
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, list(keys))
        return item

    def panel_names(self):
        names = {str(srv.get("id") or i): str(srv.get("name", "?")) for i, srv in enumerate(self.services)}
        names["@mc"] = "Minecraft Clients"
        return names

    def panel_rows(self):
        return [self.order_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.order_list.count())]

    def replaced_keys(self):
        return {self.replace_box.currentData(), self.clock_replace_box.currentData()} - {"", None}

    def solo_keys(self):
        return {keys[0] for keys in self.panel_rows() if len(keys) == 1}

    def shared_keys(self):
        return {k for keys in self.panel_rows() if len(keys) > 1 for k in keys}

    def sync_replaced_rows(self):
        """A shared service only has its own line while the clock or sensor uses that spot."""
        replaced, shared = self.replaced_keys(), self.shared_keys()
        for i in reversed(range(self.order_list.count())):
            keys = self.panel_rows()[i]
            if len(keys) == 1 and keys[0] in shared and keys[0] not in replaced:
                self.order_list.takeItem(i)
        for key in sorted(shared & replaced - self.solo_keys()):
            row = next(i for i, keys in enumerate(self.panel_rows()) if key in keys)
            self.order_list.insertItem(row + 1, self.panel_item([key]))

    def label_panels(self, *_):
        self.sync_replaced_rows()
        names = self.panel_names()
        sensor, clock = self.replace_box.currentData(), self.clock_replace_box.currentData()
        for i, keys in enumerate(self.panel_rows()):
            key = keys[0]
            if len(keys) > 1:
                text = f"\U0001F517 {'  +  '.join(names[k] for k in keys)}   (shared panel, no logs)"
            elif key == sensor:
                text = f"Room sensor (replaces {names[key]})"
            elif key == clock:
                text = f"Clock (replaces {names[key]})"
            else:
                text = "Minecraft clients / room sensor panel" if key == "@mc" else names[key]
            self.order_list.item(i).setText(text)
        self.update_layout_buttons()

    def combine_choices(self):
        """Services that can be combined with the selected line (including replaced services)."""
        rows, row = self.panel_rows(), self.order_list.currentRow()
        replaced, shared = self.replaced_keys(), self.shared_keys()
        if row < 0 or len(rows[row]) != 1 or rows[row][0] in shared | {"@mc"}:
            return []
        selected = rows[row][0]
        return [keys[0] for keys in rows
                if len(keys) == 1 and keys[0] not in shared | {"@mc", selected}
                and not {selected, keys[0]} <= replaced]

    def update_layout_buttons(self, *_):
        row = self.order_list.currentRow()
        self.combine_btn.setEnabled(bool(self.combine_choices()))
        self.split_btn.setEnabled(row >= 0 and len(self.panel_rows()[row]) > 1)

    def show_combine_menu(self):
        names = self.panel_names()
        menu = QMenu(self)
        menu.setStyleSheet("QMenu { background-color: #2d3748; color: white; }"
                           " QMenu::item:selected { background-color: #2b6cb0; }")
        for key in self.combine_choices():
            note = "   (the replaced app)" if key in self.replaced_keys() else ""
            menu.addAction(names[key] + note, lambda k=key: self.combine_panel(k))
        menu.exec(self.combine_btn.mapToGlobal(self.combine_btn.rect().bottomLeft()))

    def combine_panel(self, other):
        replaced = self.replaced_keys()
        selected = self.panel_rows()[self.order_list.currentRow()][0]
        # The shared panel goes on the line of the service that is not replaced.
        anchor, second = (other, selected) if selected in replaced else (selected, other)
        item = self.order_list.item(self.panel_rows().index([anchor]))
        if second not in replaced:
            self.order_list.takeItem(self.panel_rows().index([second]))
        item.setData(Qt.ItemDataRole.UserRole, [anchor, second])
        self.order_list.setCurrentItem(item)
        self.label_panels()

    def split_panel(self):
        row = self.order_list.currentRow()
        keys = self.panel_rows()[row]
        loose = [k for k in keys if k not in self.solo_keys()]
        self.order_list.takeItem(row)
        for offset, key in enumerate(loose):
            self.order_list.insertItem(row + offset, self.panel_item([key]))
        self.order_list.setCurrentRow(min(row, self.order_list.count() - 1))
        self.label_panels()

    def move_panel(self, step):
        row = self.order_list.currentRow()
        new = row + step
        if row < 0 or not 0 <= new < self.order_list.count():
            return
        item = self.order_list.takeItem(row)
        self.order_list.insertItem(new, item)
        self.order_list.setCurrentRow(new)

    def build_minecraft_tab(self):
        container = QWidget()
        container.setObjectName("pageRoot")
        vbox = QVBoxLayout(container)

        form = QFormLayout()
        self.mc_host_edit = QLineEdit(self.config.get("mc_server_host", ""))
        self.mc_host_edit.setPlaceholderText("e.g. mc.example.com  (empty = any host)")
        self.mc_port_box = QSpinBox()
        self.mc_port_box.setRange(1, 65535)
        self.mc_port_box.setValue(int(self.config.get("mc_server_port") or 25565))

        form.addRow("Server address:", self.mc_host_edit)
        form.addRow("Server port:", self.mc_port_box)
        vbox.addLayout(form)

        box = QGroupBox(f"Clients (max {MC_MAX_CLIENTS})")
        box_layout = QVBoxLayout(box)

        self.mc_table = QTableWidget(0, 3)
        self.mc_table.setHorizontalHeaderLabels(["Display name", "Match text (in Java command line)", "Log file (empty = auto)"])
        self.mc_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.mc_table.verticalHeader().setVisible(False)
        self.mc_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.mc_table.setStyleSheet("""
            QTableWidget { background-color: #10141d; color: #e2e8f0; gridline-color: #283141;
                           border: 1px solid #2d3748; border-radius: 4px; }
            QTableWidget::item:selected { background-color: #2b6cb0; color: white; }
            QHeaderView::section { background-color: #2d3748; color: #cbd5e0; padding: 4px;
                                   border: none; font-weight: bold; }
        """)

        for c in (self.config.get("mc_clients") or [])[:MC_MAX_CLIENTS]:
            self.add_mc_row(str(c.get("name", "")), str(c.get("match", "")), str(c.get("log", "")))

        box_layout.addWidget(self.mc_table)

        btns = QHBoxLayout()
        add_btn = QPushButton("➕ Add")
        add_btn.clicked.connect(self.on_add_mc)
        del_btn = QPushButton("🗑 Remove selected")
        del_btn.clicked.connect(self.on_remove_mc)
        det_btn = QPushButton("🔍 Detect running instances")
        det_btn.clicked.connect(self.on_detect_mc)
        log_btn = QPushButton("📂 Choose log file")
        log_btn.clicked.connect(self.on_browse_mc_log)

        for b in (add_btn, del_btn, det_btn, log_btn):
            b.setStyleSheet("background-color: #4a5568; color: white; padding: 6px 10px; border-radius: 4px; font-weight: bold;")
            btns.addWidget(b)
        btns.addStretch()
        box_layout.addLayout(btns)

        vbox.addWidget(box)

        loc_box = QGroupBox("Locations (searched in the client log, case-insensitive; separate terms with | )")
        loc_layout = QVBoxLayout(loc_box)
        self.loc_table = QTableWidget(0, 2)
        self.loc_table.setHorizontalHeaderLabels(["Location name", "Terms"])
        self.loc_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.loc_table.verticalHeader().setVisible(False)
        self.loc_table.setStyleSheet(self.mc_table.styleSheet())
        for loc in self.config.get("mc_locations") or []:
            self.add_loc_row(loc.get("name", ""), " | ".join(loc.get("terms", [])))
        loc_layout.addWidget(self.loc_table)
        lb = QHBoxLayout()
        la = QPushButton("➕ Add location")
        la.clicked.connect(lambda: self.add_loc_row("New", ""))
        ld = QPushButton("🗑 Remove selected")
        ld.clicked.connect(lambda: [self.loc_table.removeRow(r) for r in
                                    sorted({i.row() for i in self.loc_table.selectedIndexes()}, reverse=True)])
        for b in (la, ld):
            b.setStyleSheet("background-color: #4a5568; color: white; padding: 6px 10px; border-radius: 4px; font-weight: bold;")
            lb.addWidget(b)
        lb.addStretch()
        loc_layout.addLayout(lb)
        vbox.addWidget(loc_box)

        note = QLabel(
            "A client counts as ONLINE when a Java process whose command line contains the match text "
            "(case-insensitive) has an established TCP connection to the server address and port.\n"
            "Tip: 'Detect running instances' reads the Prism instance names from the running clients."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #a0aec0; font-weight: normal;")
        vbox.addWidget(note)
        vbox.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(container)
        return scroll

    def add_mc_row(self, name="", match="", log=""):
        r = self.mc_table.rowCount()
        self.mc_table.insertRow(r)
        self.mc_table.setItem(r, 0, QTableWidgetItem(name))
        self.mc_table.setItem(r, 1, QTableWidgetItem(match))
        self.mc_table.setItem(r, 2, QTableWidgetItem(log))
        self.mc_table.setRowHeight(r, 30)
        return r

    def add_loc_row(self, name="", terms=""):
        r = self.loc_table.rowCount()
        self.loc_table.insertRow(r)
        self.loc_table.setItem(r, 0, QTableWidgetItem(name))
        self.loc_table.setItem(r, 1, QTableWidgetItem(terms))
        self.loc_table.setRowHeight(r, 30)

    def on_add_mc(self):
        n = self.mc_table.rowCount()
        if n >= MC_MAX_CLIENTS:
            QMessageBox.information(self, "Limit Reached", f"Maximum {MC_MAX_CLIENTS} clients (Smart Screen layout).")
            return
        r = self.add_mc_row(f"Client {n + 1}", "", "")
        self.mc_table.setCurrentCell(r, 1)
        self.mc_table.editItem(self.mc_table.item(r, 1))

    def on_remove_mc(self):
        rows = sorted({i.row() for i in self.mc_table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.mc_table.removeRow(r)

    def on_browse_mc_log(self):
        r = self.mc_table.currentRow()
        if r < 0:
            QMessageBox.information(self, "Select a client", "Select a client row first.")
            return
        it = self.mc_table.item(r, 2)
        start = it.text() if it else ""
        path, _ = QFileDialog.getOpenFileName(self, "Select latest.log", start, "Log Files (*.log);;All Files (*.*)")
        if path:
            self.mc_table.setItem(r, 2, QTableWidgetItem(os.path.normpath(path)))

    def on_detect_mc(self):
        if not PSUTIL_AVAILABLE:
            QMessageBox.warning(self, "psutil missing", "Install psutil first:\n\npip install psutil")
            return
        found = []
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                if (p.info["name"] or "").lower() not in ("java.exe", "javaw.exe"):
                    continue
                cmd = " ".join(p.info["cmdline"] or [])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            m = re.search(r'[/\\]instances[/\\]([^/\\]+)[/\\]', cmd)
            if m and m.group(1) not in found:
                found.append(m.group(1))

        existing = {self.mc_table.item(r, 1).text().strip().lower()
                    for r in range(self.mc_table.rowCount()) if self.mc_table.item(r, 1)}
        added = 0
        for name in found:
            if name.lower() in existing:
                continue
            if self.mc_table.rowCount() >= MC_MAX_CLIENTS:
                break
            self.add_mc_row(name, name, "")
            added += 1

        if not found:
            QMessageBox.information(self, "Nothing found", "No running Prism instances detected. Start your clients first.")
        elif not added:
            QMessageBox.information(self, "Up to date", "All detected instances are already in the list.")

    def apply_minecraft(self):
        def cell(table, r, c):
            it = table.item(r, c)
            return it.text().strip() if it else ""

        clients = []
        for r in range(self.mc_table.rowCount()):
            match = cell(self.mc_table, r, 1)
            if match:
                clients.append({"name": cell(self.mc_table, r, 0) or match, "match": match, "log": cell(self.mc_table, r, 2)})

        locations = []
        for r in range(self.loc_table.rowCount()):
            name = cell(self.loc_table, r, 0)
            raw = cell(self.loc_table, r, 1)
            terms = [t.strip() for t in raw.split("|") if t.strip()]
            if name and terms:
                locations.append({"name": name, "terms": terms})

        self.config["mc_server_host"] = self.mc_host_edit.text().strip()
        self.config["mc_server_port"] = self.mc_port_box.value()
        self.config["mc_clients"] = clients[:MC_MAX_CLIENTS]
        self.config["mc_locations"] = locations

    def apply_paths(self):
        lib_text = self.lib_edit.text().strip()
        lib_norm = os.path.normpath(lib_text) if lib_text else ""

        parsed = []
        for f in self.service_forms:
            target = f["target"].text().strip()
            args_text = f["args"].text().strip()
            if target != f["orig_target"] or args_text != f["orig_args"]:
                try:
                    parsed.append(build_command(target, args_text))
                except ValueError as e:
                    QMessageBox.warning(self, "Invalid Arguments",
                                        f"Could not parse the arguments of '{f['name'].text()}':\n{e}")
                    return False
            else:
                parsed.append(None)

        missing = []

        def check(label, path):
            path = (path or "").strip()
            if path and os.path.isabs(path) and not os.path.exists(path):
                missing.append(f"{label}: {path}")

        if lib_norm and not same_path(lib_norm, DEFAULT_TURING_LIB_PATH):    # the default is optional
            check("Turing library folder", lib_norm)
        font_values = {}
        for kind, edit in self.font_edits.items():
            font_values[kind] = edit.text().strip()
            if not same_path(font_values[kind], auto_font_path(effective_lib_path(lib_norm), kind)):    # untouched default
                check(f"Font ({kind})", font_values[kind])
        for f in self.service_forms:
            n = f["name"].text().strip() or f["service"].get("name", "service")
            check(f"{n} - executable/script", f["target"].text())
            check(f"{n} - working directory", f["cwd"].text())

        if missing:
            reply = QMessageBox.question(
                self, "Paths Not Found",
                "These paths do not exist:\n\n" + "\n".join(missing) + "\n\nSave anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return False

        self.config["turing_lib_path"] = lib_norm
        for kind, text in font_values.items():
            auto = auto_font_path(effective_lib_path(lib_norm), kind)
            self.config[f"font_{kind}"] = "" if (not text or same_path(text, auto)) else text
        self.config["default_log_dir"] = self.log_dir_edit.text().strip()
        self.config["app_log_file"] = self.app_log_edit.text().strip() or DEFAULT_APP_LOG_FILE

        for f, result in zip(self.service_forms, parsed):
            srv = f["service"]
            srv["name"] = f["name"].text().strip() or srv.get("name", "")
            srv["desc"] = f["desc"].text().strip()
            if result is not None:
                srv["cmd"], srv["args"] = result
            srv["cwd"] = f["cwd"].text().strip()
            port_text = f["port"].text().strip()
            srv["port_to_clean"] = int(port_text) if port_text.isdigit() else None
        return True

    def save(self):
        self.config["font_size"] = self.font_size_box.value()
        self.config["font_family"] = self.font_family_box.currentText()
        self.config["auto_scroll"] = self.autoscroll_box.isChecked()
        self.config["timestamps"] = self.timestamps_box.isChecked()
        self.config["confirm_stop"] = self.confirm_stop_box.isChecked()
        self.config["kill_timeout_ms"] = self.timeout_box.value()
        self.config["window_opacity"] = self.opacity_box.value()
        self.config["clear_on_start"] = self.clear_start_box.isChecked()
        self.config["beep_on_crash"] = self.beep_box.isChecked()
        self.config["auto_restart_crashes"] = self.auto_restart_box.isChecked()
        self.config["max_log_lines"] = self.max_lines_box.value()
        self.config["ansi_colors"] = self.ansi_box.isChecked()
        self.config["screen_interval"] = self.screen_interval_box.value()
        self.config["screen_brightness"] = self.screen_brightness_box.value()
        self.config["screen_clock_seconds"] = self.clock_seconds_box.isChecked()
        self.config["screen_night_enabled"] = self.night_enabled_box.isChecked()
        self.config["screen_night_start"] = self.night_start_edit.time().toString("HH:mm")
        self.config["screen_night_end"] = self.night_end_edit.time().toString("HH:mm")
        self.apply_minecraft()
        self.config["panel_mode"] = self.panel_mode_box.currentData()
        self.config["sensor_replaces"] = self.replace_box.currentData()
        self.config["clock_replaces"] = self.clock_replace_box.currentData()
        for key, box in self.clock_size_boxes.items():
            self.config[key] = box.value()
        for key, box in self.clock_color_boxes.items():
            self.config[key] = box.currentData()
        self.config["clock_lcd_date"] = self.clock_date_box.isChecked()
        self.config["clock_lcd_full"] = self.clock_full_box.isChecked()
        if self.config["clock_replaces"] and self.config["clock_replaces"] == self.config["sensor_replaces"]:
            QMessageBox.warning(self, "Same Panel", "The sensor and clock cannot replace the same panel.")
            return
        rows = self.panel_rows()
        shares = [keys for keys in rows if len(keys) > 1]
        replaced = self.replaced_keys()
        if any(set(keys) <= replaced for keys in shares):
            QMessageBox.warning(self, "Shared Panel",
                                "The sensor and clock cannot replace both services of one shared panel.\n"
                                "Split that panel first (Layout tab).")
            return
        self.config["shared_spots"] = shares
        solo = self.solo_keys()
        self.config["panel_order"] = [k for keys in rows for k in keys if len(keys) == 1 or k not in solo]
        self.config["sensor_devices_file"] = self.sensor_file_edit.text().strip()
        self.config["sensor_temp_color"] = self.temp_color_box.currentData()
        self.config["sensor_big"] = self.big_box.isChecked()
        self.config["sensor_history_enabled"] = self.history_box.isChecked()
        for key, box in self.size_boxes.items():
            self.config[key] = box.value()
        self.config["sensor_lcd_status"] = self.lcd_status_box.isChecked()
        self.config["sensor_lcd_full"] = self.lcd_full_box.isChecked()
        for key, box in self.hum_boxes.items():
            self.config[key] = box.value()
        if not self.apply_paths():
            return
        self.accept()

# -------------------------------------------------------------
# MINECRAFT CLIENTS CARD (main window)
# -------------------------------------------------------------
class MinecraftCard(QFrame):
    STATES = {
        "connected": ("#68d391", "#22543d", "ONLINE"),
        "noconn":    ("#ecc94b", "#604c18", "NO SERVER"),
        "off":        ("#fc8181", "#742a2a", "OFFLINE"),
    }
    BADGE_CSS = "padding: 2px 6px; border-radius: 4px; font-size: 10px; font-weight: bold;"

    def __init__(self, main_window, sensor_only=False):
        super().__init__()
        self.main_window = main_window
        self.sensor_only = sensor_only
        self.rows = []
        self._head_key = None
        self.setObjectName("Card")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)

        self.status_dot = QLabel()
        self.status_dot.setFixedSize(10, 10)
        self.status_dot.setStyleSheet("background-color: #718096; border-radius: 5px;")
        header.addWidget(self.status_dot)

        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title = self.title_label = QLabel("Minecraft Clients")
        title.setStyleSheet("font-size: 13px; font-weight: bold; color: #f7fafc;")
        self.sub_label = QLabel("Waiting for first check...")
        self.sub_label.setStyleSheet("font-size: 10px; color: #a0aec0;")
        title_box.addWidget(title)
        title_box.addWidget(self.sub_label)
        header.addLayout(title_box)

        header.addStretch()

        self.badge = QLabel("-")
        self.badge.setStyleSheet(f"background-color: #2d3748; color: #cbd5e0; {self.BADGE_CSS}")
        header.addWidget(self.badge)
        layout.addLayout(header)

        self.panel = QFrame()
        self.panel.setObjectName("mcPanel")
        self.panel.setStyleSheet(
            "#mcPanel { background-color: #10141d; border: 1px solid #283141; border-radius: 4px; }")
        self.rows_box = QVBoxLayout(self.panel)
        self.rows_box.setContentsMargins(8, 4, 8, 4)
        self.rows_box.setSpacing(0)

        self.empty_label = QLabel("No clients configured.")
        self.empty_label.setStyleSheet("color: #64748b; font-size: 11px; font-style: italic; padding: 4px;")
        self.rows_box.addWidget(self.empty_label)
        self.rows_box.addStretch(1)

        layout.addWidget(self.panel, 1)

        self.sensor_panel = QFrame()
        self.sensor_panel.setObjectName("mcPanel")
        self.sensor_panel.setStyleSheet(self.panel.styleSheet())
        sensor_box = QVBoxLayout(self.sensor_panel)
        sensor_box.addStretch()
        self.temp_label = QLabel()
        self.hum_label = QLabel()
        self.sensor_status = QLabel()
        for lab, css in ((self.temp_label, "font-size: 44px; font-weight: bold; color: #f7fafc;"),
                         (self.hum_label, "font-size: 24px; font-weight: bold; color: #63b3ed;"),
                         (self.sensor_status, "font-size: 11px; color: #a0aec0;")):
            lab.setStyleSheet(css + " background: transparent;")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setWordWrap(True)
            sensor_box.addWidget(lab)
        sensor_box.addStretch()
        # The panel may never make the card bigger; the text adapts.
        self.sensor_panel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.sensor_panel.installEventFilter(self)
        self.sensor_panel.hide()
        layout.addWidget(self.sensor_panel, 1)

        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(6)
        self.edit_btn = QPushButton("⚙ Edit Clients")
        self.edit_btn.setFixedHeight(30)
        self.edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_btn.setStyleSheet("""
            QPushButton { background-color: #2b6cb0; color: #fff; font-size: 11px; font-weight: bold; border-radius: 4px; border: none; }
            QPushButton:hover { background-color: #3182ce; }
        """)
        tab = "Sensor" if sensor_only else "Minecraft"
        if sensor_only:
            self.edit_btn.setText("⚙ Sensor Settings")
        self.edit_btn.clicked.connect(lambda: self.main_window.open_settings(tab=tab))
        btn_bar.addWidget(self.edit_btn)
        self.mode_btn = QPushButton()
        self.mode_btn.setFixedHeight(30)
        self.mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_btn.setStyleSheet(self.edit_btn.styleSheet())
        self.mode_btn.clicked.connect(self.cycle_mode)
        btn_bar.addWidget(self.mode_btn)
        layout.addLayout(btn_bar)

        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()

        self.refresh()

    def _clear_rows(self):
        for r in self.rows:
            self.rows_box.removeWidget(r["widget"])
            r["widget"].deleteLater()
        self.rows = []

    def _build_rows(self, count):
        self._clear_rows()
        for _ in range(count):
            w = QFrame()
            w.setObjectName("mcRow")
            w.setFixedHeight(36)
            w.setStyleSheet("#mcRow { border: none; border-bottom: 1px solid #1c2431; }")
            h = QHBoxLayout(w)
            h.setContentsMargins(2, 0, 2, 0)
            h.setSpacing(8)

            dot = QLabel()
            dot.setFixedSize(10, 10)
            name = QLabel()
            name.setStyleSheet("font-size: 12px; font-weight: bold; color: #f7fafc; background: transparent;")
            loc = QLabel()
            loc.setStyleSheet("font-size: 11px; color: #63b3ed; background: transparent;")
            since = QLabel()
            since.setStyleSheet("font-size: 11px; color: #a0aec0; font-family: Consolas; background: transparent;")
            badge = QLabel()
            badge.setFixedWidth(80)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

            h.addWidget(dot)
            h.addWidget(name)
            h.addWidget(loc)
            h.addStretch()
            h.addWidget(since)
            h.addWidget(badge)

            self.rows_box.insertWidget(self.rows_box.count() - 1, w)
            self.rows.append({"widget": w, "dot": dot, "name": name, "loc": loc,
                              "since": since, "badge": badge, "state": None})

    def eventFilter(self, obj, event):
        if obj is getattr(self, "sensor_panel", None) and event.type() == QEvent.Type.Resize:
            self.fit_sensor()
        return super().eventFilter(obj, event)

    def fit_sensor(self):
        cfg = self.main_window.config
        sizes = sensor_sizes(cfg)
        hum_text = self.hum_label.text().replace(" humidity", "")
        items = ((self.temp_label, sizes["temp"], cfg.get("sensor_temp_color", "#f7fafc"), True),
                 (self.hum_label, sizes["hum"], HUM_CSS[humidity_level(cfg, hum_text)], True),
                 (self.sensor_status, sizes["info"], "#a0aec0", False))
        need_w, need_h = 1, 0
        for lab, px, _, bold in items:
            font = QFont(lab.font())
            font.setPixelSize(px)
            font.setBold(bold)
            metrics = QFontMetrics(font)
            need_h += metrics.height()
            if bold:
                need_w = max(need_w, metrics.horizontalAdvance(lab.text()))
        width = self.sensor_panel.width() - 32
        height = self.sensor_panel.height() - 40
        scale = max(0.2, min(1.0, width / need_w, height / max(1, need_h)))
        for lab, px, color, bold in items:
            css = (f"font-size: {max(9, int(px * scale))}px; font-weight: {'bold' if bold else 'normal'}; "
                   f"color: {color}; background: transparent;")
            if lab.styleSheet() != css:
                lab.setStyleSheet(css)

    def cycle_mode(self):
        mw = self.main_window
        keys = [k for k, _ in PANEL_MODES]
        current = mw.config.get("panel_mode", "auto")
        mw.config["panel_mode"] = keys[(keys.index(current) + 1) % len(keys)] if current in keys else "auto"
        save_all_data(mw.config, mw.services)
        self.refresh()
        worker = getattr(mw, "screen_worker", None)
        if worker is not None:
            worker.request_update()

    def refresh(self):
        cfg = self.main_window.config
        mode = cfg.get("panel_mode", "auto")
        self.mode_btn.setText({"auto": "View: Auto", "minecraft": "View: Minecraft",
                               "sensor": "View: Sensor"}.get(mode, "View: Auto"))
        sensor_view = self.sensor_only or panel_view(self.main_window) == "sensor"
        self.mode_btn.setVisible(not (self.sensor_only or getattr(self.main_window, "replaced_id", "")))
        self.panel.setVisible(not sensor_view)
        self.sensor_panel.setVisible(sensor_view)
        self.title_label.setText("Room Sensor" if sensor_view else "Minecraft Clients")
        if sensor_view:
            temp, hum, status, fresh = self.main_window.sensor_monitor.view()
            self.temp_label.setText(temp)
            self.hum_label.setText(f"{hum} humidity")
            self.sensor_status.setText(status)
            self.fit_sensor()
            self.sub_label.setText("Smart Life T & H sensor")
            fg, bg, text = ("#68d391", "#22543d", "LIVE") if fresh else ("#ecc94b", "#604c18", "NO DATA")
            self.badge.setText(text)
            self.badge.setStyleSheet(f"background-color: {bg}; color: {fg}; {self.BADGE_CSS}")
            self.status_dot.setStyleSheet(f"background-color: {fg}; border-radius: 5px;")
            self._head_key = None
            return
        host = (cfg.get("mc_server_host") or "").strip() or "any host"
        self.sub_label.setText(f"{host}  ·  port {cfg.get('mc_server_port', 25565)}")

        mon = getattr(self.main_window, "mc_monitor", None)
        snap = list(mon.snapshot) if mon else []

        self.empty_label.setVisible(not snap)

        if len(snap) != len(self.rows):
            self._build_rows(len(snap))

        for row, c in zip(self.rows, snap):
            fg, bg, label = self.STATES[c["state"]]
            row["name"].setText(c["name"])
            row["since"].setText(c["since_text"])
            row["loc"].setText(f"· {c['location']}" if c.get("location") else "")
            if row["state"] != c["state"]:
                row["state"] = c["state"]
                row["dot"].setStyleSheet(f"background-color: {fg}; border-radius: 5px;")
                row["badge"].setText(label)
                row["badge"].setStyleSheet(f"background-color: {bg}; color: {fg}; {self.BADGE_CSS}")

        connected = sum(1 for c in snap if c["state"] == "connected")
        key = (connected, len(snap))
        if key != self._head_key:
            self._head_key = key
            if not snap:
                fg, bg, text = "#cbd5e0", "#2d3748", "-"
            else:
                text = f"{connected} / {len(snap)} ONLINE"
                if connected == len(snap):
                    fg, bg = "#68d391", "#22543d"
                elif connected == 0:
                    fg, bg = "#fc8181", "#742a2a"
                else:
                    fg, bg = "#ecc94b", "#604c18"
            self.badge.setText(text)
            self.badge.setStyleSheet(f"background-color: {bg}; color: {fg}; {self.BADGE_CSS}")
            self.status_dot.setStyleSheet(f"background-color: {fg}; border-radius: 5px;")

# -------------------------------------------------------------
# CLOCK CARD
# -------------------------------------------------------------
CLOCK_COLORS = (("White", "#f7fafc"), ("Gray", "#a0aec0"), ("Blue", "#63b3ed"), ("Cyan", "#4fd1c5"),
                ("Green", "#68d391"), ("Yellow", "#ecc94b"), ("Orange", "#f6ad55"), ("Red", "#fc8181"),
                ("Pink", "#f687b3"), ("Purple", "#b794f4"))

# (setting, label, default, minimum, maximum)
CLOCK_SIZES = (("clock_time_size", "Time size (window + web):", 110, 30, 200),
               ("clock_date_size", "Date size (window + web):", 22, 9, 60),
               ("clock_lcd_size", "Time size on small screen:", 96, 40, 120),
               ("clock_lcd_date_size", "Date size on small screen:", 17, 10, 40),
               ("clock_full_size", "Time size in full screen:", 290, 100, 320),
               ("clock_full_date_size", "Date size in full screen:", 40, 16, 80))


def clock_texts(cfg):
    now = datetime.now()
    fmt = "%H:%M:%S" if cfg.get("screen_clock_seconds", False) else "%H:%M"
    return now.strftime(fmt), now.strftime("%A %d %B %Y")


class ClockCard(QFrame):
    def __init__(self, main_window):
        super().__init__()
        self.main_window = main_window
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        title = QLabel("Clock")
        title.setStyleSheet("font-size: 13px; font-weight: bold; color: #f7fafc;")
        layout.addWidget(title)

        self.panel = QFrame()
        self.panel.setObjectName("clockPanel")
        self.panel.setStyleSheet(
            "#clockPanel { background-color: #10141d; border: 1px solid #283141; border-radius: 4px; }")
        self.panel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        box = QVBoxLayout(self.panel)
        box.addStretch()
        self.time_label = QLabel()
        self.date_label = QLabel()
        for lab in (self.time_label, self.date_label):
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(lab)
        box.addStretch()
        layout.addWidget(self.panel, 1)
        self.panel.installEventFilter(self)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self.refresh()
        return super().eventFilter(obj, event)

    def refresh(self):
        time_text, date_text = clock_texts(self.main_window.config)
        self.time_label.setText(time_text)
        self.date_label.setText(date_text)
        cfg = self.main_window.config
        items = ((self.time_label, int(cfg.get("clock_time_size", 110)),
                  cfg.get("clock_time_color", "#f7fafc"), True),
                 (self.date_label, int(cfg.get("clock_date_size", 22)),
                  cfg.get("clock_date_color", "#a0aec0"), False))
        need_w, need_h = 1, 0
        for lab, px, _, bold in items:
            font = QFont(lab.font())
            font.setPixelSize(px)
            font.setBold(bold)
            metrics = QFontMetrics(font)
            need_w = max(need_w, metrics.horizontalAdvance(lab.text()))
            need_h += metrics.height()
        scale = min(1.0, (self.panel.width() - 32) / need_w, (self.panel.height() - 30) / max(1, need_h))
        scale = max(0.1, scale)
        for lab, px, color, bold in items:
            css = (f"font-size: {max(9, int(px * scale))}px; font-weight: {'bold' if bold else 'normal'}; "
                   f"color: {color}; background: transparent;")
            if lab.styleSheet() != css:
                lab.setStyleSheet(css)


# -------------------------------------------------------------
# SHARED PANEL (two services in one card, no logs)
# -------------------------------------------------------------
class SharedCard(QFrame):
    """Shows status and buttons of two (hidden) ServiceCards; those still manage the processes."""
    def __init__(self, cards):
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)
        self.rows = []
        for card in cards:
            panel = QFrame()
            panel.setObjectName("sharedRow")
            panel.setStyleSheet(
                "#sharedRow { background-color: #10141d; border: 1px solid #283141; border-radius: 4px; }")
            box = QVBoxLayout(panel)
            head = QHBoxLayout()
            dot = QLabel()
            dot.setFixedSize(10, 10)
            head.addWidget(dot)
            titles = QVBoxLayout()
            titles.setSpacing(0)
            name, desc = QLabel(), QLabel()
            name.setStyleSheet("font-size: 13px; font-weight: bold; color: #f7fafc; background: transparent;")
            desc.setStyleSheet("font-size: 10px; color: #a0aec0; background: transparent;")
            titles.addWidget(name)
            titles.addWidget(desc)
            head.addLayout(titles)
            head.addStretch()
            uptime = QLabel()
            uptime.setStyleSheet("color: #a0aec0; font-family: Consolas; font-size: 11px; background: transparent;")
            head.addWidget(uptime)
            badge = QLabel()
            head.addWidget(badge)
            box.addStretch()
            box.addLayout(head)
            box.addStretch()

            buttons = QHBoxLayout()
            made = []
            for text, color, action, stretch in (
                    ("\u25b6 START", "#38a169", card.start_service, 3),
                    ("\u23f9 STOP", "#e53e3e", lambda _=False, c=card: c.stop_service(confirm=True), 3),
                    ("\u26f6 Log", "#2b6cb0", card.open_expanded_logs, 1)):
                b = QPushButton(text)
                b.setFixedHeight(30)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setStyleSheet(
                    f"QPushButton {{ background-color: {color}; color: #fff; font-size: 11px; font-weight: bold;"
                    " border-radius: 4px; border: none; }"
                    " QPushButton:disabled { background-color: #2d3748; color: #718096; }")
                b.clicked.connect(action)
                buttons.addWidget(b, stretch=stretch)
                made.append(b)
            box.addLayout(buttons)
            layout.addWidget(panel, 1)
            self.rows.append((card, dot, name, desc, uptime, badge, made[0], made[1]))

        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def refresh(self):
        for card, dot, name, desc, uptime, badge, start, stop in self.rows:
            running = bool(card.process and card.process.state() == QProcess.ProcessState.Running)
            name.setText(card.config.get("name", ""))
            desc.setText(card.config.get("desc", ""))
            uptime.setText(card.uptime_badge.text())
            badge.setText("RUNNING" if running else "OFFLINE")
            fg, bg = ("#68d391", "#22543d") if running else (
                ("#fc8181", "#742a2a") if card.has_finished else ("#cbd5e0", "#2d3748"))
            css = (f"background-color: {bg}; color: {fg}; padding: 2px 6px; border-radius: 4px;"
                   " font-size: 10px; font-weight: bold;")
            if badge.styleSheet() != css:
                badge.setStyleSheet(css)
                dot.setStyleSheet(f"background-color: {'#48bb78' if running else '#718096'}; border-radius: 5px;")
            start.setEnabled(card.start_btn.isEnabled())
            stop.setEnabled(card.stop_btn.isEnabled())
            stop.setText(card.stop_btn.text())


# -------------------------------------------------------------
# WEB DASHBOARD (read-only mirror of the main window)
# -------------------------------------------------------------
WEB_PAGE = r"""<!DOCTYPE html>
<html lang="nl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Operations Command Console</title>
<style>
:root{--log-font:Consolas,"Courier New",monospace;--log-size:10pt}
*{box-sizing:border-box}
html,body{height:100%;margin:0}
body{background:#141922;color:#f7fafc;font-family:"Segoe UI",system-ui,-apple-system,sans-serif;font-size:13px;
  display:flex;flex-direction:column;gap:10px;padding:12px 16px;overflow:hidden}
header{display:flex;align-items:center;justify-content:space-between}
h1{font-size:18px;font-weight:700;margin:0}
.subtitle{font-size:11px;color:#a0aec0}
.conn{font-size:11px;font-weight:700;padding:4px 10px;border-radius:4px;background:#22543d;color:#68d391}
.conn.off{background:#742a2a;color:#fc8181}
.conn.neutral{background:#2d3748;color:#cbd5e0}
.conn.warn{background:#604c18;color:#ecc94b}
.hr{display:flex;align-items:center;gap:8px}
main{flex:1;min-height:0;overflow-y:auto}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));grid-auto-rows:minmax(340px,1fr);gap:10px;height:100%}
.cell{min-width:0;min-height:0}
.card{background:#1d232f;border:1px solid #2e3849;border-radius:6px;padding:10px 12px;
  display:flex;flex-direction:column;gap:6px;height:100%;min-height:0}
.card.expanded{position:fixed;inset:12px;z-index:50;height:auto;box-shadow:0 0 0 100vmax rgba(0,0,0,.65)}
.hdr{display:flex;align-items:center;gap:6px}
.dot{width:10px;height:10px;border-radius:5px;background:#718096;flex:none}
.tb{min-width:0}
.title{font-size:13px;font-weight:700;color:#f7fafc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sub{font-size:10px;color:#a0aec0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sp{flex:1}
.uptime{color:#a0aec0;font-family:Consolas,"Courier New",monospace;font-size:11px}
.badge{padding:2px 6px;border-radius:4px;font-size:10px;font-weight:700;white-space:nowrap}
.b-gray{background:#2d3748;color:#cbd5e0}
.b-green{background:#22543d;color:#68d391}
.b-red{background:#742a2a;color:#fc8181}
.term{flex:1;min-height:0;background:#10141d;border:1px solid #283141;border-radius:4px;padding:4px;
  overflow-y:auto;overflow-x:hidden;color:#e2e8f0}
.log{font-family:var(--log-font);font-size:var(--log-size);white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.25}
.ph{font-style:italic}
.panel{padding:4px 8px}
.mrow{display:flex;align-items:center;gap:8px;height:36px;border-bottom:1px solid #1c2431;padding:0 2px}
.mname{font-size:12px;font-weight:700;color:#f7fafc}
.mloc{font-size:11px;color:#63b3ed}
.msince{font-family:Consolas,"Courier New",monospace;font-size:11px;color:#a0aec0}
.mbadge{width:80px;text-align:center}
.empty{color:#64748b;font-size:11px;font-style:italic;padding:4px}
.bar{display:flex}
.exp{flex:1;height:30px;background:#2b6cb0;color:#fff;font-size:11px;font-weight:700;font-family:inherit;
  border:0;border-radius:4px;cursor:pointer}
.exp:hover{background:#3182ce}
*{scrollbar-width:thin;scrollbar-color:#374358 #141922}
::-webkit-scrollbar{width:8px;height:8px}
::-webkit-scrollbar-track{background:#141922}
::-webkit-scrollbar-thumb{background:#374358;border-radius:4px}
::-webkit-scrollbar-thumb:hover{background:#4a5a78}
.hbtn{background:#3b4252;color:#f6ad55;font-size:11px;font-weight:700;font-family:inherit;border:0;border-radius:4px;
  padding:5px 10px;cursor:pointer;white-space:nowrap}
#hist{position:fixed;inset:0;z-index:100;background:#141922;overflow-y:auto;padding:12px 16px;
  display:flex;flex-direction:column;gap:10px}
#hist[hidden]{display:none}
.hbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.hbar h2{font-size:16px;margin:0}
.hbar button,.hbar input,.hbar select{background:#4a5568;color:#fff;border:0;border-radius:4px;padding:7px 10px;
  font:700 12px "Segoe UI",system-ui,sans-serif;color-scheme:dark;cursor:pointer}
.hbar button:disabled{background:#2d3748;color:#718096;cursor:default}
.hbar [hidden],#hchart[hidden],#hread[hidden]{display:none}
#htl{position:relative;display:flex;flex:none;background:#10141d;border:1px solid #283141;border-radius:4px}
#htl[hidden],.tw[hidden]{display:none}
#haxis{flex:none;width:46px;height:424px}
#hscroll{flex:1;min-width:0;overflow-x:scroll;overflow-y:hidden}
#hscroll::-webkit-scrollbar{height:18px}
#hscroll::-webkit-scrollbar-track{background:#2d3748}
#hscroll::-webkit-scrollbar-thumb{background:#718096;border-radius:6px}
#hline{display:block;position:sticky;left:0;height:424px}
#htip2{position:absolute;top:30px;pointer-events:none;background:#2d3748;border:1px solid #718096;border-radius:6px;
  padding:6px 10px;font-size:13px;line-height:1.5;white-space:pre;font-weight:700;z-index:2}
#htip2[hidden]{display:none}
#hsum{font-weight:700}
#hchart{background:#10141d;border:1px solid #283141;border-radius:4px;flex:none}
#hchart svg{display:block;width:100%}
#hchart{position:relative;touch-action:pan-y}
#htip{position:absolute;pointer-events:none;background:#2d3748;border:1px solid #718096;border-radius:6px;
  padding:6px 10px;font-size:13px;line-height:1.5;white-space:nowrap;box-shadow:0 4px 12px #0008;z-index:2}
#htip[hidden]{display:none}
#hread{min-height:18px;color:#a0aec0;font-size:12px}
.tw{overflow-x:auto;flex:none}
#htable{width:100%;border-collapse:collapse;font-size:12px;background:#10141d;white-space:nowrap}
#htable th,#htable td{border:1px solid #283141;padding:4px 8px;text-align:center}
#htable th{background:#2d3748;color:#cbd5e0}
#htable tbody tr{cursor:pointer}
#htable tbody tr.sel{background:#2b6cb0}
a.hbtn{text-decoration:none;font-size:11px}
.hbtn.scr{color:#88c0d0}
.hr{flex-wrap:wrap}
@media(max-width:700px){header{flex-wrap:wrap;gap:8px}}
@media(max-width:1100px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:700px){.grid{grid-template-columns:minmax(0,1fr)}}
</style>
</head>
<body>
<header>
  <div><h1>Operations Command Console</h1>
  <div class="subtitle">Centralized live process monitoring &amp; task automation.</div></div>
  <div class="hr"><a class="hbtn scr" href="/screen">&#128421; Screen Control</a><button id="hopen" class="hbtn" type="button">&#128200; Sensor History</button><div id="cpu" class="conn neutral">CPU --</div><div id="conn" class="conn off">● Connecting...</div></div>
</header>
<main><div id="grid" class="grid"></div></main>
<div id="hist" hidden>
  <div class="hbar"><h2>Room Sensor History</h2><span class="sp"></span><button id="hclose" type="button">&#10005; Close</button></div>
  <div class="hbar">
    <select id="hmode" aria-label="View"><option value="hour">Hourly (one day)</option><option value="day">Per day (multiple days)</option><option value="line">Continuous (scroll sideways)</option></select>
    <select id="hzoom" aria-label="Zoom" hidden><option value="300">Several days</option><option value="900" selected>About one day</option>
      <option value="2400">Detailed</option></select>
    <select id="hrange" aria-label="Period" hidden><option value="7">Last 7 days</option><option value="14">Last 14 days</option>
      <option value="30">Last 30 days</option><option value="0">All recorded days</option></select>
  </div>
  <div class="hbar">
    <button id="hprev" type="button">&#9664; Previous</button>
    <input id="hdate" type="date" aria-label="Date">
    <button id="hnext" type="button">Next &#9654;</button>
    <button id="htoday" type="button">Today</button>
    <select id="hdays" aria-label="Recorded days"></select>
    <button id="hall" type="button">Show all 24 hours</button>
  </div>
  <div id="hsum"></div>
  <div id="hchart"></div>
  <div id="htl" hidden><canvas id="haxis"></canvas><div id="hscroll"><div id="hspace"><canvas id="hline"></canvas></div></div>
    <div id="htip2" hidden></div></div>
  <div id="hread">Point at or tap the graph to read the exact time and values. Tap an hour in the table to zoom.</div>
  <div class="tw"><table id="htable"><thead><tr><th id="hfirst">Hour</th><th>Temp avg</th><th>Temp min</th><th>Temp max</th>
    <th>Hum avg</th><th>Hum min</th><th>Hum max</th><th>Readings</th></tr></thead><tbody></tbody></table></div>
</div>
<script>
const MAXSEG = 4000;
const MC = {connected:['#68d391','#22543d','ONLINE'], noconn:['#ecc94b','#604c18','NO SERVER'], off:['#fc8181','#742a2a','OFFLINE']};
const grid = document.getElementById('grid');
const connEl = document.getElementById('conn');
const cpuEl = document.getElementById('cpu');
const since = {};
const els = {};
let boot = '';
let order = '';

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function makeCard(kind) {
  const cell = el('div', 'cell');
  const card = el('div', 'card');
  card.innerHTML =
    '<div class="hdr"><span class="dot"></span><div class="tb"><div class="title"></div><div class="sub"></div></div>' +
    '<span class="sp"></span>' + (kind === 'svc' ? '<span class="uptime">00:00:00</span>' : '') +
    '<span class="badge b-gray">OFFLINE</span></div>' +
    '<div class="term ' + (kind === 'svc' ? 'log' : 'panel') + '"></div>' +
    '<div class="bar"><button class="exp" type="button">⛶ Expand</button></div>';
  cell.appendChild(card);

  const q = s => card.querySelector(s);
  const e = {cell, card, kind, dot: q('.dot'), title: q('.title'), sub: q('.sub'), badge: q('.badge'),
             uptime: q('.uptime'), term: q('.term'), exp: q('.exp'), ph: null, n: 0, rows: []};

  e.exp.onclick = () => {
    const on = card.classList.toggle('expanded');
    e.exp.textContent = on ? '✕ Close' : '⛶ Expand';
    if (kind === 'svc') e.term.scrollTop = e.term.scrollHeight;
  };
  return e;
}

function applyLog(e, lg) {
  const log = e.term;
  const stick = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  if (lg.reset) { log.textContent = ''; e.ph = null; e.n = 0; }
  if (lg.placeholder) {
    if (!e.ph || e.ph.textContent !== lg.placeholder[0]) {
      log.textContent = ''; e.n = 0;
      e.ph = el('span', 'ph', lg.placeholder[0]);
      e.ph.style.color = lg.placeholder[1];
      log.appendChild(e.ph);
    }
  } else {
    if (e.ph) { e.ph.remove(); e.ph = null; }
    if (lg.segs.length) {
      const frag = document.createDocumentFragment();
      for (const [t, c, b] of lg.segs) {
        const s = el('span', '', t);
        s.style.color = c;
        if (b) s.style.fontWeight = '700';
        frag.appendChild(s);
      }
      log.appendChild(frag);
      e.n += lg.segs.length;
      while (e.n > MAXSEG && log.firstChild) { log.firstChild.remove(); e.n--; }
    }
  }
  if (stick) log.scrollTop = log.scrollHeight;
}

function renderSensor(e, s) {
  e.title.textContent = 'Room Sensor';
  e.sub.textContent = 'Smart Life T & H sensor';
  e.rows = null;
  e.term.textContent = '';
  const box = el('div');
  box.style.cssText = 'text-align:center;padding-top:60px';
  const t = el('div', '', s.temp), h = el('div', '', s.hum + ' humidity'), st = el('div', 'sub', s.status);
  t.style.cssText = 'font-size:' + s.sizes.temp + 'px;font-weight:700;color:' + s.tempColor;
  h.style.cssText = 'font-size:' + s.sizes.hum + 'px;font-weight:700;color:' + s.color;
  st.style.cssText = 'font-size:' + s.sizes.info + 'px;white-space:normal';
  box.append(t, h, st);
  e.term.appendChild(box);
  e.badge.className = 'badge';
  e.badge.textContent = s.fresh ? 'LIVE' : 'NO DATA';
  e.badge.style.background = s.fresh ? '#22543d' : '#604c18';
  e.badge.style.color = e.dot.style.background = s.fresh ? '#68d391' : '#ecc94b';
}

function renderClock(e, k) {
  e.title.textContent = 'Clock';
  e.sub.textContent = '';
  e.badge.style.display = 'none';
  e.term.textContent = '';
  const box = el('div');
  box.style.cssText = 'text-align:center;padding-top:80px';
  const t = el('div', '', k.time), d = el('div', 'sub', k.date);
  t.style.cssText = 'font-size:' + k.size + 'px;font-weight:700;color:' + k.color;
  d.style.cssText = 'font-size:' + k.dateSize + 'px;color:' + k.dateColor;
  box.append(t, d);
  e.term.appendChild(box);
}

function renderShared(e, members) {
  e.card.querySelector('.hdr').style.display = 'none';
  e.term.textContent = '';
  for (const m of members) {
    const row = el('div', 'mrow');
    row.style.height = '64px';
    const dot = el('span', 'dot');
    dot.style.background = m.running ? '#48bb78' : '#718096';
    const names = el('div', 'tb');
    names.append(el('div', 'title', m.name), el('div', 'sub', m.desc));
    const badge = el('span', 'badge ' + (m.running ? 'b-green' : (m.finished ? 'b-red' : 'b-gray')),
                     m.running ? 'RUNNING' : 'OFFLINE');
    row.append(dot, names, el('span', 'sp'), el('span', 'uptime', m.uptime), badge);
    e.term.appendChild(row);
  }
}

function renderMc(e, mc) {
  if (mc.sensor) { renderSensor(e, mc.sensor); return; }
  e.title.textContent = 'Minecraft Clients';
  e.sub.textContent = mc.sub;
  const cl = mc.clients;
  if (!e.rows || e.rows.length !== cl.length) {
    e.term.textContent = '';
    e.rows = [];
    if (!cl.length) e.term.appendChild(el('div', 'empty', 'No clients configured.'));
    for (let i = 0; i < cl.length; i++) {
      const row = el('div', 'mrow');
      const r = {dot: el('span', 'dot'), name: el('span', 'mname'), loc: el('span', 'mloc'), since: el('span', 'msince'), badge: el('span', 'badge mbadge')};
      row.append(r.dot, r.name, r.loc, el('span', 'sp'), r.since, r.badge);
      e.term.appendChild(row);
      e.rows.push(r);
    }
  }
  cl.forEach((c, i) => {
    const r = e.rows[i], s = MC[c.state] || MC.off;
    r.name.textContent = c.name;
    r.loc.textContent = c.loc ? '· ' + c.loc : '';
    r.since.textContent = c.since;
    r.dot.style.background = s[0];
    r.badge.textContent = s[2];
    r.badge.style.background = s[1];
    r.badge.style.color = s[0];
  });
  const n = cl.filter(c => c.state === 'connected').length;
  let fg = '#cbd5e0', bg = '#2d3748', text = '-';
  if (cl.length) {
    text = n + ' / ' + cl.length + ' ONLINE';
    if (n === cl.length) { fg = '#68d391'; bg = '#22543d'; }
    else if (n === 0) { fg = '#fc8181'; bg = '#742a2a'; }
    else { fg = '#ecc94b'; bg = '#604c18'; }
  }
  e.badge.className = 'badge';
  e.badge.textContent = text;
  e.badge.style.background = bg;
  e.badge.style.color = fg;
  e.dot.style.background = cl.length ? fg : '#718096';
}

function render(st) {
  const t = st.cpu;
  cpuEl.className = 'conn' + (t == null ? ' neutral' : (t < 70 ? '' : (t < 85 ? ' warn' : ' off')));
  cpuEl.textContent = t == null ? 'CPU --' : 'CPU ' + Math.round(t) + '°C';
  const root = document.documentElement.style;
  root.setProperty('--log-font', '"' + st.font.family + '", Consolas, monospace');
  root.setProperty('--log-size', st.font.size + 'pt');
  const want = st.cards.map(c => c.mc ? 'mc' : c.shared ? 'p:' + c.id : (c.sensor ? 'r:' : c.clock ? 'k:' : 's:') + c.id)
    .filter(k => k !== 'mc' || st.mc);
  if (st.mc && !want.includes('mc')) want.push('mc');
  for (const k of Object.keys(els)) {
    if (!want.includes(k)) {
      els[k].cell.remove(); delete els[k];
      if (k.startsWith('s:')) delete since[k.slice(2)];
    }
  }
  for (const k of want) if (!els[k]) els[k] = makeCard(k.startsWith('s:') ? 'svc' : 'mc');
  const sig = want.join('|');
  if (sig !== order) {
    order = sig;
    want.forEach(k => grid.appendChild(els[k].cell));
    want.forEach(k => { if (els[k].kind === 'svc') els[k].term.scrollTop = els[k].term.scrollHeight; });
  }
  for (const c of st.cards) {
    if (c.mc) continue;
    if (c.shared) { renderShared(els['p:' + c.id], c.shared); continue; }
    if (c.clock) { renderClock(els['k:' + c.id], c.clock); continue; }
    if (c.sensor) { renderSensor(els['r:' + c.id], c.sensor); continue; }
    const e = els['s:' + c.id];
    e.title.textContent = c.name;
    e.sub.textContent = c.desc;
    e.uptime.textContent = c.uptime;
    e.dot.style.background = c.running ? '#48bb78' : '#718096';
    e.badge.className = 'badge ' + (c.running ? 'b-green' : (c.finished ? 'b-red' : 'b-gray'));
    e.badge.textContent = c.running ? 'RUNNING' : 'OFFLINE';
    applyLog(e, c.log);
    since[c.id] = [c.log.epoch, c.log.seq];
  }
  if (st.mc) renderMc(els.mc, st.mc);
}

function setConn(ok) {
  connEl.className = 'conn' + (ok ? '' : ' off');
  connEl.textContent = ok ? '● Live' : '● Disconnected';
}

async function tick() {
  try {
    const q = new URLSearchParams({b: boot, since: JSON.stringify(since)});
    const r = await fetch('/api/state?' + q, {cache: 'no-store'});
    if (!r.ok) throw new Error(r.status);
    const st = await r.json();
    boot = st.boot;
    render(st);
    setConn(true);
  } catch (err) {
    setConn(false);
  }
  setTimeout(tick, 4000);
}

// ---- sensor history
const $ = id => document.getElementById(id);
const hist = {day: '', hour: null, data: null, timer: null, req: 0, pointer: null};
const two = n => String(n).padStart(2, '0');
const clockText = s => two(Math.floor(s / 3600)) + ':' + two(Math.floor(s % 3600 / 60));

async function loadHistory() {
  const req = ++hist.req;
  try {
    const url = $('hmode').value === 'line' ? '/api/history/continuous' : $('hmode').value === 'day'
      ? '/api/history/daily?days=' + $('hrange').value + '&end=' + encodeURIComponent(hist.day)
      : '/api/history?day=' + encodeURIComponent(hist.day);
    const r = await fetch(url, {cache: 'no-store'});
    if (!r.ok) throw new Error(r.status);
    const data = await r.json();
    if (req !== hist.req) return;          // another day was chosen in the meantime
    const previous = hist.data;
    hist.data = data;
    if (data.points) drawLine(previous); else drawHistory();
  } catch (err) {
    if (req === hist.req) $('hsum').textContent = 'Could not load the history.';
  }
}

function setDay(day) {
  if ($('hmode').value === 'line' && hist.data && hist.data.points) { jumpTo(day); return; }
  hist.day = day;
  hist.hour = null;
  hist.data = null;
  hist.pointer = null;
  $('hchart').textContent = '';
  $('htable').tBodies[0].textContent = '';
  $('hsum').textContent = 'Loading...';
  loadHistory();
}

function shiftDay(step) {
  if (!hist.data) return;
  const d = new Date(hist.data.day + 'T12:00:00Z');
  d.setUTCDate(d.getUTCDate() + step);
  setDay(d.toISOString().slice(0, 10));
}

const average = a => a.reduce((x, y) => x + y, 0) / a.length;

function drawHistory() {
  const h = hist.data;
  $('hdate').value = h.day;
  $('hdate').max = h.today;
  $('hnext').disabled = h.day >= h.today;
  $('hall').disabled = hist.hour === null;
  const days = $('hdays');
  days.textContent = '';
  days.append(new Option('Recorded days', ''));
  for (const d of h.days) days.append(new Option(d, d));
  days.value = h.days.includes(h.day) ? h.day : '';
  if (h.daily) { drawDaily(); return; }

  if (h.rows.length) {
    const t = h.rows.map(r => r[1]), u = h.rows.map(r => r[2]);
    $('hsum').textContent = 'Temperature ' + Math.min(...t).toFixed(1) + ' – ' + Math.max(...t).toFixed(1) +
      ' °C (avg ' + average(t).toFixed(1) + ')  ·  Humidity ' + Math.min(...u).toFixed(0) + ' – ' +
      Math.max(...u).toFixed(0) + ' % (avg ' + average(u).toFixed(0) + ')';
  } else {
    $('hsum').textContent = h.recording ? 'No readings for this day.' : 'History recording is off.';
  }
  drawChart();
  drawTable();
}

function drawChart() {
  const h = hist.data, box = $('hchart');
  const start = hist.hour === null ? 0 : hist.hour * 3600;
  const end = hist.hour === null ? 86400 : start + 3600;
  const rows = h.rows.filter(r => r[0] >= start && r[0] < end);
  box.textContent = '';
  box.onpointermove = box.onpointerdown = box.onpointerleave = null;
  if (!rows.length) { box.append(el('div', 'empty', 'No readings to show.')); return; }

  const W = Math.max(320, box.clientWidth), PH = 170, L = 44, R = 14;
  const x = s => L + (s - start) / (end - start) * (W - L - R);
  const scales = [];                          // y function per graph, for the marker dots
  let svg = '';
  const text = (tx, ty, s, color, anchor) =>
    '<text x="' + tx + '" y="' + ty + '" fill="' + color + '" font-size="11" text-anchor="' + anchor + '">' + s + '</text>';
  const line = (a, b, c, d, color) =>
    '<line x1="' + a + '" y1="' + b + '" x2="' + c + '" y2="' + d + '" stroke="' + color + '"/>';

  [[1, 24, 'Temperature (°C)', '#f6ad55', 0.5], [2, 232, 'Humidity (%)', '#63b3ed', 2]].forEach(
    ([col, top, title, color, minPad]) => {
      const values = rows.map(r => r[col]);
      let low = Math.min(...values), high = Math.max(...values);
      const pad = Math.max((high - low) * 0.15, minPad);
      low -= pad; high += pad;
      const y = v => top + (high - v) / (high - low) * PH;
      scales.push({col, color, y});
      if (col === 2) {                                    // green zone = good humidity
        const a = Math.max(h.good[0], low), b = Math.min(h.good[1], high);
        if (b > a) svg += '<rect x="' + L + '" y="' + y(b) + '" width="' + (W - L - R) + '" height="' +
          (y(a) - y(b)) + '" fill="#48bb78" opacity="0.12"/>';
      }
      svg += text(L, top - 8, title, color, 'start');
      for (let i = 0; i < 5; i++) {
        const v = low + (high - low) * i / 4;
        svg += line(L, y(v), W - R, y(v), '#283141') + text(L - 6, y(v) + 4, v.toFixed(1), '#a0aec0', 'end');
      }
      const step = hist.hour === null ? 3600 : 600;
      const every = hist.hour === null ? (W < 500 ? 4 : W < 800 ? 2 : 1) : (W < 500 ? 2 : 1);
      for (let s = start, n = 0; s <= end; s += step, n++) {
        svg += line(x(s), top, x(s), top + PH, '#1c2431');
        if (n % every === 0) svg += text(x(s), top + PH + 14,
          hist.hour === null ? two(s / 3600) : clockText(s), '#a0aec0', 'middle');
      }
      let path = '', previous = null;
      for (const r of rows) {                             // long interruption = gap in the line
        const gap = previous === null || r[0] - previous > h.maxGap;
        path += (gap ? 'M' : 'L') + x(r[0]).toFixed(1) + ' ' + y(r[col]).toFixed(1) + (gap ? 'h0.1' : '');
        previous = r[0];
      }
      svg += '<path d="' + path + '" fill="none" stroke="' + color +
        '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>';
    });
  box.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + W + ' 424" height="424">' + svg + '</svg>';

  // crosshair and dots in the SVG, values in a floating box
  const ns = 'http://www.w3.org/2000/svg', chart = box.firstChild;
  const shape = (tag, attrs) => {
    const node = document.createElementNS(ns, tag);
    for (const k in attrs) node.setAttribute(k, attrs[k]);
    node.style.display = 'none';
    chart.append(node);
    return node;
  };
  const cross = shape('line', {y1: 24, y2: 232 + PH, stroke: '#cbd5e0', 'stroke-dasharray': '4 3'});
  const dots = scales.map(sc => shape('circle', {r: 4.5, fill: sc.color, stroke: '#fff', 'stroke-width': 1.5}));
  const tip = el('div');
  tip.id = 'htip';
  tip.hidden = true;
  box.append(tip);

  const hide = () => {
    hist.pointer = null;
    tip.hidden = true;
    for (const node of [cross, ...dots]) node.style.display = 'none';
  };
  const show = (clientX, clientY) => {
    const rect = chart.getBoundingClientRect();
    const scale = rect.width / W;                       // the SVG may be slightly scaled
    const px = (clientX - rect.left) / scale, py = clientY - rect.top;
    let best = rows[0];
    for (const r of rows) if (Math.abs(x(r[0]) - px) < Math.abs(x(best[0]) - px)) best = r;
    if (Math.abs(x(best[0]) - px) > 12) { hide(); return; }
    hist.pointer = [clientX, clientY];
    const bx = x(best[0]);
    cross.setAttribute('x1', bx);
    cross.setAttribute('x2', bx);
    cross.style.display = '';
    scales.forEach((sc, i) => {
      dots[i].setAttribute('cx', bx);
      dots[i].setAttribute('cy', sc.y(best[sc.col]));
      dots[i].style.display = '';
    });
    const s2 = best[0] % 60;
    const lines = [clockText(best[0]) + ':' + two(s2), best[1].toFixed(1) + ' °C', best[2].toFixed(1) + ' % humidity'];
    tip.textContent = '';
    lines.forEach((t, i) => {
      const row = el('div', '', t);
      row.style.color = ['#f7fafc', '#f6ad55', '#63b3ed'][i];
      row.style.fontWeight = '700';
      tip.append(row);
    });
    tip.hidden = false;
    const sx = bx * scale;
    const left = sx + 14 + tip.offsetWidth > rect.width ? sx - 14 - tip.offsetWidth : sx + 14;
    tip.style.left = Math.max(0, left) + 'px';
    tip.style.top = Math.min(Math.max(0, py - tip.offsetHeight - 10), rect.height - tip.offsetHeight) + 'px';
  };
  box.onpointermove = box.onpointerdown = ev => show(ev.clientX, ev.clientY);
  box.onpointerleave = ev => { if (ev.pointerType === 'mouse') hide(); };   // stays visible when touching
  if (hist.pointer) show(...hist.pointer);             // after the automatic refresh
}

function drawTable() {
  const body = $('htable').tBodies[0];
  body.textContent = '';
  for (let hour = 0; hour < 24; hour++) {
    const rows = hist.data.rows.filter(r => Math.floor(r[0] / 3600) === hour);
    let cells = Array(6).fill('–');
    if (rows.length) {
      const t = rows.map(r => r[1]), u = rows.map(r => r[2]);
      cells = [average(t), Math.min(...t), Math.max(...t)].map(v => v.toFixed(1) + ' °C')
        .concat([average(u), Math.min(...u), Math.max(...u)].map(v => v.toFixed(0) + ' %'));
    }
    const tr = el('tr', hist.hour === hour ? 'sel' : '');
    for (const c of [two(hour) + ':00', ...cells, String(rows.length)]) tr.append(el('td', '', c));
    tr.onclick = () => {
      hist.hour = hour;
      hist.pointer = null;
      drawHistory();
      $('hsum').scrollIntoView();
    };
    body.append(tr);
  }
}

// ---- continuous timeline: only the visible part is drawn
const DAY = 86400, PLOT = 170, TOPS = [24, 232];
const dayNum = d => Date.parse(d + 'T00:00:00Z') / 86400000;
const isoDay = n => new Date(n * 86400000).toISOString().slice(0, 10);
const dayLabel = n => new Date(n * 86400000).toLocaleDateString('en-GB',
  {weekday: 'short', day: '2-digit', month: 'short', timeZone: 'UTC'});

function fillDays(current) {
  const h = hist.data, days = $('hdays');
  days.textContent = '';
  days.append(new Option('Recorded days', ''));
  for (const d of h.days) days.append(new Option(d, d));
  showDay(current);
}

function showDay(day) {
  const h = hist.data;
  h.day = day;
  $('hdate').value = day;
  $('hdate').max = h.today;
  $('hnext').disabled = day >= h.today;
  $('hdays').value = h.days.includes(day) ? day : '';
}

function setScroll(value) {
  const sc = $('hscroll'), before = sc.scrollLeft;
  sc.scrollLeft = value;
  if (sc.scrollLeft !== before) hist.moving = true;
}

function jumpTo(day) {
  const h = hist.data, sc = $('hscroll'), per = Number($('hzoom').value);
  if (h.first) {
    setScroll(!day || day >= h.today ? sc.scrollWidth :
      (dayNum(day) - dayNum(h.first) + 0.5) * per - sc.clientWidth / 2);
  }
  showDay(day || h.today);
  paintLine();
}

function drawLine(previous) {
  const h = hist.data, sc = $('hscroll'), per = Number($('hzoom').value);
  const fresh = !previous || !previous.points;
  const atEnd = sc.scrollLeft >= sc.scrollWidth - sc.clientWidth - 5, old = sc.scrollLeft;
  const current = fresh ? (hist.day || h.today) : previous.day;
  h.bounds = [1, 2].map(col => {                  // fixed scale across all data
    let low = Infinity, high = -Infinity;
    for (const p of h.points) { low = Math.min(low, p[col]); high = Math.max(high, p[col]); }
    const pad = Math.max((high - low) * 0.1, col === 1 ? 0.5 : 2);
    return [low - pad, high + pad];
  });
  // stop an hour after the last reading, so the right-hand end is not empty
  const end = h.points.length ? h.points[h.points.length - 1][0] + 3600 : 0;
  $('hspace').style.width = Math.max(sc.clientWidth, Math.floor(end / DAY * per)) + 'px';
  $('hsum').textContent = h.points.length ? h.count + ' day(s), from ' + dayLabel(dayNum(h.first)) +
    '. Scroll or swipe sideways to follow it.' : 'No readings recorded yet.';
  h.day = current;
  fillDays(current);
  if (fresh) jumpTo(hist.day);
  else {
    setScroll(atEnd ? sc.scrollWidth : old);
    refreshLine();
  }
}

function canvasContext(canvas, width, height) {
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  canvas.style.width = width + 'px';
  const g = canvas.getContext('2d');
  g.scale(ratio, ratio);
  g.font = '11px "Segoe UI",system-ui,sans-serif';
  return g;
}

function firstAt(points, t) {                     // binary search
  let a = 0, b = points.length;
  while (a < b) { const m = (a + b) >> 1; if (points[m][0] < t) a = m + 1; else b = m; }
  return a;
}

function refreshLine() {                        // repaint and put the marker back
  paintLine();
  if (hist.pointer) lineTip({clientX: hist.pointer[0], clientY: hist.pointer[1]});
}

function paintLine(mark) {
  const h = hist.data;
  if (!h || !h.points) return;
  $('htip2').hidden = true;
  const sc = $('hscroll'), per = Number($('hzoom').value), W = sc.clientWidth, left = sc.scrollLeft;
  const g = canvasContext($('hline'), W, 424), axis = canvasContext($('haxis'), 46, 424);
  if (!h.points.length) return;
  const x = t => t / DAY * per - left;
  const step = [1, 2, 3, 6, 12].find(n => per * n / 24 >= 45) || 24;
  const visible = h.points.slice(Math.max(0, firstAt(h.points, (left - 60) / per * DAY) - 1),
                                 firstAt(h.points, (left + W + 60) / per * DAY) + 1);
  const rule = (c, x1, y1, x2, y2, color) => {
    c.strokeStyle = color; c.lineWidth = 1; c.beginPath(); c.moveTo(x1, y1); c.lineTo(x2, y2); c.stroke();
  };
  [1, 2].forEach((col, i) => {
    const top = TOPS[i], color = ['#f6ad55', '#63b3ed'][i], [low, high] = h.bounds[i];
    const y = v => top + (high - v) / (high - low) * PLOT;
    if (col === 2) {
      const a = Math.max(h.good[0], low), b = Math.min(h.good[1], high);
      if (b > a) { g.fillStyle = 'rgba(72,187,120,0.12)'; g.fillRect(0, y(b), W, y(a) - y(b)); }
    }
    axis.fillStyle = color;
    axis.fillText(col === 1 ? '°C' : '%', 4, top - 8);
    axis.fillStyle = '#a0aec0';
    axis.textAlign = 'right';
    for (let k = 0; k < 5; k++) {
      const v = low + (high - low) * k / 4;
      axis.fillText(v.toFixed(1), 41, y(v) + 4);
      rule(g, 0, y(v), W, y(v), '#283141');
    }
    axis.textAlign = 'left';
    for (let n = Math.max(0, Math.floor((left - 60) / per)); n < h.count && n * per < left + W; n++) {
      for (let hour = 0; hour < 24; hour += step) {
        const px = n * per + hour / 24 * per - left;
        rule(g, px, top, px, top + PLOT, hour ? '#1c2431' : '#64748b');
        g.fillStyle = hour ? '#a0aec0' : '#f7fafc';
        g.fillText(hour ? two(hour) + ':00' : dayLabel(dayNum(h.first) + n), px + 3, top + PLOT + 13);
      }
    }
    g.strokeStyle = color;
    g.lineWidth = 2;
    g.lineJoin = g.lineCap = 'round';
    g.beginPath();
    let previous = null;
    for (const p of visible) {
      if (previous === null || p[0] - previous > h.maxGap) {
        g.moveTo(x(p[0]), y(p[col]));
        g.lineTo(x(p[0]) + 0.1, y(p[col]));
      } else g.lineTo(x(p[0]), y(p[col]));
      previous = p[0];
    }
    g.stroke();
    if (mark) {                                  // marker dot on the hovered reading
      g.fillStyle = color;
      g.strokeStyle = '#fff';
      g.lineWidth = 1.5;
      g.beginPath();
      g.arc(x(mark[0]), y(mark[col]), 4.5, 0, 2 * Math.PI);
      g.fill();
      g.stroke();
    }
  });
  if (mark) {                                    // dashed line across both graphs
    g.setLineDash([4, 3]);
    rule(g, x(mark[0]), TOPS[0], x(mark[0]), TOPS[1] + PLOT, '#cbd5e0');
    g.setLineDash([]);
  }
}

function lineTip(ev) {
  const h = hist.data, tip = $('htip2');
  if (!h || !h.points || !h.points.length) return;
  const sc = $('hscroll'), per = Number($('hzoom').value);
  const px = ev.clientX - sc.getBoundingClientRect().left, t = (sc.scrollLeft + px) / per * DAY;
  const i = firstAt(h.points, t);
  const near = h.points.slice(Math.max(0, i - 1), i + 1).sort((a, b) => Math.abs(a[0] - t) - Math.abs(b[0] - t))[0];
  if (!near || Math.abs(near[0] - t) / DAY * per > 12) { hist.pointer = null; paintLine(); return; }
  hist.pointer = [ev.clientX, ev.clientY];
  paintLine(near);
  tip.textContent = dayLabel(dayNum(h.first) + Math.floor(near[0] / DAY)) + '  ' + clockText(near[0] % DAY - 150) +
    '\n' + near[1].toFixed(1) + ' °C\n' + near[2].toFixed(0) + ' % humidity\n(5-minute average)';
  tip.hidden = false;
  const at = px + 46;
  tip.style.left = Math.max(0, at + 14 + tip.offsetWidth > $('htl').clientWidth ? at - 14 - tip.offsetWidth : at + 14) + 'px';
}

$('hscroll').addEventListener('scroll', () => {
  const h = hist.data;
  if (!h || !h.points || !h.first) return;
  if (hist.moving) hist.moving = false;          // moved by the page itself
  else {
    const sc = $('hscroll'), per = Number($('hzoom').value);
    const n = Math.min(h.count - 1, Math.floor((sc.scrollLeft + sc.clientWidth / 2) / per));
    showDay(isoDay(dayNum(h.first) + n));
  }
  refreshLine();
});
$('hscroll').addEventListener('wheel', ev => {
  if (Math.abs(ev.deltaY) > Math.abs(ev.deltaX)) { ev.preventDefault(); $('hscroll').scrollLeft += ev.deltaY; }
}, {passive: false});
$('hline').onpointermove = $('hline').onpointerdown = lineTip;
$('hline').onpointerleave = ev => {             // on touch screens the marker stays
  if (ev.pointerType === 'mouse') { hist.pointer = null; paintLine(); }
};
$('hzoom').onchange = () => applyView(hist.data ? hist.data.day : hist.day);

function drawDailyChart() {
  const list = [...hist.data.daily].reverse(), box = $('hchart');     // oldest on the left
  box.textContent = '';
  box.onpointermove = box.onpointerdown = box.onpointerleave = null;
  if (!list.length) { box.append(el('div', 'empty', 'No readings to show.')); return; }

  const W = Math.max(320, box.clientWidth), PH = 170, L = 44, R = 14;
  const num = d => Date.parse(d + 'T00:00:00Z') / 86400000;
  const first = num(list[0][0]), days = num(list[list.length - 1][0]) - first + 1;
  const slot = (W - L - R) / days;
  const x = d => L + (num(d) - first + 0.5) * slot;
  const short = n => new Date(n * 86400000).toLocaleDateString('en-GB', {day: '2-digit', month: 'short', timeZone: 'UTC'});
  const text = (tx, ty, s, color, anchor) =>
    '<text x="' + tx + '" y="' + ty + '" fill="' + color + '" font-size="11" text-anchor="' + anchor + '">' + s + '</text>';
  const h = hist.data;
  let svg = '';
  // columns per row: [day, count, t_avg, t_min, t_max, h_avg, h_min, h_max]
  [[2, 24, 'Temperature (°C): daily average and min–max', '#f6ad55', 0.5],
   [5, 232, 'Humidity (%): daily average and min–max', '#63b3ed', 2]].forEach(([col, top, title, color, minPad]) => {
    let low = Math.min(...list.map(d => d[col + 1])), high = Math.max(...list.map(d => d[col + 2]));
    const pad = Math.max((high - low) * 0.1, minPad);
    low -= pad; high += pad;
    const y = v => top + (high - v) / (high - low) * PH;
    if (col === 5 && h.good) {
      const a = Math.max(h.good[0], low), b = Math.min(h.good[1], high);
      if (b > a) svg += '<rect x="' + L + '" y="' + y(b) + '" width="' + (W - L - R) + '" height="' +
        (y(a) - y(b)) + '" fill="#48bb78" opacity="0.12"/>';
    }
    svg += text(L, top - 8, title, color, 'start');
    for (let i = 0; i < 5; i++) {
      const v = low + (high - low) * i / 4;
      svg += '<line x1="' + L + '" y1="' + y(v) + '" x2="' + (W - R) + '" y2="' + y(v) + '" stroke="#283141"/>' +
        text(L - 6, y(v) + 4, v.toFixed(1), '#a0aec0', 'end');
    }
    const every = Math.floor(58 / slot) + 1;
    for (let n = 0; n < days; n += every)
      svg += text(L + (n + 0.5) * slot, top + PH + 14, short(first + n), '#a0aec0', 'middle');
    const thick = Math.max(1, Math.min(14, slot * 0.5));
    let path = '', previous = null;
    for (const d of list) {
      const px = x(d[0]), py = y(d[col]);
      svg += '<rect x="' + (px - thick / 2) + '" y="' + y(d[col + 2]) + '" width="' + thick + '" height="' +
        Math.max(2, y(d[col + 1]) - y(d[col + 2])) + '" fill="' + color + '" opacity="0.35"/>' +
        '<circle cx="' + px + '" cy="' + py + '" r="2.5" fill="' + color + '"/>';
      path += (previous !== null && num(d[0]) - previous === 1 ? 'L' : 'M') + px + ' ' + py;   // missing day = gap
      previous = num(d[0]);
    }
    svg += '<path d="' + path + '" fill="none" stroke="' + color + '" stroke-width="2"/>';
  });
  svg += '<line id="hcross" y1="24" y2="' + (232 + PH) + '" stroke="#cbd5e0" stroke-dasharray="4 3" style="display:none"/>';
  box.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + W + ' 424" height="424">' + svg + '</svg>';

  const chart = box.firstChild, cross = chart.querySelector('#hcross');
  const tip = el('div');
  tip.id = 'htip';
  tip.hidden = true;
  box.append(tip);
  const hide = () => { hist.pointer = null; tip.hidden = true; cross.style.display = 'none'; };
  const show = (clientX, clientY) => {
    const rect = chart.getBoundingClientRect();
    const scale = rect.width / W;
    const px = (clientX - rect.left) / scale, py = clientY - rect.top;
    let best = list[0];
    for (const d of list) if (Math.abs(x(d[0]) - px) < Math.abs(x(best[0]) - px)) best = d;
    if (Math.abs(x(best[0]) - px) > Math.max(8, slot / 2)) { hide(); return; }
    hist.pointer = [clientX, clientY];
    const bx = x(best[0]);
    cross.setAttribute('x1', bx);
    cross.setAttribute('x2', bx);
    cross.style.display = '';
    tip.textContent = '';
    [[short(num(best[0])), '#f7fafc'],
     ['Temp avg ' + best[2].toFixed(1) + ' °C', '#f6ad55'],
     ['min ' + best[3].toFixed(1) + ' · max ' + best[4].toFixed(1), '#f6ad55'],
     ['Hum avg ' + best[5].toFixed(0) + ' %', '#63b3ed'],
     ['min ' + best[6].toFixed(0) + ' · max ' + best[7].toFixed(0), '#63b3ed']].forEach(([t, color]) => {
      const row = el('div', '', t);
      row.style.color = color;
      row.style.fontWeight = '700';
      tip.append(row);
    });
    tip.hidden = false;
    const sx = bx * scale;
    const left = sx + 14 + tip.offsetWidth > rect.width ? sx - 14 - tip.offsetWidth : sx + 14;
    tip.style.left = Math.max(0, left) + 'px';
    tip.style.top = Math.min(Math.max(0, py - tip.offsetHeight - 10), rect.height - tip.offsetHeight) + 'px';
  };
  box.onpointermove = box.onpointerdown = ev => show(ev.clientX, ev.clientY);
  box.onpointerleave = ev => { if (ev.pointerType === 'mouse') hide(); };
  if (hist.pointer) show(...hist.pointer);
}

function drawDaily() {
  const list = hist.data.daily, body = $('htable').tBodies[0];
  body.textContent = '';
  for (const [day, count, ta, tmin, tmax, ha, hmin, hmax] of list) {
    const tr = el('tr', '');
    const name = new Date(day + 'T12:00:00Z').toLocaleDateString('en-GB',
      {weekday: 'short', day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC'});
    const cells = [name].concat([ta, tmin, tmax].map(v => v.toFixed(1) + ' °C'),
                                [ha, hmin, hmax].map(v => v.toFixed(0) + ' %'), [String(count)]);
    for (const c of cells) tr.append(el('td', '', c));
    tr.onclick = () => { $('hmode').value = 'hour'; applyView(day); };
    body.append(tr);
  }
  drawDailyChart();
  if (!list.length) { $('hsum').textContent = 'No readings in this period.'; return; }
  const total = list.reduce((n, d) => n + d[1], 0);
  const mean = i => list.reduce((n, d) => n + d[i] * d[1], 0) / total;
  const low = i => Math.min(...list.map(d => d[i])), high = i => Math.max(...list.map(d => d[i]));
  $('hsum').textContent = list.length + ' day(s) with readings  ·  Temperature ' + low(3).toFixed(1) + ' – ' +
    high(4).toFixed(1) + ' °C (avg ' + mean(2).toFixed(1) + ')  ·  Humidity ' + low(6).toFixed(0) + ' – ' +
    high(7).toFixed(0) + ' % (avg ' + mean(5).toFixed(0) + ')';
}

// Switch between the hourly and daily views
function applyView(day) {
  const daily = $('hmode').value === 'day';
  const line = $('hmode').value === 'line';
  $('hrange').hidden = !daily;
  $('hzoom').hidden = !line;
  $('htl').hidden = !line;
  $('hchart').hidden = line;
  document.querySelector('#hist .tw').hidden = line;
  for (const id of ['hread', 'hall']) $(id).hidden = daily || line;
  hist.data = null;                              // new view: fetch again
  $('hfirst').textContent = daily ? 'Day' : 'Hour';
  setDay(day);
}

function closeHistory() {
  $('hist').hidden = true;
  clearInterval(hist.timer);
  hist.req++;
}

$('hopen').onclick = () => {
  $('hist').hidden = false;
  applyView('');                            // empty = today according to the PC
  clearInterval(hist.timer);
  hist.timer = setInterval(() => { if (hist.data) { hist.day = hist.data.day; loadHistory(); } }, 30000);
};
$('hclose').onclick = closeHistory;
$('hmode').onchange = $('hrange').onchange = () => applyView(hist.data ? hist.data.day : hist.day);
$('hprev').onclick = () => shiftDay(-1);
$('hnext').onclick = () => shiftDay(1);
$('htoday').onclick = () => setDay('');
$('hdate').onchange = ev => { if (ev.target.value) setDay(ev.target.value); };
$('hdays').onchange = ev => { if (ev.target.value) setDay(ev.target.value); };
$('hall').onclick = () => { hist.hour = null; hist.pointer = null; if (hist.data) drawHistory(); };
window.addEventListener('resize', () => {
  if ($('hist').hidden || !hist.data) return;
  if (hist.data.points) { drawLine(hist.data); return; }
  if (hist.data.daily) drawDailyChart(); else drawChart();
});

document.addEventListener('keydown', ev => {
  if (ev.key !== 'Escape') return;
  if (!$('hist').hidden) { closeHistory(); return; }
  for (const k in els) if (els[k].card.classList.contains('expanded')) els[k].exp.click();
});

tick();
</script>
</body>
</html>"""


SCREEN_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">
<meta name="theme-color" content="#141922">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="mobile-web-app-capable" content="yes">
<title>Screen Control</title>
<style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{height:100%;margin:0;overflow:hidden;overscroll-behavior:none;touch-action:manipulation}
body{background:#141922;color:#f7fafc;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;
  display:flex;flex-direction:column;
  padding:16px;padding-top:calc(16px + env(safe-area-inset-top,0px));
  padding-bottom:calc(16px + env(safe-area-inset-bottom,0px));
  -webkit-user-select:none;user-select:none}
.back{align-self:flex-start;flex:none;background:#2d3748;color:#e2e8f0;text-decoration:none;font-size:15px;
  font-weight:700;padding:10px 16px;border-radius:10px;touch-action:manipulation}
.back:active{background:#4a5568}
.hdr{text-align:center;padding:4px 0 12px;flex:none}
.title{font-size:20px;font-weight:800;letter-spacing:0.5px;color:#f7fafc}
.sub{font-size:12px;color:#a0aec0;margin-top:4px}
.big{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;
  border:none;border-radius:24px;cursor:pointer;font-family:inherit;color:inherit;
  transition:transform 0.12s ease,background 0.25s ease,box-shadow 0.25s ease,opacity 0.2s;
  padding:24px;margin:6px 0;touch-action:manipulation;
  box-shadow:0 8px 24px rgba(0,0,0,0.35);min-height:180px}
.big:active{transform:scale(0.97)}
.big:disabled{opacity:0.55;cursor:not-allowed;transform:none}
.big.on{background:linear-gradient(160deg,#2d6a4f,#1b4332);color:#b7e4c7;border:2px solid #40916c}
.big.off{background:linear-gradient(160deg,#5c2c2c,#3a1b1b);color:#fca5a5;border:2px solid #9b2226}
.icon{font-size:78px;line-height:1;font-weight:400}
.label{font-size:34px;font-weight:900;letter-spacing:3px}
.hint{font-size:14px;opacity:0.85;margin-top:2px;font-weight:500}
.status{text-align:center;font-size:13px;color:#a0aec0;padding:10px 0 4px;flex:none;min-height:20px}
.auto{display:block;width:100%;padding:22px 18px;background:#2d3748;border:2px solid #4a5568;
  color:#e2e8f0;border-radius:16px;font-size:18px;font-weight:800;font-family:inherit;
  cursor:pointer;transition:background 0.2s,border-color 0.2s,color 0.2s,transform 0.12s;
  margin-top:12px;touch-action:manipulation;letter-spacing:0.4px;
  box-shadow:0 4px 14px rgba(0,0,0,0.25)}
.auto:active{background:#4a5568;border-color:#718096;color:#fff;transform:scale(0.98)}
.auto.hidden{display:none}
.err{color:#fc8181;background:#742a2a;border:1px solid #9b2c2c;padding:12px;border-radius:8px;
  text-align:center;font-size:13px;margin:4px 0;display:none;flex:none}
.spin{display:inline-block;animation:sp 0.8s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
</style>
</head>
<body>
<a class="back" href="/">&#8592; Dashboard</a>
<div class="hdr">
  <div class="title">Screen Control</div>
  <div class="sub" id="serverSub">Turing Smart Screen</div>
</div>
<div class="err" id="errBox"></div>
<button id="bigBtn" class="big off" disabled>
  <div class="icon" id="icon">⏻</div>
  <div class="label" id="label">Loading</div>
  <div class="hint" id="hint"></div>
</button>
<div class="status" id="status">Connecting...</div>
<button id="autoBtn" class="auto hidden" type="button">↻ Return to Automatic</button>
<script>
const bigBtn = document.getElementById('bigBtn');
const icon = document.getElementById('icon');
const label = document.getElementById('label');
const hint = document.getElementById('hint');
const statusEl = document.getElementById('status');
const autoBtn = document.getElementById('autoBtn');
const errBox = document.getElementById('errBox');
let busy = false;
let currentState = null;

function render(st) {
  currentState = st;
  errBox.style.display = 'none';

  if (!st.worker_available) {
    bigBtn.disabled = true;
    bigBtn.className = 'big off';
    icon.textContent = '⚠';
    label.textContent = 'UNAVAILABLE';
    hint.textContent = 'Turing library not loaded';
    statusEl.textContent = 'Screen control is not available.';
    autoBtn.classList.add('hidden');
    return;
  }

  bigBtn.disabled = busy;
  if (st.is_on) {
    bigBtn.className = 'big on';
    icon.textContent = '☀';
    label.textContent = 'TURN OFF';
    hint.textContent = 'Screen is currently ON';
  } else {
    bigBtn.className = 'big off';
    icon.textContent = '⏻';
    label.textContent = 'TURN ON';
    hint.textContent = 'Screen is currently OFF';
  }

  let modeText = 'Auto';
  if (st.manual_state === 'on') modeText = 'Manual · forced ON';
  else if (st.manual_state === 'off') modeText = 'Manual · forced OFF';
  const b = (st.expected_brightness !== null && st.expected_brightness !== undefined)
    ? st.expected_brightness + '%' : '—';
  statusEl.textContent = modeText + '  ·  Brightness: ' + b;

  autoBtn.classList.toggle('hidden', !st.manual_state);
}

async function refresh() {
  try {
    const r = await fetch('/api/screen/state', {cache: 'no-store'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    render(await r.json());
  } catch (e) {
    errBox.style.display = 'block';
    errBox.textContent = 'Cannot reach dashboard: ' + e.message;
    statusEl.textContent = 'Offline';
  }
}

function vibrate(ms) {
  if (navigator.vibrate) { try { navigator.vibrate(ms); } catch(e){} }
}

async function toggle() {
  if (busy) return;
  busy = true;
  bigBtn.disabled = true;
  vibrate(15);
  const oldLabel = label.textContent;
  label.textContent = '…';
  try {
    const r = await fetch('/api/screen/toggle', {method: 'POST'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    render(await r.json());
  } catch (e) {
    label.textContent = oldLabel;
    if (currentState) render(currentState);
    errBox.style.display = 'block';
    errBox.textContent = 'Toggle failed: ' + e.message;
  } finally {
    busy = false;
    bigBtn.disabled = false;
    // Shortly afterwards, confirm the brightness that was actually applied.
    setTimeout(refresh, 1500);
  }
}

async function setAuto() {
  if (busy) return;
  busy = true;
  vibrate(10);
  try {
    const r = await fetch('/api/screen/auto', {method: 'POST'});
    if (!r.ok) throw new Error('HTTP ' + r.status);
    render(await r.json());
  } catch (e) {
    errBox.style.display = 'block';
    errBox.textContent = 'Failed: ' + e.message;
  } finally {
    busy = false;
    setTimeout(refresh, 1500);
  }
}

bigBtn.addEventListener('click', toggle);
autoBtn.addEventListener('click', setAuto);
refresh();
setInterval(refresh, 3000);
</script>
</body>
</html>"""


class WebDashboard:
    """Small built-in HTTP server that mirrors the main window as a web page."""
    def __init__(self, main_window):
        self.mw = main_window
        self.boot = str(int(time.time() * 1000))
        self.httpd = None
        self.thread = None

    def start(self):
        cfg = self.mw.config
        host = (cfg.get("web_host") or "127.0.0.1").strip()
        port = int(cfg.get("web_port") or 3754)
        dash = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body, ctype):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                try:
                    url = urlparse(self.path)
                    if url.path in ("/", "/index.html"):
                        self._send(200, WEB_PAGE.encode("utf-8"), "text/html; charset=utf-8")
                    elif url.path in ("/screen", "/screen/", "/screen.html"):
                        self._send(200, SCREEN_PAGE.encode("utf-8"), "text/html; charset=utf-8")
                    elif url.path == "/api/state":
                        q = parse_qs(url.query)
                        state = dash.build_state(q.get("b", [""])[0], q.get("since", ["{}"])[0])
                        self._send(200, json.dumps(state).encode("utf-8"), "application/json; charset=utf-8")
                    elif url.path == "/api/history/daily":
                        query = parse_qs(url.query)
                        data = dash.build_daily(query.get("end", [""])[0], query.get("days", ["7"])[0])
                        self._send(200, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")
                    elif url.path == "/api/history/continuous":
                        data = dash.build_continuous()
                        self._send(200, json.dumps(data, separators=(",", ":")).encode("utf-8"),
                                   "application/json; charset=utf-8")
                    elif url.path == "/api/history":
                        data = dash.build_history(parse_qs(url.query).get("day", [""])[0])
                        self._send(200, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")
                    elif url.path == "/api/screen/state":
                        state = dash.build_screen_state()
                        self._send(200, json.dumps(state).encode("utf-8"), "application/json; charset=utf-8")
                    else:
                        self._send(404, b"Not found", "text/plain")
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                except Exception:
                    logger.exception("[Web] Error while handling a request")
                    try:
                        self._send(500, b"Internal error", "text/plain")
                    except Exception:
                        pass

            def do_POST(self):
                try:
                    url = urlparse(self.path)
                    if url.path == "/api/screen/toggle":
                        state = dash.toggle_screen()
                        self._send(200, json.dumps(state).encode("utf-8"), "application/json; charset=utf-8")
                    elif url.path == "/api/screen/auto":
                        state = dash.set_screen_auto()
                        self._send(200, json.dumps(state).encode("utf-8"), "application/json; charset=utf-8")
                    else:
                        self._send(404, b"Not found", "text/plain")
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                except Exception:
                    logger.exception("[Web] Error while handling a POST request")
                    try:
                        self._send(500, b"Internal error", "text/plain")
                    except Exception:
                        pass

        try:
            self.httpd = ThreadingHTTPServer((host, port), Handler)
        except OSError as e:
            logger.error(f"[Web] Could not start the web server on {host}:{port}: {e}")
            self.httpd = None
            return False

        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="WebDashboard", daemon=True)
        self.thread.start()
        logger.info(f"[Web] Dashboard available at http://{host}:{port}/")
        logger.info(f"[Web] Screen control available at http://{host}:{port}/screen")
        return True

    def stop(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None

    def _worker(self):
        return getattr(self.mw, "screen_worker", None)

    def build_screen_state(self):
        """Snapshot of the screen state for the mobile /screen page."""
        worker = self._worker()
        cfg = self.mw.config
        manual = str(cfg.get("screen_manual_state") or "").lower()

        if worker is None:
            return {
                "worker_available": False,
                "is_on": False,
                "connected": False,
                "manual_state": manual,
                "expected_brightness": None,
                "applied_brightness": None,
            }

        try:
            expected = worker._compute_target_brightness()
        except Exception:
            expected = 0

        return {
            "worker_available": True,
            "is_on": expected > 0,
            "connected": worker.lcd is not None,
            "manual_state": manual,
            "expected_brightness": expected,
            "applied_brightness": worker._applied_brightness,
        }

    def toggle_screen(self):
        """Toggle the manual override (on/off) based on the current effective state."""
        state = self.build_screen_state()
        if not state["worker_available"]:
            return state
        new_state = "off" if state["is_on"] else "on"
        with _save_lock:
            self.mw.config["screen_manual_state"] = new_state
            tmp_file = CONFIG_FILE + ".tmp"
            try:
                with open(tmp_file, "w", encoding="utf-8") as f:
                    json.dump({"settings": self.mw.config, "services": self.mw.services}, f, indent=4)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_file, CONFIG_FILE)
            except Exception as e:
                logger.error(f"Error saving screen_manual_state: {e}")
                try:
                    if os.path.exists(tmp_file):
                        os.remove(tmp_file)
                except OSError:
                    pass
        logger.info(f"[Screen] Manual override → {new_state}")
        worker = self._worker()
        if worker is not None:
            worker.request_update()
        return self.build_screen_state()

    def set_screen_auto(self):
        """Set the override back to automatic (night mode + slider)."""
        state = self.build_screen_state()
        if not state["worker_available"]:
            return state
        with _save_lock:
            self.mw.config["screen_manual_state"] = ""
            tmp_file = CONFIG_FILE + ".tmp"
            try:
                with open(tmp_file, "w", encoding="utf-8") as f:
                    json.dump({"settings": self.mw.config, "services": self.mw.services}, f, indent=4)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_file, CONFIG_FILE)
            except Exception as e:
                logger.error(f"Error saving screen_manual_state: {e}")
                try:
                    if os.path.exists(tmp_file):
                        os.remove(tmp_file)
                except OSError:
                    pass
        logger.info("[Screen] Manual override cleared (auto)")
        worker = self._worker()
        if worker is not None:
            worker.request_update()
        return self.build_screen_state()

    def build_history(self, day_text):
        """Readings of one day for the web view (invalid or empty date = today)."""
        try:
            day = datetime.strptime(day_text, "%Y-%m-%d").date()
        except ValueError:
            day = date.today()
        cfg = self.mw.config
        history = self.mw.sensor_monitor.history
        return {
            "day": day.isoformat(),
            "today": date.today().isoformat(),
            "days": [d.isoformat() for d in reversed(history.days())],
            "rows": history.load(day),
            "good": [float(cfg.get("sensor_hum_good_min", 40)), float(cfg.get("sensor_hum_good_max", 60))],
            "maxGap": max(300.0, float(cfg.get("sensor_poll_interval", 60)) * 3),
            "recording": bool(cfg.get("sensor_history_enabled", True)),
        }

    def build_daily(self, end_text, span_text):
        """Figures per day for the web view (span 0 = all days)."""
        try:
            end = datetime.strptime(end_text, "%Y-%m-%d").date()
        except ValueError:
            end = date.today()
        try:
            span = max(0, min(int(span_text), 36500))
        except ValueError:
            span = 7
        history = self.mw.sensor_monitor.history
        return {
            "day": end.isoformat(),
            "today": date.today().isoformat(),
            "days": [d.isoformat() for d in reversed(history.days())],
            "daily": [[d.isoformat(), *stats] for d, stats in history.daily(end, span)],
            "good": [float(self.mw.config.get("sensor_hum_good_min", 40)),
                     float(self.mw.config.get("sensor_hum_good_max", 60))],
            "recording": bool(self.mw.config.get("sensor_history_enabled", True)),
        }

    def build_continuous(self):
        """All days as 5-minute points for the continuous graph."""
        cfg = self.mw.config
        history = self.mw.sensor_monitor.history
        first, count, points = history.continuous()
        return {
            "today": date.today().isoformat(),
            "days": [d.isoformat() for d in reversed(history.days())],
            "first": first.isoformat() if first else None,
            "count": count,
            "points": points,
            "good": [float(cfg.get("sensor_hum_good_min", 40)), float(cfg.get("sensor_hum_good_max", 60))],
            "maxGap": max(600.0, float(cfg.get("sensor_poll_interval", 60)) * 3),
            "recording": bool(cfg.get("sensor_history_enabled", True)),
        }

    def sensor_state(self):
        cfg = self.mw.config
        temp, hum, status, fresh = self.mw.sensor_monitor.view()
        return {"temp": temp, "hum": hum, "status": status, "fresh": fresh,
                "sizes": sensor_sizes(cfg), "color": HUM_CSS[humidity_level(cfg, hum)],
                "tempColor": str(cfg.get("sensor_temp_color", "#f7fafc"))}

    def build_state(self, boot, since_raw):
        mw = self.mw
        cfg = mw.config
        try:
            since = json.loads(since_raw) if since_raw else {}
            if not isinstance(since, dict):
                since = {}
        except ValueError:
            since = {}

        force = (boot != self.boot)
        snap = getattr(mw, "screen_snapshot", None) or {"cards": []}
        cards = []
        for c in snap["cards"]:
            if c.get("shared"):
                members = []
                for m in c["shared"]:
                    u = int(m["uptime"])
                    members.append({"name": m["name"], "desc": m["desc"], "running": m["running"],
                                    "finished": m["finished"],
                                    "uptime": f"{u // 3600:02}:{(u % 3600) // 60:02}:{u % 60:02}"})
                cards.append({"id": c["id"], "shared": members})
                continue
            if c.get("mc"):
                cards.append({"id": "@mc", "mc": True})
                continue
            if c.get("clock"):
                time_text, date_text = clock_texts(cfg)
                cards.append({"id": c["id"], "clock": {
                    "time": time_text, "date": date_text,
                    "size": int(cfg.get("clock_time_size", 110)), "dateSize": int(cfg.get("clock_date_size", 22)),
                    "color": str(cfg.get("clock_time_color", "#f7fafc")),
                    "dateColor": str(cfg.get("clock_date_color", "#a0aec0"))}})
                continue
            if c.get("sensor"):
                cards.append({"id": c["id"], "sensor": self.sensor_state()})
                continue
            try:
                ep, sq = (int(v) for v in since.get(c["id"], [-1, 0]))
            except (TypeError, ValueError):
                ep, sq = -1, 0

            if force:
                ep = -1

            u = int(c["uptime"])
            cards.append({
                "id": c["id"],
                "name": c["name"],
                "desc": c["desc"],
                "running": c["running"],
                "finished": c["finished"],
                "uptime": f"{u // 3600:02}:{(u % 3600) // 60:02}:{u % 60:02}",
                "log": c["ref"].web_export(ep, sq),
            })

        mc = None
        if getattr(mw, "mc_card", None) is not None:
            mon = getattr(mw, "mc_monitor", None)
            host = (cfg.get("mc_server_host") or "").strip() or "any host"
            clients = list(mon.snapshot) if mon else []
            mc = {
                "sub": f"{host}  ·  port {cfg.get('mc_server_port', 25565)}",
                "clients": [{"name": x["name"], "state": x["state"], "since": x["since_text"], "loc": x.get("location", "")} for x in clients],
            }
            if panel_view(mw) == "sensor":
                mc["sensor"] = self.sensor_state()

        return {
            "boot": self.boot,
            "font": {"family": str(cfg.get("font_family", "Consolas")), "size": int(cfg.get("font_size", 10))},
            "cards": cards,
            "mc": mc,
            "cpu": None if getattr(mw, "cpu_temp", None) is None else round(mw.cpu_temp, 1),
        }

# -------------------------------------------------------------
# MAIN APPLICATION
# -------------------------------------------------------------
class ServerManagerApp(QMainWindow):
    MAX_SERVICES = 8
    CPU_TEMP_INTERVAL_MS = 20000   # CPU temperature: the UI, web page and Smart Screen share this value

    def __init__(self):
        super().__init__()
        self.config, self.services = load_all_data()

        self.mc_monitor = None
        if PSUTIL_AVAILABLE:
            self.mc_monitor = MinecraftMonitor(self)
            self.mc_monitor.start()
        else:
            logger.warning("psutil is missing (pip install psutil): Minecraft monitor disabled.")

        self.sensor_monitor = SensorMonitor(self)
        self.sensor_monitor.start()

        if len(self.services) > self.MAX_SERVICES:
            self.services = self.services[:self.MAX_SERVICES]

        self.setWindowTitle("Command Center & Process Dispatcher")
        self.resize(1500, 880)

        self.setStyleSheet("""
            QMainWindow { background-color: #141922; }
            #Card {
                background-color: #1d232f;
                border: 1px solid #2e3849;
                border-radius: 6px;
            }
            QScrollBar:vertical {
                border: none;
                background: #141922;
                width: 8px;
                margin: 0;
            }
            QScrollBar::handle:vertical {
                background: #374358;
                border-radius: 4px;
                min-height: 28px;
            }
            QScrollBar::handle:vertical:hover { background: #4a5a78; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
                border: none;
                background: none;
            }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
        """)

        self.apply_live_settings()

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        self.root_layout = QVBoxLayout(central_widget)
        self.root_layout.setContentsMargins(16, 12, 16, 12)
        self.root_layout.setSpacing(10)

        header = QHBoxLayout()

        title_box = QVBoxLayout()
        title = QLabel("Operations Command Console")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #f7fafc;")
        subtitle = QLabel("Centralized live process monitoring & task automation.")
        subtitle.setStyleSheet("font-size: 11px; color: #a0aec0;")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box)

        header.addStretch()

        self.cpu_label = QLabel("CPU --")
        self.cpu_label.setFixedHeight(30)
        self.cpu_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.cpu_label)

        app_logs_btn = QPushButton("📋 App Logs")
        app_logs_btn.setFixedHeight(30)
        app_logs_btn.setStyleSheet("background-color: #3b4252; color: #88c0d0; font-weight: bold; border-radius: 4px; padding: 0 10px;")
        app_logs_btn.clicked.connect(self.open_internal_logs)
        header.addWidget(app_logs_btn)

        history_btn = QPushButton("\U0001F4C8 Sensor History")
        history_btn.setFixedHeight(30)
        history_btn.setStyleSheet("background-color: #3b4252; color: #f6ad55; font-weight: bold; border-radius: 4px; padding: 0 10px;")
        history_btn.clicked.connect(self.open_sensor_history)
        header.addWidget(history_btn)

        self.add_btn = QPushButton("➕ Add Process")
        self.add_btn.setFixedHeight(30)
        self.add_btn.setStyleSheet("background-color: #4a5568; color: white; font-weight: bold; border-radius: 4px; padding: 0 10px;")
        self.add_btn.clicked.connect(self.open_add_dialog)
        header.addWidget(self.add_btn)

        settings_btn = QPushButton("⚙ Settings")
        settings_btn.setFixedHeight(30)
        settings_btn.setStyleSheet("background-color: #4a5568; color: white; font-weight: bold; border-radius: 4px; padding: 0 10px;")
        settings_btn.clicked.connect(self.open_settings)
        header.addWidget(settings_btn)

        start_all_btn = QPushButton("▶ Start All")
        start_all_btn.setFixedHeight(30)
        start_all_btn.setStyleSheet("background-color: #38a169; color: white; font-weight: bold; border-radius: 4px; padding: 0 12px;")
        start_all_btn.clicked.connect(self.start_all)
        header.addWidget(start_all_btn)

        stop_all_btn = QPushButton("⏹ Stop All")
        stop_all_btn.setFixedHeight(30)
        stop_all_btn.setStyleSheet("background-color: #e53e3e; color: white; font-weight: bold; border-radius: 4px; padding: 0 12px;")
        stop_all_btn.clicked.connect(self.stop_all)
        header.addWidget(stop_all_btn)

        self.root_layout.addLayout(header)

        scroll_container = QScrollArea()
        scroll_container.setWidgetResizable(True)
        scroll_container.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        self.cards_widget = QWidget()
        self.cards_grid = QGridLayout(self.cards_widget)
        self.cards_grid.setSpacing(10)
        self.cards_grid.setContentsMargins(0, 0, 0, 0)

        self.cards = []
        self.render_cards()

        scroll_container.setWidget(self.cards_widget)
        self.root_layout.addWidget(scroll_container)

        self.screen_snapshot = {"cards": []}
        self.refresh_screen_snapshot()
        self.snapshot_timer = QTimer(self)
        self.snapshot_timer.setInterval(2000)
        self.snapshot_timer.timeout.connect(self.refresh_screen_snapshot)
        self.snapshot_timer.start()

        self.cpu_reader = CpuTempReader()
        self.cpu_temp = None
        self.update_cpu_temp()
        self.cpu_timer = QTimer(self)
        self.cpu_timer.setInterval(self.CPU_TEMP_INTERVAL_MS)
        self.cpu_timer.timeout.connect(self.update_cpu_temp)
        self.cpu_timer.start()

        self.web = None
        if self.config.get("web_enabled", True):
            self.web = WebDashboard(self)
            self.web.start()

        if TURING_AVAILABLE:
            self.screen_worker = SmartScreenWorker(self)
            self.screen_worker.start()

    def update_cpu_temp(self):
        temp = self.cpu_reader.read()
        self.cpu_temp = temp
        if temp is None:
            fg, bg, text = "#cbd5e0", "#2d3748", "CPU --"
        else:
            text = f"CPU {temp:.0f}\u00b0C"
            if temp < 70:
                fg, bg = "#68d391", "#22543d"
            elif temp < 85:
                fg, bg = "#ecc94b", "#604c18"
            else:
                fg, bg = "#fc8181", "#742a2a"
        self.cpu_label.setText(text)
        self.cpu_label.setStyleSheet(
            f"background-color: {bg}; color: {fg}; font-weight: bold; font-size: 12px; border-radius: 4px; padding: 0 12px;")

    def refresh_screen_snapshot(self):
        cards = []
        for card in self.cards:
            running = bool(card.process and card.process.state() == QProcess.ProcessState.Running)
            cards.append({
                "id": str(card.config.get("id") or len(cards)),
                "name": str(card.config.get("name", "")),
                "desc": str(card.config.get("desc", "")),
                "port": card.config.get("port_to_clean"),
                "running": running,
                "finished": card.has_finished,
                "uptime": card.uptime_seconds,
                "logs": list(card.screen_lines)[-4:],
                "ref": card,
            })
        self.update_replacement(cards)
        self.update_shares()
        by_key = {c["id"]: c for c in cards}
        by_key["@mc"] = {"id": "@mc", "mc": True, "name": "", "desc": "", "running": False}
        services = {c["id"]: dict(c) for c in cards}     # before the sensor or clock overwrites them
        if self.replaced_id in by_key:
            by_key[self.replaced_id].update(name="Room Sensor", desc="", running=False, sensor=True, mc=False)
        if self.clock_id in by_key:
            by_key[self.clock_id].update(name="", desc="", running=False, clock=True, mc=False)
        keys = self.panel_keys()
        for a, b in self.pairs:
            first, second = self.pair_order((a, b), keys)
            by_key[first] = {"id": first, "name": "", "desc": "", "running": False,
                             "shared": [services[first], services[second]]}
            if second not in (self.replaced_id, self.clock_id):
                keys.remove(second)
        ordered = [by_key[k] for k in keys if k != "@mc" or self.mc_card or k in (self.replaced_id, self.clock_id)]
        self.screen_snapshot = {"cards": ordered}
        if self.sensor_card:
            self.sensor_card.refresh()

    def service_ids(self):
        return [str(card.config.get("id") or i) for i, card in enumerate(self.cards)]

    def panel_keys(self):
        """All panels in the configured order; new panels go at the end."""
        known = self.service_ids() + ["@mc"]
        order = [k for k in dict.fromkeys(self.config.get("panel_order") or []) if k in known]
        return order + [k for k in known if k not in order]

    def drop_shared(self):
        for widget in self.shared_cards.values():
            self.cards_grid.removeWidget(widget)
            widget.timer.stop()
            widget.hide()
            widget.deleteLater()
        self.shared_cards = {}
        self.pairs = []
        self._share_state = None

    def update_shares(self):
        ids = self.service_ids()
        replaced = {self.replaced_id, self.clock_id}
        # If both members are replaced there is no room left for the shared panel.
        pairs = [p for p in shared_pairs(self.config, ids) if not set(p) <= replaced]
        state = (tuple(pairs), self.replaced_id, self.clock_id)
        if state == self._share_state:
            return
        self.drop_shared()
        self._share_state = state
        self.pairs = pairs
        keys = self.panel_keys()
        for pair in pairs:
            first, second = self.pair_order(pair, keys)
            self.shared_cards[first] = SharedCard([self.cards[ids.index(first)], self.cards[ids.index(second)]])
        hidden = {k for pair in pairs for k in pair} | {self.replaced_id, self.clock_id}
        for key, card in zip(ids, self.cards):
            card.setVisible(key not in hidden)
        self.sync_mc_card()

    def pair_order(self, pair, keys):
        """(spot of the shared panel, other member): a replaced member leaves its spot to the clock/sensor."""
        replaced = (self.replaced_id, self.clock_id)
        return sorted(pair, key=lambda k: (k in replaced, keys.index(k)))

    def arrange(self):
        ids = self.service_ids()
        widgets = []
        paired = {k for pair in self.pairs for k in pair}
        for key in self.panel_keys():
            if key in self.shared_cards:
                widgets.append(self.shared_cards[key])
            elif key == self.replaced_id:
                widgets.append(self.sensor_card)
            elif key == self.clock_id:
                widgets.append(self.clock_card)
            elif key in paired:
                continue
            elif key == "@mc":
                widgets.append(self.mc_card)
            else:
                widgets.append(self.cards[ids.index(key)])
        widgets = [w for w in widgets if w is not None]
        # Also remove hidden (replaced) cards from the grid.
        for w in self.cards + widgets:
            self.cards_grid.removeWidget(w)
        for i, w in enumerate(widgets):
            self.cards_grid.addWidget(w, i // 3, i % 3)

    def update_replacement(self, cards):
        """Put the sensor and/or clock in the spot of the chosen service (only if it is not running)."""
        # A service in a shared panel stays visible there, so it can always be replaced.
        paired = {k for pair in shared_pairs(self.config, [c["id"] for c in cards]) for k in pair}
        idle = {c["id"] for c in cards if not c["running"]} | {"@mc"} | paired
        sensor = str(self.config.get("sensor_replaces") or "")
        clock = str(self.config.get("clock_replaces") or "")
        sensor = sensor if sensor in idle else ""
        clock = clock if clock in idle and clock != sensor else ""
        if (sensor, clock) == (self.replaced_id, self.clock_id):
            return
        self.remove_extra_cards()
        self.replaced_id, self.clock_id = sensor, clock
        ids = self.service_ids()
        for key in (sensor, clock):
            if key and key != "@mc":
                self.cards[ids.index(key)].hide()
        if sensor:
            self.sensor_card = MinecraftCard(self, sensor_only=True)
        if clock:
            self.clock_card = ClockCard(self)
        self.sync_mc_card()
        if self.mc_card:
            self.mc_card.refresh()

    def remove_extra_cards(self):
        for card in (self.sensor_card, self.clock_card):
            if card:
                self.cards_grid.removeWidget(card)
                card.timer.stop()
                card.hide()
                card.deleteLater()
        self.sensor_card = self.clock_card = None
        for card in self.cards:
            card.show()
        self.replaced_id = self.clock_id = ""

    def render_cards(self):
        old = getattr(self, "mc_card", None)
        if old is not None:
            self.cards_grid.removeWidget(old)
            old.timer.stop()
            old.hide()
            old.deleteLater()
        self.mc_card = None
        if getattr(self, "sensor_card", None) or getattr(self, "clock_card", None):
            self.remove_extra_cards()
        self.sensor_card = self.clock_card = None
        self.replaced_id = self.clock_id = ""

        if hasattr(self, "shared_cards"):
            self.drop_shared()
        self.shared_cards, self.pairs, self._share_state = {}, [], None

        for card in self.cards:
            self.cards_grid.removeWidget(card)
            card.setParent(None)
        self.cards = []

        for idx, srv in enumerate(self.services):
            card = ServiceCard(srv, self)
            self.cards.append(card)
            self.cards_grid.addWidget(card, idx // 3, idx % 3)

        self.sync_mc_card()

    def sync_mc_card(self):
        card = getattr(self, "mc_card", None)
        has_mc = bool(self.mc_monitor and self.config.get("mc_clients"))
        has_sensor = find_devices_file(str(self.config.get("sensor_devices_file") or "").strip()) is not None
        if self.replaced_id:
            has_sensor, forced = False, False
        else:
            forced = self.config.get("panel_mode") == "sensor"
        want = bool((has_mc or has_sensor or forced) and len(self.cards) - len(self.pairs)
                    + sum(k in (self.replaced_id, self.clock_id) for p in self.pairs for k in p) < 6
                    and "@mc" not in (self.replaced_id, self.clock_id))
        if want and card is None:
            idx = len(self.cards)
            self.mc_card = MinecraftCard(self)
            self.cards_grid.addWidget(self.mc_card, idx // 3, idx % 3)
        elif not want and card is not None:
            self.cards_grid.removeWidget(card)
            card.timer.stop()
            card.hide()
            card.deleteLater()
            self.mc_card = None
        self.arrange()

    def open_sensor_history(self):
        dialog = SensorHistoryDialog(self)
        dialog.exec()
        dialog.timer.stop()
        dialog.deleteLater()

    def open_internal_logs(self):
        dialog = InternalAppLogViewer(self)
        dialog.exec()

    def open_add_dialog(self):
        if len(self.services) >= self.MAX_SERVICES:
            QMessageBox.information(
                self, "Process Limit Reached",
                f"You currently have {self.MAX_SERVICES} processes configured, which is the maximum allowed limit for now."
            )
            return

        diag = AddServiceDialog(self)
        if diag.exec():
            new_srv = diag.get_data()
            partner = diag.share_box.currentData()
            if partner:
                self.config["shared_spots"] = list(self.config.get("shared_spots") or []) + [[partner, new_srv["id"]]]
            self.services.append(new_srv)
            save_all_data(self.config, self.services)
            self.render_cards()
            self.refresh_screen_snapshot()

    def open_settings(self, _checked=False, tab=None):
        diag = SettingsDialog(self.config, self.services, self, initial_tab=tab)
        if diag.exec():
            self.config = diag.config
            save_all_data(self.config, self.services)
            self.apply_live_settings()
            for card in self.cards:
                card.refresh_labels()
            self.sync_mc_card()
            if self.mc_card:
                self.mc_card.refresh()
            self.refresh_screen_snapshot()
            if getattr(self, "screen_worker", None) is not None:
                self.screen_worker.request_update()
            if (not same_path(effective_lib_path(self.config.get("turing_lib_path")), TURING_LIB_PATH)
                    or not same_path(self.config.get("app_log_file"), APP_LOG_FILE)):
                QMessageBox.information(
                    self, "Restart Required",
                    "The Turing library folder and/or app log file changed.\n"
                    "Restart the dashboard for this to take effect."
                )

    def apply_live_settings(self):
        opacity = self.config.get("window_opacity", 100)
        if opacity < 100:
            self.setWindowOpacity(opacity / 100.0)
        else:
            self.setWindowOpacity(1.0)

        for card in getattr(self, "cards", []):
            card.apply_font_settings()

    def start_all(self):
        for key, card in zip(self.service_ids(), self.cards):
            if key not in (self.replaced_id, self.clock_id) or any(key in p for p in self.pairs):
                card.start_service()

    def stop_all(self):
        for card in self.cards:
            card.stop_service(confirm=False)

    def closeEvent(self, event):
        running_cards = [
            card for card in self.cards
            if card.process and card.process.state() != QProcess.ProcessState.NotRunning
        ]

        if running_cards:
            count = len(running_cards)
            names = ", ".join([c.config['name'] for c in running_cards])
            reply = QMessageBox.warning(
                self, "Active Tasks Running",
                f"There are {count} active service(s) running:\n\n{names}\n\n"
                f"Closing the application will terminate all of them. Continue with exit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return

        self.snapshot_timer.stop()
        self.cpu_timer.stop()
        if getattr(self, "web", None):
            self.web.stop()
        if self.mc_monitor:
            self.mc_monitor.stop()
        self.sensor_monitor.stop()
        if hasattr(self, 'screen_worker'):
            self.screen_worker.stop()

        for card in running_cards:
            try:
                card.process.readyReadStandardOutput.disconnect()
                card.process.started.disconnect()
                card.process.finished.disconnect()
            except (TypeError, RuntimeError):
                pass

        pids = [card.process.processId() for card in running_cards if card.process.processId() > 0]
        procs = []
        for pid in pids:
            p = subprocess.Popen(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW
            )
            procs.append(p)

        for p in procs:
            try:
                p.wait(timeout=0.3)
            except subprocess.TimeoutExpired:
                pass

        for card in running_cards:
            card.process.kill()
            card.process.waitForFinished(100)

        for card in running_cards:
            port = card.config.get("port_to_clean")
            if port:
                card.clean_port_instant(port, from_async_thread=False)

        QThreadPool.globalInstance().waitForDone(500)
        event.accept()

if __name__ == "__main__":
    if os.name == "nt":                # own taskbar icon, also when started through python.exe
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OperationsCommandCenter")
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(os.path.join(getattr(sys, "_MEIPASS", BASE_DIR), "assets", "icon.ico")))
    window = ServerManagerApp()
    window.show()
    sys.exit(app.exec())
