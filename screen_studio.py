"""
Screen Studio (PyQt5) - Windows smart screen recorder
=====================================================
pip install PyQt5 mss opencv-python numpy pynput Pillow uiautomation soundcard imageio-ffmpeg
Optional: pip install pytesseract  (+ install Tesseract-OCR)   -> OCR auto blur
(imageio-ffmpeg bundles ffmpeg, used to mux audio + H.264 re-encode; a system ffmpeg in PATH also works)

Hotkeys: F9 = start/stop recording, F10 = screenshot
"""
import os
import re
import sys
import time
import math
import random
import ctypes
import ctypes.wintypes
import shutil
import wave
import platform
import threading
import subprocess
from collections import deque
from dataclasses import dataclass, field, asdict

if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

from PyQt5.QtCore import Qt, QThread, pyqtSignal, QRect, QTimer, QUrl
from PyQt5.QtGui import (QImage, QPixmap, QPainter, QColor, QPen, QPalette,
                         QLinearGradient, QBrush, QFont, QIcon, QDesktopServices)
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QTabWidget,
    QComboBox, QSlider, QLabel, QCheckBox, QPushButton, QSpinBox, QFileDialog,
    QColorDialog, QListWidget, QSplashScreen, QSystemTrayIcon, QMenu, QMessageBox,
)

# Heavy modules are imported lazily (load_heavy) so the loading screen shows first.
np = cv2 = mss = Image = ImageDraw = ImageFilter = ImageOps = mouse = keyboard = None
AUDIO = None

APP_VERSION = "1.0.0"
DEV_SITE = "https://pixelforgestudioprabhath.netlify.app"
# Update source: a JSON file you host (see update_server/version.json) OR a GitHub
# "releases/latest" API URL, e.g. https://api.github.com/repos/<user>/<repo>/releases/latest
UPDATE_URL = "https://api.github.com/repos/Prabhath528/ScreenStudio/releases/latest"


def parse_ver(v):
    nums = re.findall(r"\d+", str(v))
    return tuple(int(x) for x in nums[:4]) or (0,)


def fetch_update_info():
    import urllib.request
    import json
    req = urllib.request.Request(UPDATE_URL, headers={
        "User-Agent": f"ScreenStudio/{APP_VERSION}", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=8) as r:
        data = json.loads(r.read().decode("utf-8"))
    if "tag_name" in data:   # GitHub releases API
        return {"version": data["tag_name"], "url": data.get("html_url", ""), "notes": data.get("body", "") or ""}
    return {"version": str(data.get("version", "")),
            "url": data.get("download_url") or data.get("url", ""),
            "notes": data.get("notes", "")}


def load_heavy(step):
    global np, cv2, mss, Image, ImageDraw, ImageFilter, ImageOps, mouse, keyboard
    step(8, "Loading numpy...")
    import numpy as np
    step(18, "Loading OpenCV (video engine)...")
    import cv2
    step(30, "Loading screen capture...")
    import mss
    step(38, "Loading image tools...")
    from PIL import Image, ImageDraw, ImageFilter, ImageOps
    step(46, "Loading mouse & keyboard hooks...")
    from pynput import mouse, keyboard


def find_ffmpeg():
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def splash_pixmap(pct, text):
    W, H = 520, 300
    pm = QPixmap(W, H)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, W, H)
    g.setColorAt(0, QColor(45, 32, 105))
    g.setColorAt(1, QColor(14, 14, 24))
    p.fillRect(0, 0, W, H, QBrush(g))
    logo = QPixmap(resource_path("assets/logo.png"))
    if not logo.isNull():
        p.drawPixmap((W - 56) // 2, 12, logo.scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    p.setPen(QColor(255, 255, 255))
    p.setFont(QFont("Segoe UI", 28, QFont.Bold))
    p.drawText(QRect(0, 70, W, 56), Qt.AlignCenter, "Screen Studio")
    p.setFont(QFont("Segoe UI", 10))
    p.setPen(QColor(190, 190, 225))
    p.drawText(QRect(0, 128, W, 24), Qt.AlignCenter, "Record  •  Crop  •  Blur  •  Share")
    p.drawText(QRect(0, 266, W, 22), Qt.AlignCenter, "by Prabhath Kelum  |  Pixel Forge Studio")
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 40))
    p.drawRoundedRect(60, 210, W - 120, 8, 4, 4)
    p.setBrush(QColor(110, 140, 255))
    p.drawRoundedRect(60, 210, int((W - 120) * pct / 100), 8, 4, 4)
    p.setPen(QColor(205, 205, 235))
    p.drawText(QRect(0, 228, W, 24), Qt.AlignCenter, f"{text}   {int(pct)}%")
    p.end()
    return pm

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------
TEMPLATES = {
    "TikTok / Reels / Shorts (9:16)": (1080, 1920),
    "Instagram Post (4:5)": (1080, 1350),
    "Instagram / LinkedIn Square (1:1)": (1080, 1080),
    "Pinterest (2:3)": (1000, 1500),
    "YouTube / Landscape (16:9)": (1920, 1080),
    "Facebook / X Video (16:9 HD)": (1280, 720),
}
ANCHORS = {  # where the mouse sits inside the crop (fraction x, y)
    "Center": (0.5, 0.5), "Left": (0.22, 0.5), "Right": (0.78, 0.5),
    "Top": (0.5, 0.22), "Bottom": (0.5, 0.78),
}
EFFECTS = ["None", "Ripple", "Pulse", "Double Ring", "Focus In", "Starburst",
           "Crosshair", "Sparkles", "Glow", "Square Wave", "Bullseye"]
GRADIENTS = {
    "Sunset": ((255, 94, 98), (255, 195, 113)),
    "Ocean": ((0, 198, 255), (0, 114, 255)),
    "Purple Haze": ((142, 45, 226), (74, 0, 224)),
    "Mint": ((17, 153, 142), (56, 239, 125)),
    "Peach": ((255, 154, 158), (250, 208, 196)),
    "Midnight": ((15, 32, 39), (44, 83, 100)),
    "Candy": ((255, 0, 204), (51, 51, 153)),
    "Gold": ((247, 151, 30), (255, 210, 0)),
}
CLICK_DURATION = 0.7
SENSITIVE_NAME = re.compile(
    r"(pass(word)?|pwd|user\s?name|e-?mail|login|account|card|cvv|cvc|iban|"
    r"routing|swift|\bpin\b|otp|secret|token|ssn)", re.I)
OCR_PATTERNS = [re.compile(p, re.I) for p in (
    r"[\w.+-]+@[\w-]+\.[\w.]+",
    r"(?:\d[ -]?){12,19}",
    r"\b\d{9,}\b",
    r"(?:pass(?:word)?|pwd|pin|cvv|cvc|iban|account(?:\s*(?:no|number|#))?)\s*[:=]?\s*\S+",
)]


@dataclass
class Settings:
    template: str = "TikTok / Reels / Shorts (9:16)"
    zoom: float = 1.5
    follow: bool = True
    align: str = "Center"
    manual_ax: float = 0.5
    manual_ay: float = 0.5
    fixed_cx: int = 960
    fixed_cy: int = 540
    smooth: float = 0.15
    fps: int = 30
    out_scale: float = 1.0
    crf: int = 23
    out_dir: str = os.path.join(os.path.expanduser("~"), "Videos", "ScreenStudio")
    minimize: bool = True          # hide the app window while recording / capturing
    auto_update: bool = True
    rec_mic: bool = False
    rec_sys: bool = False
    mic_id: str = ""
    sys_id: str = ""
    mic_vol: float = 1.0
    sys_vol: float = 1.0
    auto_duck: bool = True
    duck_level: float = 0.25      # device audio level while mic is speaking
    duck_thr: float = -42.0       # mic threshold in dB (lower = more sensitive)
    auto_info: bool = False
    effect: str = "Ripple"
    effect_color: tuple = (0, 200, 255)       # RGB
    effect_size: float = 1.0
    draw_cursor: bool = True
    highlight: bool = True
    highlight_color: tuple = (255, 230, 0)    # RGB
    spotlight: bool = False
    auto_blur: bool = False
    ocr_blur: bool = False
    blur_rects: list = field(default_factory=list)   # absolute screen (x, y, w, h)
    click_trail: bool = False
    shot_mode: str = "Select area"
    bg: str = "Sunset"
    bg_c1: tuple = (30, 30, 46)        # solid color / color 1 (RGB)
    bg_c2: tuple = (110, 140, 255)     # color 2 / pattern accent (RGB)
    bg_angle: int = 135
    bg_image: str = ""
    bg_images: list = field(default_factory=list)
    bg_img_mode: str = "Cover (fill)"
    bg_blur: int = 0
    bg_dim: int = 0
    padding: int = 80
    radius: int = 28
    shadow: bool = True
    fit_template: bool = True


class Shared:
    def __init__(self):
        self.clicks = []       # (x, y, t, seed)
        self.down = False
        self.auto_rects = []   # detected sensitive areas (x, y, w, h)
        self.recording = False
        self.rec_t0 = 0.0
        self.rec_name = ""
        self.click_n = 0
        self.click_log = []    # click path: dicts logged only while recording


def foreground_title():
    try:
        u = ctypes.windll.user32
        hwnd = u.GetForegroundWindow()
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except Exception:
        return ""


def bgr(c):
    return (int(c[2]), int(c[1]), int(c[0]))


def cursor_pos():
    pt = ctypes.wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def crop_geometry(aspect, sw, sh, zoom):
    if sw / sh > aspect:
        h = sh
        w = h * aspect
    else:
        w = sw
        h = w / aspect
    w = int(w / zoom) // 2 * 2
    h = int(h / zoom) // 2 * 2
    return max(w, 16), max(h, 16)


def anchor_of(st):
    if st.align == "Manual":
        return st.manual_ax, st.manual_ay
    return ANCHORS.get(st.align, (0.5, 0.5))


# --------------------------------------------------------------------------
# Image helpers (blur / effects)
# --------------------------------------------------------------------------
def blur_region(img, rect, ox, oy, pad=0):
    x, y, w, h = rect
    x0 = max(0, x - pad - ox)
    y0 = max(0, y - pad - oy)
    x1 = min(img.shape[1], x + w + pad - ox)
    y1 = min(img.shape[0], y + h + pad - oy)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    roi = img[y0:y1, x0:x1]
    small = cv2.resize(roi, (max(1, (x1 - x0) // 10), max(1, (y1 - y0) // 10)),
                       interpolation=cv2.INTER_AREA)
    big = cv2.resize(small, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR)
    roi[:] = cv2.GaussianBlur(big, (0, 0), 6)


def blend_circle(img, x, y, r, color, alpha):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = max(0, x - r), max(0, y - r), min(w, x + r), min(h, y + r)
    if x1 <= x0 or y1 <= y0:
        return
    roi = img[y0:y1, x0:x1]
    layer = roi.copy()
    cv2.circle(layer, (x - x0, y - y0), r, color, -1, cv2.LINE_AA)
    roi[:] = cv2.addWeighted(layer, alpha, roi, 1 - alpha, 0)


def apply_spotlight(img, x, y, r):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = max(0, x - r), max(0, y - r), min(w, x + r), min(h, y + r)
    keep = img[y0:y1, x0:x1].copy() if (x1 > x0 and y1 > y0) else None
    img[:] = cv2.convertScaleAbs(img, alpha=0.4)
    if keep is None:
        return
    yy, xx = np.ogrid[y0:y1, x0:x1]
    d = np.sqrt((xx - x) ** 2 + (yy - y) ** 2)
    m = np.clip((r - d) / (r * 0.35), 0, 1)[..., None].astype(np.float32)
    roi = img[y0:y1, x0:x1]
    roi[:] = (roi * (1 - m) + keep * m).astype(np.uint8)


def draw_cursor_arrow(img, x, y, s):
    pts = np.array([(0, 0), (0, 17), (4, 13), (8, 21), (11, 19.5), (7, 12.5), (12, 12.5)],
                   dtype=np.float32) * s + np.array([x, y], dtype=np.float32)
    pts = pts.astype(np.int32)
    cv2.fillPoly(img, [pts], (255, 255, 255), cv2.LINE_AA)
    cv2.polylines(img, [pts], True, (0, 0, 0), max(1, int(s)), cv2.LINE_AA)


def draw_effect(img, name, x, y, p, color, s, seed):
    """Click effect. (x, y) local coords, p = progress 0..1, s = size scale."""
    if name == "None":
        return
    R = int(110 * s)
    h, w = img.shape[:2]
    x0, y0, x1, y1 = max(0, x - R), max(0, y - R), min(w, x + R), min(h, y + R)
    if x1 <= x0 or y1 <= y0:
        return
    roi = img[y0:y1, x0:x1]
    c = (x - x0, y - y0)
    t = max(2, int(4 * s))
    e = 1 - (1 - p) ** 2
    alpha = 1 - p
    AA = cv2.LINE_AA

    if name == "Glow":
        m = np.zeros(roi.shape[:2], np.float32)
        cv2.circle(m, c, max(2, int(R * 0.6 * (0.5 + 0.5 * e))), 1.0, -1)
        m = cv2.GaussianBlur(m, (0, 0), max(1.0, R * 0.18))[..., None] * (1 - p)
        roi[:] = (roi * (1 - m) + np.array(color, np.float32) * m).astype(np.uint8)
        return

    layer = roi.copy()
    if name == "Ripple":
        cv2.circle(layer, c, int(R * 0.9 * e) + 2, color, t, AA)
    elif name == "Pulse":
        cv2.circle(layer, c, int(R * 0.7 * e) + 4, color, -1, AA)
        alpha *= 0.6
    elif name == "Double Ring":
        cv2.circle(layer, c, int(R * 0.9 * e) + 2, color, t, AA)
        cv2.circle(layer, c, int(R * 0.9 * max(0.0, e - 0.25)) + 2, color, t, AA)
    elif name == "Focus In":
        cv2.circle(layer, c, int(R * 0.9 * (1 - e)) + 8, color, t, AA)
        alpha = 1 - p ** 3
    elif name == "Starburst":
        r_in, r_out = int(R * (0.15 + 0.5 * e)), int(R * (0.35 + 0.6 * e))
        for i in range(8):
            a = i * math.pi / 4
            cv2.line(layer, (int(c[0] + r_in * math.cos(a)), int(c[1] + r_in * math.sin(a))),
                     (int(c[0] + r_out * math.cos(a)), int(c[1] + r_out * math.sin(a))), color, t, AA)
    elif name == "Crosshair":
        arm = int(R * (0.45 + 0.4 * e))
        cv2.line(layer, (c[0] - arm, c[1]), (c[0] + arm, c[1]), color, t, AA)
        cv2.line(layer, (c[0], c[1] - arm), (c[0], c[1] + arm), color, t, AA)
        cv2.circle(layer, c, int(R * 0.3), color, t, AA)
    elif name == "Sparkles":
        rng = random.Random(seed)
        for i in range(14):
            a = 2 * math.pi * i / 14 + rng.uniform(-0.2, 0.2)
            d = R * 0.9 * e * rng.uniform(0.6, 1.0)
            cv2.circle(layer, (int(c[0] + d * math.cos(a)), int(c[1] + d * math.sin(a))),
                       max(2, int(5 * s * (1 - p))), color, -1, AA)
    elif name == "Square Wave":
        half = int(R * 0.7 * e) + 4
        ang = p * math.pi / 2
        pts = []
        for k in range(4):
            a = ang + math.pi / 4 + k * math.pi / 2
            pts.append((int(c[0] + half * 1.41 * math.cos(a)), int(c[1] + half * 1.41 * math.sin(a))))
        cv2.polylines(layer, [np.array(pts, np.int32)], True, color, t, AA)
    elif name == "Bullseye":
        cv2.circle(layer, c, max(3, int(10 * s)), color, -1, AA)
        cv2.circle(layer, c, int(R * 0.6 * e) + 10, color, t, AA)
    alpha = float(min(1.0, max(0.0, alpha)))
    roi[:] = cv2.addWeighted(layer, alpha, roi, 1 - alpha, 0)


# --------------------------------------------------------------------------
# Sensitive-data detector (UI Automation password/user fields + optional OCR)
# --------------------------------------------------------------------------
class Detector(threading.Thread):
    def __init__(self, st, shared):
        super().__init__(daemon=True)
        self.st, self.shared = st, shared
        self.stop_evt = threading.Event()

    def run(self):
        try:
            import uiautomation as auto
        except Exception:
            auto = None
        if auto:
            with auto.UIAutomationInitializerInThread():
                self.loop(auto)
        else:
            self.loop(None)

    def loop(self, auto):
        seen, last_ocr = {}, 0.0
        with mss.mss() as sct:
            mon = sct.monitors[1]
            while not self.stop_evt.is_set():
                now = time.time()
                if self.st.auto_blur or self.st.ocr_blur:
                    new = []
                    if self.st.auto_blur and auto:
                        try:
                            new += self.scan_uia(auto)
                        except Exception:
                            pass
                    if self.st.ocr_blur and now - last_ocr > 1.2:
                        last_ocr = now
                        try:
                            new += self.scan_ocr(sct, mon)
                        except Exception:
                            pass
                    for r in new:
                        seen[r] = now
                    seen = {r: t for r, t in seen.items() if now - t < 3.0}
                    self.shared.auto_rects = list(seen.keys())
                else:
                    seen = {}
                    self.shared.auto_rects = []
                time.sleep(0.2)

    @staticmethod
    def scan_uia(auto):
        found, t0 = [], time.time()
        win = auto.GetForegroundControl()
        if not win:
            return found
        for ctrl, _depth in auto.WalkControl(win, includeTop=True, maxDepth=14):
            if time.time() - t0 > 0.35:
                break
            try:
                if ctrl.ControlTypeName != "EditControl":
                    continue
                is_pw = ctrl.GetPropertyValue(auto.PropertyId.IsPasswordProperty)
                if is_pw or SENSITIVE_NAME.search(ctrl.Name or ""):
                    r = ctrl.BoundingRectangle
                    if r.width() > 0 and r.height() > 0:
                        found.append((r.left, r.top, r.width(), r.height()))
            except Exception:
                continue
        return found

    @staticmethod
    def scan_ocr(sct, mon):
        import pytesseract
        img = np.ascontiguousarray(np.asarray(sct.grab(mon))[:, :, :3])
        d = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
        lines = {}
        for i, t in enumerate(d["text"]):
            if t.strip() and float(d["conf"][i]) > 30:
                lines.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(i)
        out = []
        for idxs in lines.values():
            text, spans = "", []
            for i in idxs:
                if text:
                    text += " "
                spans.append((len(text), len(text) + len(d["text"][i]), i))
                text += d["text"][i]
            for pat in OCR_PATTERNS:
                for m in pat.finditer(text):
                    hit = [i for a, b, i in spans if a < m.end() and b > m.start()]
                    if hit:
                        x0 = min(d["left"][i] for i in hit)
                        y0 = min(d["top"][i] for i in hit)
                        x1 = max(d["left"][i] + d["width"][i] for i in hit)
                        y1 = max(d["top"][i] + d["height"][i] for i in hit)
                        out.append((mon["left"] + x0, mon["top"] + y0, x1 - x0, y1 - y0))
        return out


# --------------------------------------------------------------------------
# Audio (mic + device loopback, auto balance)
# --------------------------------------------------------------------------
SR, BLK = 48000, 1024


class AudioService(threading.Thread):
    """Long-lived thread: imports soundcard (COM) and lists devices."""

    def __init__(self):
        super().__init__(daemon=True)
        self.ready = threading.Event()
        self.refresh_req = threading.Event()
        self.sc = None
        self.error = ""
        self.mics, self.speakers = [], []
        self.default_mic = self.default_spk = ""

    def enumerate(self):
        sc = self.sc
        self.mics = [(m.name, str(m.id)) for m in sc.all_microphones(include_loopback=False)]
        self.speakers = [(s.name, str(s.id)) for s in sc.all_speakers()]
        try:
            self.default_mic = str(sc.default_microphone().id)
        except Exception:
            self.default_mic = ""
        try:
            self.default_spk = str(sc.default_speaker().id)
        except Exception:
            self.default_spk = ""

    def run(self):
        try:
            import soundcard as sc
            self.sc = sc
            self.enumerate()
        except Exception as e:
            self.error = str(e)
        self.ready.set()
        while True:
            if self.refresh_req.wait(1.0):
                self.refresh_req.clear()
                try:
                    if self.sc:
                        self.enumerate()
                except Exception:
                    pass


class Buf:
    def __init__(self):
        self.q, self.n, self.lock = deque(), 0, threading.Lock()

    def clear(self):
        with self.lock:
            self.q.clear()
            self.n = 0

    def push(self, a):
        with self.lock:
            self.q.append(a)
            self.n += len(a)
            while self.n > SR and len(self.q) > 1:   # never keep more than ~1s
                self.n -= len(self.q.popleft())

    def pull(self, k):
        parts, got = [], 0
        with self.lock:
            while got < k and self.q:
                a = self.q.popleft()
                self.n -= len(a)
                if got + len(a) > k:
                    cut = k - got
                    parts.append(a[:cut])
                    rest = a[cut:]
                    self.q.appendleft(rest)
                    self.n += len(rest)
                    got = k
                else:
                    parts.append(a)
                    got += len(a)
        if not parts:
            return np.zeros((k, 2), np.float32)
        out = np.concatenate(parts)
        if len(out) < k:
            out = np.concatenate([out, np.zeros((k - len(out), 2), np.float32)])
        return out


def to_stereo(d):
    if d.ndim == 1:
        d = d[:, None]
    if d.shape[1] == 1:
        d = np.repeat(d, 2, axis=1)
    return np.ascontiguousarray(d[:, :2], dtype=np.float32)


class AudioMixer:
    def __init__(self, st, svc, wav_path):
        self.st, self.svc, self.wav_path = st, svc, wav_path
        self.running = False
        self.errors = []
        self.use_mic = self.use_sys = False
        self.mic_buf, self.sys_buf = Buf(), Buf()
        self.mix_th = None

    def _capture(self, kind, dev_id, buf, ready):
        sc = self.svc.sc
        try:
            if kind == "mic":
                dev = sc.get_microphone(dev_id) if dev_id else sc.default_microphone()
            else:
                lid = dev_id or str(sc.default_speaker().id)
                dev = sc.get_microphone(lid, include_loopback=True)
            with dev.recorder(samplerate=SR) as rec:
                ready.set()
                while self.running:
                    buf.push(to_stereo(rec.record(numframes=BLK)))
        except Exception as e:
            self.errors.append(f"{kind}: {e}")
        finally:
            ready.set()

    def start(self):
        st = self.st
        self.running = True
        events = []
        for kind, on, did, buf in (("mic", st.rec_mic, st.mic_id, self.mic_buf),
                                   ("sys", st.rec_sys, st.sys_id, self.sys_buf)):
            if not on:
                continue
            ev = threading.Event()
            events.append(ev)
            threading.Thread(target=self._capture, args=(kind, did, buf, ev), daemon=True).start()
        for ev in events:
            ev.wait(4.0)
        self.use_mic = st.rec_mic and not any(e.startswith("mic") for e in self.errors)
        self.use_sys = st.rec_sys and not any(e.startswith("sys") for e in self.errors)
        if self.use_mic or self.use_sys:
            self.mic_buf.clear()
            self.sys_buf.clear()
            self.mix_th = threading.Thread(target=self._mix, daemon=True)
            self.mix_th.start()
        return self.errors

    def _mix(self):
        st = self.st
        wf = wave.open(self.wav_path, "wb")
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        t0, written, gain, hold = time.perf_counter(), 0, 1.0, 0
        silence = np.zeros((BLK, 2), np.float32)
        try:
            while self.running:
                need = int((time.perf_counter() - t0) * SR) - written
                if need < BLK:
                    time.sleep(0.004)
                    continue
                for _ in range(need // BLK):
                    mic = self.mic_buf.pull(BLK) if self.use_mic else silence
                    dev = self.sys_buf.pull(BLK) if self.use_sys else silence
                    if st.auto_duck and self.use_mic and self.use_sys:
                        rms = float(np.sqrt(np.mean(mic * mic)))
                        if rms > 10 ** (st.duck_thr / 20):
                            hold = 20                      # ~0.45 s hold after speech
                        elif hold > 0:
                            hold -= 1
                        target = st.duck_level if hold > 0 else 1.0
                        gain += (target - gain) * (0.4 if target < gain else 0.04)
                    else:
                        gain = 1.0
                    out = np.clip(mic * st.mic_vol + dev * st.sys_vol * gain, -1.0, 1.0)
                    wf.writeframes((out * 32767).astype("<i2").tobytes())
                    written += BLK
        finally:
            wf.close()

    def stop(self):
        self.running = False
        if self.mix_th:
            self.mix_th.join(3.0)
            return self.wav_path
        return None


# --------------------------------------------------------------------------
# Recorder thread
# --------------------------------------------------------------------------
class Recorder(QThread):
    preview = pyqtSignal(QImage)
    status = pyqtSignal(str)
    done = pyqtSignal(str)

    def __init__(self, st, shared):
        super().__init__()
        self.st, self.shared = st, shared
        self._stop = False

    def stop(self):
        self._stop = True

    def compose(self, img, sx, sy, mx, my, sc):
        st = self.st
        lx, ly = mx - sx, my - sy
        for r in list(st.blur_rects):
            blur_region(img, r, sx, sy)
        for r in list(self.shared.auto_rects):
            blur_region(img, r, sx, sy, pad=8)
        if st.spotlight:
            apply_spotlight(img, lx, ly, int(160 * sc))
        if st.highlight:
            pressed = self.shared.down
            blend_circle(img, lx, ly, int((22 if pressed else 30) * sc),
                         bgr(st.highlight_color), 0.55 if pressed else 0.35)
        now = time.time()
        self.shared.clicks = [c for c in self.shared.clicks if now - c[2] < CLICK_DURATION]
        for (cx, cy, t, seed) in list(self.shared.clicks):
            draw_effect(img, st.effect, cx - sx, cy - sy, (now - t) / CLICK_DURATION,
                        bgr(st.effect_color), sc, seed)
        if st.click_trail:
            col = bgr(st.effect_color)
            pts = [(int(c["x"] - sx), int(c["y"] - sy), c["n"])
                   for c in self.shared.click_log[-6:] if now - c["t"] < 4.0]
            for i in range(1, len(pts)):
                cv2.line(img, pts[i - 1][:2], pts[i][:2], col, max(2, int(3 * sc)), cv2.LINE_AA)
            for (x, y, nn) in pts:
                cv2.circle(img, (x, y), max(6, int(11 * sc)), col, -1, cv2.LINE_AA)
                cv2.putText(img, str(nn), (x - int(5 * sc), y + int(5 * sc)), cv2.FONT_HERSHEY_SIMPLEX,
                            0.5 * sc, (255, 255, 255), max(1, int(sc)), cv2.LINE_AA)
        if st.draw_cursor:
            draw_cursor_arrow(img, lx, ly, sc)
        return img

    def run(self):
        st = self.st
        os.makedirs(st.out_dir, exist_ok=True)
        tw, th = TEMPLATES[st.template]
        out_w, out_h = int(tw * st.out_scale) // 2 * 2, int(th * st.out_scale) // 2 * 2
        fps = st.fps
        path = os.path.join(st.out_dir, time.strftime("rec_%Y%m%d_%H%M%S.mp4"))
        writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (out_w, out_h))
        if not writer.isOpened():
            self.status.emit("Cannot open video writer")
            self.done.emit("")
            return
        with mss.mss() as sct:
            mon = sct.monitors[1]
            sw, sh, ox, oy = mon["width"], mon["height"], mon["left"], mon["top"]
            cw, ch = crop_geometry(out_w / out_h, sw, sh, st.zoom)
            sc = max(0.3, (cw / out_w) * st.effect_size)
            pw = int(360 * out_w / out_h) // 2 * 2
            interp = cv2.INTER_AREA if out_w < cw else cv2.INTER_LINEAR

            mx, my = cursor_pos()
            ax, ay = anchor_of(st)
            cam_x = min(max(mx - ox - ax * cw, 0), sw - cw)
            cam_y = min(max(my - oy - ay * ch, 0), sh - ch)
            audio, rec_msg = None, "● Recording..."
            if (st.rec_mic or st.rec_sys) and AUDIO is not None and AUDIO.sc:
                audio = AudioMixer(st, AUDIO, path[:-4] + ".wav")
                errs = audio.start()
                if errs:
                    rec_msg += "  (audio: " + "; ".join(errs) + ")"
            t0, written, n = time.perf_counter(), 0, 0
            self.shared.rec_t0, self.shared.rec_name = time.time(), os.path.basename(path)
            self.shared.click_n = 0
            self.shared.recording = True
            self.status.emit(rec_msg)
            while not self._stop:
                due = int((time.perf_counter() - t0) * fps) + 1 - written
                if due <= 0:
                    time.sleep(0.001)
                    continue
                mx, my = cursor_pos()
                if st.follow:
                    ax, ay = anchor_of(st)
                    tx, ty = mx - ox - ax * cw, my - oy - ay * ch
                    k = st.smooth
                else:
                    tx, ty = st.fixed_cx - ox - cw / 2, st.fixed_cy - oy - ch / 2
                    k = 1.0
                tx, ty = min(max(tx, 0), sw - cw), min(max(ty, 0), sh - ch)
                cam_x += (tx - cam_x) * k
                cam_y += (ty - cam_y) * k
                ix, iy = int(round(cam_x)), int(round(cam_y))
                region = {"left": ox + ix, "top": oy + iy, "width": cw, "height": ch}
                img = np.ascontiguousarray(np.asarray(sct.grab(region))[:, :, :3])
                frame = self.compose(img, ox + ix, oy + iy, mx, my, sc)
                if (cw, ch) != (out_w, out_h):
                    frame = cv2.resize(frame, (out_w, out_h), interpolation=interp)
                for _ in range(min(due, 5)):
                    writer.write(frame)
                written += due
                n += 1
                if n % 5 == 0:
                    pv = cv2.cvtColor(cv2.resize(frame, (pw, 360)), cv2.COLOR_BGR2RGB)
                    self.preview.emit(QImage(pv.data, pw, 360, 3 * pw, QImage.Format_RGB888).copy())
        self.shared.recording = False
        writer.release()
        wav = audio.stop() if audio else None
        self.status.emit("Saving...")
        self.finalize(path, wav)
        self.done.emit(path)

    def finalize(self, path, wav=None):
        ff = find_ffmpeg()
        have_audio = bool(wav) and os.path.isfile(wav)
        if not ff:
            return
        tmp = path[:-4] + "_h264.mp4"
        cmd = [ff, "-y", "-loglevel", "error", "-i", path]
        if have_audio:
            cmd += ["-i", wav]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(self.st.crf),
                "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        if have_audio:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
        cmd.append(tmp)
        try:
            r = subprocess.run(cmd, creationflags=0x08000000)
            if r.returncode == 0:
                os.replace(tmp, path)
                if have_audio:
                    os.remove(wav)
        except Exception:
            pass


# --------------------------------------------------------------------------
# Screenshot with background
# --------------------------------------------------------------------------
PATTERNS = ["Dots", "Grid", "Stripes", "Waves", "Mesh Glow", "Noise"]
LAST = {"raw": None}      # last captured (unstyled) screenshot, used for live style preview


def lin_gradient(size, c1, c2, angle):
    w, h = size
    a = math.radians(angle)
    dx, dy = math.cos(a), math.sin(a)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    proj = (xs - w / 2) * dx + (ys - h / 2) * dy
    lim = abs(w / 2 * dx) + abs(h / 2 * dy) + 1e-6
    t = np.clip((proj / lim + 1) / 2, 0, 1)[..., None]
    return np.array(c1, np.float32) * (1 - t) + np.array(c2, np.float32) * t


def make_background(size, st):
    w, h = size
    name = st.bg
    c1, c2 = tuple(st.bg_c1), tuple(st.bg_c2)
    if name == "Solid color":
        return Image.new("RGB", size, c1)
    if name == "Custom image":
        if not os.path.isfile(st.bg_image):
            return Image.new("RGB", size, (40, 40, 40))
        src = Image.open(st.bg_image).convert("RGB")
        if st.bg_img_mode.startswith("Fit"):
            out = ImageOps.fit(src, size).filter(ImageFilter.GaussianBlur(40))
            fg = ImageOps.contain(src, size)
            out.paste(fg, ((w - fg.width) // 2, (h - fg.height) // 2))
        else:
            out = ImageOps.fit(src, size)
        if st.bg_blur > 0:
            out = out.filter(ImageFilter.GaussianBlur(st.bg_blur))
        if st.bg_dim > 0:
            out = Image.blend(out, Image.new("RGB", size, (0, 0, 0)), st.bg_dim / 100)
        return out
    if name in GRADIENTS:
        g1, g2 = GRADIENTS[name]
        return Image.fromarray(lin_gradient(size, g1, g2, st.bg_angle).astype(np.uint8))
    if name == "Custom gradient":
        return Image.fromarray(lin_gradient(size, c1, c2, st.bg_angle).astype(np.uint8))
    if name == "Noise":
        arr = lin_gradient(size, c1, c2, st.bg_angle)
        arr += np.random.default_rng(1).normal(0, 9, (h, w, 1)).astype(np.float32)
        return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    if name == "Mesh Glow":
        arr = lin_gradient(size, c1, c1, 0)
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        mix = tuple((np.array(c1) + np.array(c2)) // 2)
        blobs = [(0.15, 0.2, c2, 0.5), (0.85, 0.25, mix, 0.45), (0.3, 0.85, mix, 0.5), (0.9, 0.9, c2, 0.4)]
        for bx, by, col, sg in blobs:
            sigma = sg * max(w, h) * 0.6
            m = np.exp(-(((xx - bx * w) ** 2 + (yy - by * h) ** 2) / (2 * sigma ** 2)))[..., None] * 0.85
            arr = arr * (1 - m) + np.array(col, np.float32) * m
        return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    # line / dot patterns: solid color 1 + accent color 2
    im = Image.new("RGBA", size, c1 + (255,))
    ov = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    col = c2 + (110,)
    step = max(28, w // 28)
    if name == "Dots":
        r = step // 9 + 1
        for y in range(step // 2, h, step):
            for x in range(step // 2, w, step):
                d.ellipse([x - r, y - r, x + r, y + r], fill=col)
    elif name == "Grid":
        for x in range(0, w, step):
            d.line([(x, 0), (x, h)], fill=col, width=2)
        for y in range(0, h, step):
            d.line([(0, y), (w, y)], fill=col, width=2)
    elif name == "Stripes":
        for k in range(-h, w, step):
            d.line([(k, 0), (k + h, h)], fill=col, width=max(2, step // 6))
    elif name == "Waves":
        for i, y0 in enumerate(range(0, h + step, step)):
            pts = [(x, y0 + math.sin(x / (step * 1.5) + i) * step * 0.4) for x in range(0, w + 8, 8)]
            d.line(pts, fill=col, width=3)
    return Image.alpha_composite(im, ov).convert("RGB")


def mock_image():
    im = Image.new("RGB", (960, 600), (245, 246, 250))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 960, 44], fill=(225, 228, 238))
    for i, c in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
        d.ellipse([16 + i * 26, 14, 32 + i * 26, 30], fill=c)
    d.rectangle([40, 90, 420, 130], fill=(205, 210, 228))
    for k in range(6):
        d.rectangle([40, 170 + k * 56, 900 - (k % 3) * 120, 200 + k * 56], fill=(228, 231, 242))
    d.rectangle([40, 520, 220, 566], fill=(110, 140, 255))
    return im


def style_screenshot(im, st):
    pad = st.padding
    if st.fit_template:
        cvw, cvh = TEMPLATES[st.template]
        scale = min((cvw - 2 * pad) / im.width, (cvh - 2 * pad) / im.height, 2.5)
        scale = max(scale, 0.05)
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.LANCZOS)
        canvas = (cvw, cvh)
    else:
        canvas = (im.width + 2 * pad, im.height + 2 * pad)
    bg = make_background(canvas, st).convert("RGBA")
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, im.width - 1, im.height - 1], st.radius, fill=255)
    pos = ((canvas[0] - im.width) // 2, (canvas[1] - im.height) // 2)
    if st.shadow:
        sm = Image.new("L", canvas, 0)
        sm.paste(mask, (pos[0], pos[1] + 14))
        sm = sm.filter(ImageFilter.GaussianBlur(28)).point(lambda v: int(v * 0.55))
        bg.paste((0, 0, 0, 255), (0, 0), sm)
    bg.paste(im.convert("RGBA"), pos, mask)
    return bg.convert("RGB")


def take_screenshot(st, shared, rect=None):
    with mss.mss() as sct:
        mon = sct.monitors[1]
        full = np.ascontiguousarray(np.asarray(sct.grab(mon))[:, :, :3])
    ox, oy = mon["left"], mon["top"]
    for r in list(st.blur_rects):
        blur_region(full, r, ox, oy)
    for r in list(shared.auto_rects):
        blur_region(full, r, ox, oy, pad=8)
    H, W = full.shape[:2]
    if st.shot_mode == "Select area" and rect is not None:
        x0, y0 = max(0, rect.x() - ox), max(0, rect.y() - oy)
        full = full[y0:min(H, y0 + rect.height()), x0:min(W, x0 + rect.width())]
    elif st.shot_mode == "Current crop area":
        tw, th = TEMPLATES[st.template]
        cw, ch = crop_geometry(tw / th, W, H, st.zoom)
        mx, my = cursor_pos()
        ax, ay = anchor_of(st)
        x0 = int(min(max(mx - ox - ax * cw, 0), W - cw))
        y0 = int(min(max(my - oy - ay * ch, 0), H - ch))
        full = full[y0:y0 + ch, x0:x0 + cw]
    im = Image.fromarray(cv2.cvtColor(np.ascontiguousarray(full), cv2.COLOR_BGR2RGB))
    LAST["raw"] = im.copy()
    out = style_screenshot(im, st)
    os.makedirs(st.out_dir, exist_ok=True)
    path = os.path.join(st.out_dir, time.strftime("shot_%Y%m%d_%H%M%S.png"))
    out.save(path)
    return path


# --------------------------------------------------------------------------
# UI
# --------------------------------------------------------------------------
class RegionSelector(QWidget):
    """Full-screen selector drawn over a frozen screenshot (no translucent window = no black screen)."""
    selected = pyqtSignal(QRect)
    cancelled = pyqtSignal()

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setCursor(Qt.CrossCursor)
        self.p0 = self.p1 = None
        self.bg = QPixmap()

    def begin(self):
        scr = QApplication.primaryScreen()
        self.bg = scr.grabWindow(0)
        self.setGeometry(scr.geometry())
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def paintEvent(self, _):
        p = QPainter(self)
        if not self.bg.isNull():
            p.drawPixmap(self.rect(), self.bg)
        p.fillRect(self.rect(), QColor(0, 0, 0, 120))
        if self.p0 is not None and self.p1 is not None:
            r = QRect(self.p0, self.p1).normalized()
            if not self.bg.isNull():
                kx, ky = self.bg.width() / max(1, self.width()), self.bg.height() / max(1, self.height())
                src = QRect(int(r.x() * kx), int(r.y() * ky), int(r.width() * kx), int(r.height() * ky))
                p.drawPixmap(r, self.bg, src)
            p.setPen(QPen(QColor(255, 60, 60), 2))
            p.drawRect(r)
            p.setPen(QColor(255, 255, 255))
            p.drawText(r.x() + 2, max(14, r.y() - 6), f"{r.width()} x {r.height()}")

    def mousePressEvent(self, e):
        self.p0 = self.p1 = e.pos()
        self.update()

    def mouseMoveEvent(self, e):
        if self.p0 is not None:
            self.p1 = e.pos()
            self.update()

    def mouseReleaseEvent(self, e):
        if self.p0 is None:
            return
        r = QRect(self.p0, e.pos()).normalized()
        self.close()
        if r.width() > 8 and r.height() > 8:
            self.selected.emit(r.translated(self.geometry().topLeft()))
        else:
            self.cancelled.emit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
            self.cancelled.emit()


def make_slider(lo, hi, val, cb, suffix=""):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    s = QSlider(Qt.Horizontal)
    s.setRange(lo, hi)
    s.setValue(val)
    lab = QLabel(f"{val}{suffix}")
    lab.setMinimumWidth(48)

    def changed(v):
        lab.setText(f"{v}{suffix}")
        cb(v)
    s.valueChanged.connect(changed)
    lay.addWidget(s)
    lay.addWidget(lab)
    return w


def make_check(text, val, cb):
    c = QCheckBox(text)
    c.setChecked(val)
    c.toggled.connect(cb)
    return c


def make_combo(items, cur, cb):
    c = QComboBox()
    c.addItems(items)
    c.setCurrentText(cur)
    c.currentTextChanged.connect(cb)
    return c


class MainWindow(QWidget):
    sig_toggle = pyqtSignal()
    sig_shot = pyqtSignal()
    sig_update = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Screen Studio v{APP_VERSION}  -  Pixel Forge Studio")
        self.st, self.shared = Settings(), Shared()
        self.rec = None
        self.session_files = []
        self._sel = None
        self._starting = False
        os.makedirs(self.st.out_dir, exist_ok=True)

        self.detector = Detector(self.st, self.shared)
        self.detector.start()
        self.mouse_l = mouse.Listener(on_click=self.on_click)
        self.mouse_l.start()
        self.key_l = keyboard.Listener(on_press=self.on_key)
        self.key_l.start()
        self.sig_toggle.connect(self.toggle)
        self.sig_shot.connect(self.shot)
        self.sig_update.connect(self.on_update)

        self.tray = QSystemTrayIcon(QIcon(resource_path("assets/logo.png")), self)
        self.tray_menu = QMenu()
        self.tray_menu.addAction("Show window", self.restore_window)
        self.tray_menu.addAction("Start / Stop recording (F9)", self.toggle)
        self.tray_menu.addAction("Screenshot (F10)", self.shot)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction("Quit", self.quit_app)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.setToolTip("Screen Studio")
        self.tray.activated.connect(self.on_tray)
        self.tray.show()

        tabs = QTabWidget()
        tabs.addTab(self.tab_record(), "Record")
        tabs.addTab(self.tab_effects(), "Effects")
        tabs.addTab(self.tab_audio(), "Audio")
        tabs.addTab(self.tab_privacy(), "Blur / Privacy")
        tabs.addTab(self.tab_shot(), "Screenshot")
        tabs.addTab(self.tab_about(), "About")
        tabs.setFixedWidth(470)

        self.preview = QLabel("Preview (during recording)")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(300, 380)
        self.preview.setStyleSheet("background:#111;border-radius:8px;color:#888")
        self.btn = QPushButton("● Start Recording (F9)")
        self.btn.setMinimumHeight(44)
        self.btn.clicked.connect(self.toggle)
        self.status = QLabel("Ready  |  F9 record  |  F10 screenshot")
        self.status.setWordWrap(True)
        right = QVBoxLayout()
        right.addWidget(self.preview, 1)
        right.addWidget(self.btn)
        exp = QPushButton("📄 Export paths & device info (.txt)")
        exp.clicked.connect(lambda: self.export_info())
        right.addWidget(exp)
        right.addWidget(make_check("Auto-save info .txt beside each recording", self.st.auto_info,
                                   lambda v: setattr(self.st, "auto_info", v)))
        right.addWidget(self.status)
        root = QHBoxLayout(self)
        root.addWidget(tabs)
        root.addLayout(right, 1)
        self.resize(900, 640)

    # ---- tabs ----
    def tab_record(self):
        st, w = self.st, QWidget()
        f = QFormLayout(w)
        f.addRow("Template", make_combo(list(TEMPLATES), st.template, lambda v: setattr(st, "template", v)))
        f.addRow("Zoom", make_slider(100, 300, 150, lambda v: setattr(st, "zoom", v / 100), "%"))
        self.follow_cb = make_check("Follow mouse automatically", st.follow, lambda v: setattr(st, "follow", v))
        f.addRow(self.follow_cb)
        f.addRow("Mouse alignment", make_combo(list(ANCHORS) + ["Manual"], st.align, lambda v: setattr(st, "align", v)))
        f.addRow("Manual X", make_slider(5, 95, 50, lambda v: setattr(st, "manual_ax", v / 100), "%"))
        f.addRow("Manual Y", make_slider(5, 95, 50, lambda v: setattr(st, "manual_ay", v / 100), "%"))
        f.addRow("Follow speed", make_slider(2, 100, 15, lambda v: setattr(st, "smooth", v / 100), "%"))
        b = QPushButton("Select fixed screen area (no follow)")
        b.clicked.connect(lambda: self.pick_area(self.set_fixed))
        f.addRow(b)
        fps = QSpinBox()
        fps.setRange(10, 60)
        fps.setValue(st.fps)
        fps.valueChanged.connect(lambda v: setattr(st, "fps", v))
        f.addRow("FPS", fps)
        scales = {"100% (full)": 1.0, "75%": 0.75, "50%": 0.5}
        f.addRow("Resolution", make_combo(list(scales), "100% (full)",
                                          lambda v: setattr(st, "out_scale", scales[v])))
        f.addRow("Quality (CRF, low=better)", make_slider(18, 32, 23, lambda v: setattr(st, "crf", v)))
        d = QPushButton("Output folder...")
        d.clicked.connect(self.choose_dir)
        f.addRow(d)
        f.addRow(make_check("Hide window while recording / screenshots (recommended)", st.minimize, lambda v: setattr(st, "minimize", v)))
        return w

    def tab_effects(self):
        st, w = self.st, QWidget()
        f = QFormLayout(w)
        f.addRow("Click effect", make_combo(EFFECTS, st.effect, lambda v: setattr(st, "effect", v)))
        f.addRow("Effect color", self.color_btn("effect_color"))
        f.addRow("Effect size", make_slider(50, 250, 100, lambda v: setattr(st, "effect_size", v / 100), "%"))
        f.addRow(make_check("Draw cursor", st.draw_cursor, lambda v: setattr(st, "draw_cursor", v)))
        f.addRow(make_check("Highlight cursor", st.highlight, lambda v: setattr(st, "highlight", v)))
        f.addRow("Highlight color", self.color_btn("highlight_color"))
        f.addRow(make_check("Spotlight (dim everything else)", st.spotlight, lambda v: setattr(st, "spotlight", v)))
        f.addRow(make_check("Show click path (numbered trail of recent clicks)", st.click_trail,
                            lambda v: setattr(st, "click_trail", v)))
        return w

    def tab_privacy(self):
        st, w = self.st, QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(make_check("Auto-blur password / username / account fields", st.auto_blur,
                                 lambda v: setattr(st, "auto_blur", v)))
        lay.addWidget(make_check("OCR blur: emails, card & account numbers (needs Tesseract)", st.ocr_blur,
                                 lambda v: setattr(st, "ocr_blur", v)))
        add = QPushButton("+ Select area to blur")
        add.clicked.connect(lambda: self.pick_area(self.add_blur))
        self.blur_list = QListWidget()
        rm = QPushButton("Remove selected")
        rm.clicked.connect(self.remove_blur)
        clr = QPushButton("Clear all")
        clr.clicked.connect(self.clear_blur)
        lay.addWidget(add)
        lay.addWidget(self.blur_list)
        row = QHBoxLayout()
        row.addWidget(rm)
        row.addWidget(clr)
        lay.addLayout(row)
        return w

    def tab_audio(self):
        st, w = self.st, QWidget()
        f = QFormLayout(w)
        if AUDIO is None or not AUDIO.sc:
            msg = QLabel("Audio unavailable.\nInstall:  pip install soundcard\n" + (AUDIO.error if AUDIO else ""))
            msg.setWordWrap(True)
            f.addRow(msg)
            return w
        self.mic_combo, self.spk_combo = QComboBox(), QComboBox()
        f.addRow(make_check("Record microphone", st.rec_mic, lambda v: setattr(st, "rec_mic", v)))
        f.addRow("Microphone", self.mic_combo)
        f.addRow(make_check("Record device (system) audio", st.rec_sys, lambda v: setattr(st, "rec_sys", v)))
        f.addRow("Device output", self.spk_combo)
        self.fill_devices()
        self.mic_combo.currentIndexChanged.connect(
            lambda _: setattr(st, "mic_id", self.mic_combo.currentData() or ""))
        self.spk_combo.currentIndexChanged.connect(
            lambda _: setattr(st, "sys_id", self.spk_combo.currentData() or ""))
        f.addRow("Mic volume", make_slider(0, 200, 100, lambda v: setattr(st, "mic_vol", v / 100), "%"))
        f.addRow("Device volume", make_slider(0, 200, 100, lambda v: setattr(st, "sys_vol", v / 100), "%"))
        f.addRow(make_check("Auto balance: lower device audio while I speak", st.auto_duck,
                            lambda v: setattr(st, "auto_duck", v)))
        f.addRow("Device level while speaking",
                 make_slider(5, 80, 25, lambda v: setattr(st, "duck_level", v / 100), "%"))
        f.addRow("Mic sensitivity (dB)", make_slider(-60, -20, -42, lambda v: setattr(st, "duck_thr", float(v))))
        rb = QPushButton("Refresh devices")
        rb.clicked.connect(self.refresh_devices)
        f.addRow(rb)
        hint = QLabel("Volume & balance sliders can be changed live while recording.")
        hint.setWordWrap(True)
        f.addRow(hint)
        return w

    def fill_devices(self):
        for combo, items, default, attr in (
                (self.mic_combo, AUDIO.mics, AUDIO.default_mic, "mic_id"),
                (self.spk_combo, AUDIO.speakers, AUDIO.default_spk, "sys_id")):
            combo.blockSignals(True)
            combo.clear()
            for name, did in items:
                combo.addItem(name, did)
            i = combo.findData(default)
            if i >= 0:
                combo.setCurrentIndex(i)
            combo.blockSignals(False)
            setattr(self.st, attr, combo.currentData() or "")

    def refresh_devices(self):
        AUDIO.refresh_req.set()
        QTimer.singleShot(900, self.fill_devices)

    def sset(self, attr):
        def cb(v):
            setattr(self.st, attr, v)
            self.sched_preview()
        return cb

    def tab_shot(self):
        st, w = self.st, QWidget()
        f = QFormLayout(w)
        f.addRow("Capture", make_combo(["Select area", "Full screen", "Current crop area"], st.shot_mode,
                                       lambda v: setattr(st, "shot_mode", v)))
        f.addRow("Background", make_combo(
            list(GRADIENTS) + ["Custom gradient"] + PATTERNS + ["Solid color", "Custom image"],
            st.bg, self.sset("bg")))
        f.addRow("Color 1 / Solid", self.color_btn("bg_c1", self.sched_preview))
        f.addRow("Color 2 / Accent", self.color_btn("bg_c2", self.sched_preview))
        f.addRow("Gradient angle", make_slider(0, 360, st.bg_angle, self.sset("bg_angle"), "°"))
        self.img_combo = QComboBox()
        self.img_combo.currentIndexChanged.connect(self.pick_saved_image)
        f.addRow("My images", self.img_combo)
        bi = QPushButton("Add background image(s)...")
        bi.clicked.connect(self.choose_bg)
        f.addRow(bi)
        f.addRow("Image mode", make_combo(["Cover (fill)", "Fit + blurred fill"], st.bg_img_mode,
                                          self.sset("bg_img_mode")))
        f.addRow("Image blur", make_slider(0, 40, st.bg_blur, self.sset("bg_blur")))
        f.addRow("Image dim", make_slider(0, 80, st.bg_dim, self.sset("bg_dim"), "%"))
        f.addRow("Padding", make_slider(0, 300, st.padding, self.sset("padding"), "px"))
        f.addRow("Corner radius", make_slider(0, 80, st.radius, self.sset("radius"), "px"))
        f.addRow(make_check("Shadow", st.shadow, self.sset("shadow")))
        f.addRow(make_check("Fit into selected template size (Record tab)", st.fit_template,
                            self.sset("fit_template")))
        b = QPushButton("📸 Select area & take screenshot (F10)")
        b.setMinimumHeight(38)
        b.clicked.connect(self.shot)
        f.addRow(b)
        return w

    def tab_about(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        pm = QPixmap(resource_path("assets/logo.png"))
        if not pm.isNull():
            logo = QLabel()
            logo.setPixmap(pm.scaled(84, 84, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            lay.addWidget(logo)
        lab = QLabel(
            "<h2>Pixel Forge Studio</h2>"
            "<p><b>Prabhath Kelum</b><br>CEO &amp; Lead Developer &bull; Sri Lanka</p>"
            "<p>Software, web apps, web development and UI/UX design.</p>"
            "<p>"
            "&#127760; <a href='https://pixelforgestudioprabhath.netlify.app'>pixelforgestudioprabhath.netlify.app</a><br>"
            "&#128231; <a href='mailto:prabhathkelum55@gmail.com'>prabhathkelum55@gmail.com</a><br>"
            "&#128222; <a href='https://wa.me/94714056318'>WhatsApp +94 71 405 6318</a><br>"
            "&#128187; <a href='https://github.com/Prabhath528'>GitHub: Prabhath528</a><br>"
            "&#128188; <a href='https://www.linkedin.com/in/prabhath-kelum-1841132a6'>LinkedIn: Prabhath Kelum</a><br>"
            "&#128247; <a href='https://www.instagram.com/prabh_athkelum'>Instagram: @prabh_athkelum</a><br>"
            "&#127916; <a href='https://www.tiktok.com/@pixelforgestudo'>TikTok: Pixel Forge Studio</a><br>"
            "&#128214; <a href='https://pixelforgestudioprabhath.netlify.app/blog'>Blog &amp; Articles</a>"
            "</p>"
            "<p style='color:#999'>Screen Studio &mdash; &copy; Prabhath Kelum</p>")
        lab.setTextFormat(Qt.RichText)
        lab.setOpenExternalLinks(True)
        lab.setWordWrap(True)
        lab.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        lay.addWidget(lab)
        lay.addWidget(QLabel(f"Version {APP_VERSION}"))
        ub = QPushButton("Check for updates")
        ub.clicked.connect(lambda: self.check_updates(True))
        lay.addWidget(ub)
        lay.addWidget(make_check("Check for updates on startup", self.st.auto_update,
                                 lambda v: setattr(self.st, "auto_update", v)))
        lay.addStretch(1)
        return w

    def check_updates(self, manual=False):
        if manual:
            self.status.setText("Checking for updates...")

        def work():
            try:
                info = fetch_update_info()
                info["ok"] = True
            except Exception as e:
                info = {"ok": False, "error": str(e)}
            info["manual"] = manual
            self.sig_update.emit(info)
        threading.Thread(target=work, daemon=True).start()

    def on_update(self, info):
        manual = info.get("manual", False)
        if not info.get("ok"):
            if manual:
                self.status.setText("Update check failed")
                QMessageBox.information(self, "Update check",
                                        "Could not reach the update server.\n" + info.get("error", ""))
            return
        newer = parse_ver(info["version"]) > parse_ver(APP_VERSION)
        if newer and (manual or not self.recording_active()):
            box = QMessageBox(self)
            box.setWindowTitle("Update available")
            box.setIcon(QMessageBox.Information)
            box.setText(f"A new version {info['version']} is available.\nYou are using v{APP_VERSION}.")
            if info.get("notes"):
                box.setInformativeText(str(info["notes"])[:700])
            dl = box.addButton("Download", QMessageBox.AcceptRole)
            box.addButton("Later", QMessageBox.RejectRole)
            box.exec_()
            if box.clickedButton() is dl:
                QDesktopServices.openUrl(QUrl(info.get("url") or DEV_SITE))
            self.status.setText(f"Update available: {info['version']}")
        elif manual:
            self.status.setText("You are up to date")
            QMessageBox.information(self, "Update check", f"You are using the latest version (v{APP_VERSION}).")

    def sched_preview(self):
        if not hasattr(self, "_pv_timer"):
            self._pv_timer = QTimer(self)
            self._pv_timer.setSingleShot(True)
            self._pv_timer.timeout.connect(self.render_style_preview)
        self._pv_timer.start(250)

    def render_style_preview(self):
        if self.rec and self.rec.isRunning():
            return
        try:
            raw = LAST["raw"] or mock_image()
            out = style_screenshot(raw.copy(), self.st).convert("RGB")
            qi = QImage(out.tobytes("raw", "RGB"), out.width, out.height, 3 * out.width,
                        QImage.Format_RGB888).copy()
            self.preview.setPixmap(QPixmap.fromImage(qi).scaled(
                self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        except Exception as e:
            self.status.setText(f"Preview error: {e}")

    def pick_saved_image(self, i):
        p = self.img_combo.itemData(i)
        if p:
            self.st.bg_image = p
            self.st.bg = "Custom image"
            self.sched_preview()

    # ---- helpers ----
    def color_btn(self, attr, after=None):
        b = QPushButton()
        b.setFixedHeight(26)

        def paint():
            c = getattr(self.st, attr)
            b.setStyleSheet(f"background: rgb({c[0]},{c[1]},{c[2]}); border:1px solid #888;")

        def pick():
            c = getattr(self.st, attr)
            col = QColorDialog.getColor(QColor(*c), self)
            if col.isValid():
                setattr(self.st, attr, (col.red(), col.green(), col.blue()))
                paint()
                if after:
                    after()
        b.clicked.connect(pick)
        paint()
        return b

    def recording_active(self):
        return bool(self.rec and self.rec.isRunning())

    def restore_window(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def restore_if_idle(self):
        if self.recording_active() and self.st.minimize:
            return          # keep the window out of the video
        self.restore_window()

    def hide_to_tray(self, msg):
        if self.tray.isVisible():
            self.hide()
            self.tray.showMessage("Screen Studio", msg, QSystemTrayIcon.Information, 2500)
        else:
            self.showMinimized()

    def pick_area(self, cb, restore=True):
        self.hide()
        sel = RegionSelector()
        self._sel = sel

        def done(r):
            if restore:
                self.restore_if_idle()
            cb(r)
        sel.selected.connect(done)
        sel.cancelled.connect(self.restore_if_idle)
        QTimer.singleShot(250, sel.begin)

    def set_fixed(self, r):
        self.st.fixed_cx, self.st.fixed_cy = r.center().x(), r.center().y()
        self.follow_cb.setChecked(False)
        self.status.setText(f"Fixed position set: {r.center().x()}, {r.center().y()}")

    def add_blur(self, r):
        rect = (r.x(), r.y(), r.width(), r.height())
        self.st.blur_rects.append(rect)
        self.blur_list.addItem(f"{rect[0]},{rect[1]}  {rect[2]}×{rect[3]}")

    def remove_blur(self):
        i = self.blur_list.currentRow()
        if i >= 0:
            self.blur_list.takeItem(i)
            self.st.blur_rects.pop(i)

    def clear_blur(self):
        self.blur_list.clear()
        self.st.blur_rects.clear()

    def choose_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Output folder", self.st.out_dir)
        if d:
            self.st.out_dir = d

    def choose_bg(self):
        ps, _ = QFileDialog.getOpenFileNames(self, "Background image(s)", "",
                                             "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        for p in ps:
            if p not in self.st.bg_images:
                self.st.bg_images.append(p)
                self.img_combo.addItem(os.path.basename(p), p)
        if ps:
            self.img_combo.setCurrentIndex(self.img_combo.findData(ps[-1]))
            self.pick_saved_image(self.img_combo.currentIndex())

    # ---- global input ----
    def on_click(self, x, y, button, pressed):
        if button == mouse.Button.left:
            self.shared.down = pressed
        if pressed:
            now = time.time()
            self.shared.clicks.append((x, y, now, random.randint(0, 10 ** 6)))
            sh = self.shared
            if sh.recording:
                sh.click_n += 1
                sh.click_log.append({"n": sh.click_n, "t": now, "rel": now - sh.rec_t0, "x": x, "y": y,
                                     "btn": button.name, "rec": sh.rec_name, "win": foreground_title()})
                del sh.click_log[:-5000]

    def on_key(self, key):
        if key == keyboard.Key.f9:
            self.sig_toggle.emit()
        elif key == keyboard.Key.f10:
            self.sig_shot.emit()

    # ---- actions ----
    def toggle(self):
        if self.recording_active():
            self.rec.stop()
            self.btn.setEnabled(False)
            return
        if self._starting:
            return
        self._starting = True
        self.btn.setText("■ Stop Recording (F9)")
        if self.st.minimize:
            self.hide_to_tray("Recording... press F9 or click the tray icon to stop")
            QTimer.singleShot(500, self.start_recording)
        else:
            self.start_recording()

    def start_recording(self):
        self._starting = False
        self.rec = Recorder(self.st, self.shared)
        self.rec.preview.connect(lambda im: self.preview.setPixmap(QPixmap.fromImage(im)))
        self.rec.status.connect(self.status.setText)
        self.rec.done.connect(self.rec_done)
        self.rec.start()
        self.tray.setToolTip("Screen Studio - recording (F9 to stop)")

    def on_tray(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            if self.recording_active():
                self.toggle()
            else:
                self.restore_window()

    def quit_app(self):
        self.close()

    def rec_done(self, path):
        self.btn.setEnabled(True)
        self.btn.setText("● Start Recording (F9)")
        msg = f"Saved: {path}" if path else "Recording failed"
        if path:
            self.session_files.append(path)
            wav = path[:-4] + ".wav"
            if os.path.isfile(wav):
                self.session_files.append(wav)
                msg += "  (ffmpeg not found: audio kept as separate .wav)"
            if self.st.auto_info:
                self.export_info(path[:-4] + "_info.txt")
        self.status.setText(msg)
        self.tray.setToolTip("Screen Studio")
        self.restore_window()

    def shot(self):
        if self.st.shot_mode == "Select area":
            self.pick_area(lambda r: QTimer.singleShot(250, lambda: self.finish_shot(r)), restore=False)
        else:
            if self.st.minimize:
                self.hide()
            QTimer.singleShot(350, lambda: self.finish_shot(None))

    def finish_shot(self, rect):
        self.do_shot(rect)
        self.restore_if_idle()

    def do_shot(self, rect):
        try:
            path = take_screenshot(self.st, self.shared, rect)
            self.session_files.append(path)
            self.status.setText(f"Screenshot saved: {path}")
            if not self.isVisible():
                self.tray.showMessage("Screenshot saved", path, QSystemTrayIcon.Information, 2500)
            pm = QPixmap(path).scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.preview.setPixmap(pm)
        except Exception as e:
            self.status.setText(f"Screenshot error: {e}")

    def export_info(self, path=None):
        st = self.st
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self, "Export info", os.path.join(st.out_dir, time.strftime("session_%Y%m%d_%H%M%S.txt")),
                "Text (*.txt)")
            if not path:
                return
        g = QApplication.primaryScreen().geometry()
        L = ["Screen Studio - session info", time.strftime("Generated: %Y-%m-%d %H:%M:%S"), "",
             "[Paths]",
             f"App script : {os.path.abspath(__file__)}",
             f"Python     : {sys.executable}",
             f"Output dir : {st.out_dir}",
             f"Home dir   : {os.path.expanduser('~')}",
             f"ffmpeg     : {find_ffmpeg() or 'not found'}",
             f"Tesseract  : {shutil.which('tesseract') or 'not found'}",
             "", "[System]",
             f"OS    : {platform.platform()}",
             f"Screen: {g.width()}x{g.height()}",
             "", "[Audio devices]"]
        if AUDIO is not None and AUDIO.sc:
            L += [f"Mic     : {n}  (id: {i})" for n, i in AUDIO.mics]
            L += [f"Speaker : {n}  (id: {i})" for n, i in AUDIO.speakers]
            L.append(f"Selected mic id: {st.mic_id} | device output id: {st.sys_id}")
        else:
            L.append("audio unavailable")
        L += ["", "[Files this session]"]
        for fp in self.session_files:
            try:
                size = f"{os.path.getsize(fp) / 1048576:.2f} MB"
            except OSError:
                size = "missing"
            L.append(f"{fp}  ({size})")
        if not self.session_files:
            L.append("(none yet)")
        L += ["", "[Click path log]  (n | time in recording | x,y | button | window | recording)"]
        for c in self.shared.click_log:
            L.append(f"#{c['n']}  {c['rel']:.2f}s  {c['x']},{c['y']}  {c['btn']}  \"{c['win']}\"  {c['rec']}")
        if not self.shared.click_log:
            L.append("(no clicks logged - clicks are logged only while recording)")
        L += ["", "[Settings]"] + [f"{k}: {v}" for k, v in asdict(st).items()]
        L += ["", "[Developer]", "Prabhath Kelum - CEO & Lead Developer, Pixel Forge Studio (Sri Lanka)",
              "Web: https://pixelforgestudioprabhath.netlify.app",
              "Email: prabhathkelum55@gmail.com | WhatsApp: +94 71 405 6318",
              "GitHub: https://github.com/Prabhath528"]
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(L) + "\n")
            self.status.setText(f"Info exported: {path}")
        except Exception as e:
            self.status.setText(f"Export failed: {e}")

    def closeEvent(self, e):
        if self.rec and self.rec.isRunning():
            self.rec.stop()
            self.rec.wait(5000)
        self.detector.stop_evt.set()
        self.mouse_l.stop()
        self.key_l.stop()
        self.tray.hide()
        super().closeEvent(e)
        QApplication.quit()


def dark_palette(app):
    app.setStyle("Fusion")
    p = QPalette()
    p.setColor(QPalette.Window, QColor(37, 37, 41))
    p.setColor(QPalette.WindowText, Qt.white)
    p.setColor(QPalette.Base, QColor(25, 25, 28))
    p.setColor(QPalette.AlternateBase, QColor(37, 37, 41))
    p.setColor(QPalette.Text, Qt.white)
    p.setColor(QPalette.Button, QColor(52, 52, 58))
    p.setColor(QPalette.ButtonText, Qt.white)
    p.setColor(QPalette.Highlight, QColor(90, 120, 255))
    p.setColor(QPalette.HighlightedText, Qt.white)
    app.setPalette(p)


if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_DisableHighDpiScaling)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    try:  # own taskbar identity + icon
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PixelForge.ScreenStudio")
    except Exception:
        pass
    app.setWindowIcon(QIcon(resource_path("assets/logo.png")))
    dark_palette(app)
    splash = QSplashScreen(splash_pixmap(0, "Starting..."), Qt.WindowStaysOnTopHint)
    splash.show()
    app.processEvents()

    def step(pct, text):
        splash.setPixmap(splash_pixmap(pct, text))
        app.processEvents()

    load_heavy(step)
    step(55, "Detecting audio devices...")
    AUDIO = AudioService()
    AUDIO.start()
    t_wait = time.time()
    while not AUDIO.ready.is_set() and time.time() - t_wait < 8:
        app.processEvents()
        time.sleep(0.03)
    step(75, "Checking ffmpeg / Tesseract...")
    find_ffmpeg()
    shutil.which("tesseract")
    step(90, "Starting interface...")
    win = MainWindow()
    step(100, "Ready")
    t_wait = time.time()
    while time.time() - t_wait < 0.35:
        app.processEvents()
        time.sleep(0.01)
    win.show()
    splash.finish(win)
    QTimer.singleShot(2500, lambda: win.st.auto_update and win.check_updates(False))
    sys.exit(app.exec_())
