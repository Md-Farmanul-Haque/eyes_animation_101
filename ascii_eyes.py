#!/usr/bin/env python3
"""ASCII Eyes (desktop): turn a close-up video or photo into living, coloured ASCII art.

    python ascii_eyes.py                      # opens a "drop a file here" window
    python ascii_eyes.py clip.mp4             # plays full screen (photos work too)
    python ascii_eyes.py --webcam             # live camera
    python ascii_eyes.py clip.mp4 --export reel.mp4 --size 1080x1920 --fill

Keys: Esc/Q quit, Space pause, C colour/mono, R replay, O open a file.
Frames are streamed one at a time; nothing is preloaded and nothing leaves your computer.
"""
import os
import sys

# Quiet the libraries. These must be set before cv2 and pygame are imported.
os.environ["OPENCV_LOG_LEVEL"] = "SILENT"
os.environ["OPENCV_FFMPEG_LOGLEVEL"] = "-8"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
# NumPy's maths library starts one big worker per CPU core; this app never needs them.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import argparse  # noqa: E402
import contextlib  # noqa: E402
import queue  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import pygame  # noqa: E402

# ---------------------------------------------------------------- the look (same numbers as index.html)
RAMP = " .'`^\",:;Il!i><~+_-?][}{1)(|\\/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$"
FONT_NAMES = ["sfmono", "menlo", "consolas", "dejavusansmono", "liberationmono",
              "couriernew", "courier", "freemono", "monospace"]  # last ones: generic fallbacks
BG = (16, 8, 6)            # #060810 in BGR (OpenCV order)
TINT = (190, 222, 255)     # warm mono tint (255, 222, 190) in BGR
LINE_H = 1.12              # line height = 1.12 x font size
FIT = 0.96                 # fit inside 96% of the output
DEFAULT_COLS = 160
GAMMA = 0.78
SAT = 1.45
DRAWIN = 3.5               # seconds
SAMPLES = 48               # sample frames for the crop + contrast pass
THUMB_W = 192
BAR_LEVEL = 14
MIN_KEEP = 0.2
FADE_SKIP = 0.4
P_LO, P_HI = 2.0, 99.5
MIN_RANGE = 12
KEY_MAX = 0.92
FRONT = 0.06
# The draw-in uses the first non-black frame that has finished fading in:
# bright enough (>= 0.9 x median) or no longer getting brighter (< 1% per frame). Max wait 1.5 s.
SETTLE, RISING, MAX_WAIT = 0.9, 1.01, 1.5
PHOTO_HOLD = 3.0           # seconds a photo stays after its draw-in when exporting
DECODE_THREADS = 2         # fewer decoder threads = less memory (1080p still decodes far faster than 30 fps)
BAND = 6                   # text rows blended at a time (keeps the blend buffers small)
BG_SCALAR = (float(BG[0]), float(BG[1]), float(BG[2]), 0.0)
FPS_CAP = 30
CAM_BLACK = 8
MAX_PHOTO = 2048
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff", ".gif", ".heic", ".heif", ".avif"}
ACCENT = (255, 222, 190)   # RGB, for pygame text
DIM = (163, 154, 146)
BG_RGB = (6, 8, 16)

START_EYE = """\
           .-~~~~~~~~~~~~~-.
       .-~'     .-\"\"\"-.     '~-.
    .-'       .' .---. '.       '-.
  <          |  ( (@) )  |          >
    '-.       '. '---' .'       .-'
       '~-.     '-...-'     .-~'
           '-~~~~~~~~~~~~~-'"""

CANT_VIDEO = "Can't open that video. Try an MP4 (H.264) or MOV file."
CANT_PHOTO = "Can't open that photo. Try a JPG or PNG (iPhone HEIC photos need converting first)."


class OpenError(Exception):
    pass


@contextlib.contextmanager
def quiet_stderr():
    """Mute C-level stderr for a moment. OpenCV's FFmpeg plugin prints codec probing errors
    (for example a missing OpenH264 DLL) even with OPENCV_LOG_LEVEL=SILENT."""
    try:
        sys.stderr.flush()
        saved, null = os.dup(2), os.open(os.devnull, os.O_WRONLY)
    except OSError:
        yield
        return
    try:
        os.dup2(null, 2)
        yield
    finally:
        os.dup2(saved, 2)
        os.close(saved)
        os.close(null)


def smoothstep(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


# ---------------------------------------------------------------- glyphs
def find_font():
    """Return (path, needs_fake_bold) for the first monospace font in the stack that exists."""
    for name in FONT_NAMES:
        bold = pygame.font.match_font(name, bold=True)
        if bold:
            regular = pygame.font.match_font(name)
            return bold, bold == regular and "bold" not in os.path.basename(bold).lower()
    return None, False


class Glyphs:
    """Pre-renders every character once as a uint8 alpha mask. Also sorts the ramp by real ink."""

    def __init__(self):
        if not pygame.font.get_init():
            pygame.font.init()
        self.path, self.fake_bold = find_font()
        f = self.font(48)
        ink = [int(pygame.surfarray.array_alpha(f.render(ch, True, (255, 255, 255))).sum()) if ch != " " else 0
               for ch in RAMP]
        order = sorted(range(1, len(RAMP)), key=lambda i: ink[i])  # stable sort; space stays first
        self.ramp = RAMP[0] + "".join(RAMP[i] for i in order)
        self.k = self.font(100).size("M" * 20)[0] / 2000.0  # char width / font size
        self._cache = {}

    @property
    def name(self):
        return os.path.basename(self.path) if self.path else "pygame default font"

    def font(self, px):
        f = pygame.font.Font(self.path, int(px))
        if self.fake_bold or self.path is None:
            f.set_bold(True)
        return f

    def masks(self, px):
        """Masks for font size px: array (len(ramp), cell_h, cell_w) uint8."""
        if px in self._cache:
            return self._cache[px]
        f = self.font(px)
        cw = max(1, int(round(f.size("M" * 20)[0] / 20.0)))
        ch = max(1, int(round(px * LINE_H)))
        out = np.zeros((len(self.ramp), ch, cw), np.uint8)
        for i, c in enumerate(self.ramp):
            if c == " ":
                continue
            a = pygame.surfarray.array_alpha(f.render(c, True, (255, 255, 255))).T  # (h, w)
            h, w = a.shape
            oy, ox = (ch - h) // 2, (cw - w) // 2
            sy0, sx0 = max(0, -oy), max(0, -ox)
            dy0, dx0 = max(0, oy), max(0, ox)
            hh, ww = min(h - sy0, ch - dy0), min(w - sx0, cw - dx0)
            out[i, dy0:dy0 + hh, dx0:dx0 + ww] = a[sy0:sy0 + hh, sx0:sx0 + ww]
        self._cache = {px: (out, cw, ch)}  # keep only the current size
        return self._cache[px]


# ---------------------------------------------------------------- analysis: bar crop + one contrast range
def make_thumb(frame):
    h, w = frame.shape[:2]
    th = max(2, int(round(THUMB_W * h / w)))
    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    return cv2.resize(grey, (THUMB_W, th), interpolation=cv2.INTER_AREA)


def analyse(thumbs, src_w, src_h, allow_crop=True):
    """Crop black bars and pick one contrast range for the whole clip (never per frame)."""
    stack = np.stack(thumbs).astype(np.float32)  # (n, th, tw)
    _, th, tw = stack.shape
    row_max = stack.mean(axis=2).max(axis=0)
    col_max = stack.mean(axis=1).max(axis=0)

    def span(a):
        idx = np.nonzero(a > BAR_LEVEL)[0]
        if not len(idx) or (idx[-1] - idx[0] + 1) / len(a) < MIN_KEEP:
            return 0, len(a) - 1
        return int(idx[0]), int(idx[-1])

    r0, r1 = span(row_max) if allow_crop else (0, th - 1)
    c0, c1 = span(col_max) if allow_crop else (0, tw - 1)

    # The first and last kept rows are often part bar, part picture. Cut them in proportion,
    # so no thin black line is left at the edge (it would sketch in early as a stray line).
    def part(a, i, j):
        return min(1.0, max(0.0, float(a[i]) / max(float(a[j]), 1e-6)))

    y0, y1, x0, x1 = float(r0), r1 + 1.0, float(c0), c1 + 1.0
    if r0 > 0 and r1 > r0:
        y0 = r0 + 1 - part(row_max, r0, r0 + 1)
    if r1 < th - 1 and r1 > r0:
        y1 = r1 + part(row_max, r1, r1 - 1)
    if c0 > 0 and c1 > c0:
        x0 = c0 + 1 - part(col_max, c0, c0 + 1)
    if c1 < tw - 1 and c1 > c0:
        x1 = c1 + part(col_max, c1, c1 - 1)
    x, y = int(round(x0 * src_w / tw)), int(round(y0 * src_h / th))
    w = max(1, min(src_w, int(round(x1 * src_w / tw))) - x)
    h = max(1, min(src_h, int(round(y1 * src_h / th))) - y)
    # statistics use only rows/columns that are fully picture
    sr0 = int(np.ceil(y0 - 1e-9))
    sr1 = max(sr0, int(np.floor(y1 + 1e-9)) - 1)
    sc0 = int(np.ceil(x0 - 1e-9))
    sc1 = max(sc0, int(np.floor(x1 + 1e-9)) - 1)
    region = stack[:, sr0:sr1 + 1, sc0:sc1 + 1]
    means = region.mean(axis=(1, 2))
    med = float(np.median(means))
    keep = region[means >= FADE_SKIP * med]  # skip fade-to-black samples
    lo, hi = 0, 255
    if keep.size:
        cum = np.cumsum(np.bincount(keep.astype(np.uint8).ravel(), minlength=256))
        lo = int(np.searchsorted(cum, P_LO / 100.0 * cum[-1]))
        hi = int(np.searchsorted(cum, P_HI / 100.0 * cum[-1]))
    if hi - lo < MIN_RANGE:
        lo, hi = 0, 255
    return {"crop": (x, y, w, h), "lo": lo, "hi": hi, "black": max(4.0, FADE_SKIP * med), "settle": SETTLE * med}


def settled(mean, prev, info):
    """True for the frame the draw-in should use: not black, and done fading in."""
    return mean >= info["black"] and (mean >= info["settle"] or mean <= prev * RISING)


# ---------------------------------------------------------------- sources (all streamed)
def open_capture(path):
    """Open a video with a small, fixed number of decoder threads (each thread holds frames in memory)."""
    with quiet_stderr():
        cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, DECODE_THREADS])
        if not cap.isOpened():
            cap = cv2.VideoCapture(path)
    return cap


class VideoSource:
    kind = "video"

    def __init__(self, path):
        self.path = path
        self._buf = None
        self.cap = open_capture(path)
        if not self.cap.isOpened():
            raise OpenError(CANT_VIDEO)
        ok, f = self.cap.read()
        if not ok or f is None:
            self.cap.release()
            raise OpenError(CANT_VIDEO)
        self.h, self.w = f.shape[:2]
        fps = self.cap.get(cv2.CAP_PROP_FPS) or 0
        self.fps = fps if 1 <= fps <= 240 else 30.0
        self.count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.rewind()

    def rewind(self):
        self.cap.release()  # reopening is the most reliable rewind across codecs
        self.cap = open_capture(self.path)

    def read(self):
        """Next frame, decoded into the same buffer every time (callers use it straight away)."""
        ok, f = self.cap.read(self._buf) if self._buf is not None else self.cap.read()
        if not ok:
            return None
        self._buf = f
        return f

    def grab(self):
        return self.cap.grab()

    def analyse(self):
        """One quick pass: keep ~48 small grey thumbnails, skip the rest with grab()."""
        self.rewind()
        thumbs, i = [], 0
        if self.count > 0:
            want = set(np.linspace(0, self.count - 1, min(SAMPLES, self.count)).round().astype(int).tolist())
            while True:
                if i in want:
                    f = self.read()
                    if f is None:
                        break
                    thumbs.append(make_thumb(f))
                elif not self.grab():
                    break
                i += 1
        else:  # unknown length: keep every step-th frame, halve when the list gets long
            step = 1
            while True:
                if i % step == 0:
                    f = self.read()
                    if f is None:
                        break
                    thumbs.append(make_thumb(f))
                    if len(thumbs) >= 2 * SAMPLES:
                        thumbs, step = thumbs[::2], step * 2
                elif not self.grab():
                    break
                i += 1
        self.count = i
        self.rewind()
        if not thumbs:
            raise OpenError(CANT_VIDEO)
        return analyse(thumbs, self.w, self.h)

    def close(self):
        self.cap.release()


class ImageSource:
    kind = "image"
    fps = 30.0

    def __init__(self, path):
        try:
            data = np.fromfile(path, np.uint8)  # works with non-ASCII paths on Windows
            img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        except Exception:
            img = None
        if img is None:
            raise OpenError(CANT_PHOTO)
        s = min(1.0, MAX_PHOTO / max(img.shape[:2]))
        if s < 1:
            img = cv2.resize(img, (max(1, round(img.shape[1] * s)), max(1, round(img.shape[0] * s))),
                             interpolation=cv2.INTER_AREA)
        self.img = img
        self.h, self.w = img.shape[:2]

    def read(self):
        return self.img

    def rewind(self):
        pass

    def analyse(self):
        a = analyse([make_thumb(self.img)], self.w, self.h)
        a["black"] = a["settle"] = 0.0
        return a

    def close(self):
        pass


class CameraSource:
    kind = "camera"
    fps = 30.0

    def __init__(self, index):
        with quiet_stderr():
            cap = cv2.VideoCapture(index, cv2.CAP_DSHOW) if sys.platform == "win32" else cv2.VideoCapture(index)
            if not cap.isOpened():
                cap = cv2.VideoCapture(index)
        if not cap.isOpened():
            raise OpenError(f"Can't open camera {index}. Is another app using it? Try --camera 1.")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        f = None
        for _ in range(30):
            ok, f = cap.read()
            if ok and f is not None:
                break
        if f is None:
            cap.release()
            raise OpenError(f"Camera {index} opened but sent no picture.")
        self.cap = cap
        self.h, self.w = f.shape[:2]

    def read(self):
        ok, f = self.cap.read()
        return cv2.flip(f, 1) if ok else None  # mirrored, like a selfie camera

    def rewind(self):
        pass

    def analyse(self):
        return {"crop": (0, 0, self.w, self.h), "lo": 0, "hi": 255, "black": CAM_BLACK + 1e-3,
                "settle": float("inf")}

    def close(self):
        self.cap.release()


def open_source(path):
    if not os.path.isfile(path):
        raise OpenError(f"Can't find that file: {path}")
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXTS:
        try:
            return ImageSource(path)
        except OpenError:
            if ext == ".gif":
                return VideoSource(path)
            raise
    try:
        return VideoSource(path)
    except OpenError:
        if os.path.getsize(path) < 64 * 1024 * 1024:
            try:
                return ImageSource(path)
            except OpenError:
                pass
        raise


# ---------------------------------------------------------------- renderer
class Renderer:
    """Turns frames into ASCII art at a fixed output size, using uint8 OpenCV ops for the blend."""

    def __init__(self, glyphs, out_w, out_h, cols=DEFAULT_COLS, fill=False, mono=False):
        self.g = glyphs
        self.W, self.H = out_w, out_h
        self.cols = cols
        self.fill = fill
        self.mono = mono
        self.n = len(glyphs.ramp)
        self.flick0 = self.n // 3  # flicker uses the upper two-thirds of the ramp
        self.rng = np.random.default_rng()
        self.out = np.empty((out_h, out_w, 3), np.uint8)
        self.out[:] = BG

    def setup(self, crop, lo, hi):
        x, y, w, h = crop
        if self.fill:  # centre-crop the picture to the output's shape
            a = self.W / self.H
            if w / h > a:
                nw = h * a
                x, w = x + (w - nw) / 2, nw
            else:
                nh = w / a
                y, h = y + (h - nh) / 2, nh
        self.region = (int(round(x)), int(round(y)), max(1, int(round(w))), max(1, int(round(h))))
        k = self.g.k
        cols = self.cols
        rows = max(1, int(round(cols * (h / w) * (k / LINE_H))))
        fs = min(FIT * self.W / (cols * k), FIT * self.H / (rows * LINE_H))
        self.rows = rows
        self.target = (max(1, min(self.W, int(round(cols * k * fs)))), max(1, min(self.H, int(round(rows * LINE_H * fs)))))
        px = max(6, int(np.ceil(fs)))
        self.masks, self.cw, self.ch = self.g.masks(px)
        self.native = (cols * self.cw, rows * self.ch)
        self.ox = (self.W - self.target[0]) // 2
        self.oy = (self.H - self.target[1]) // 2
        self.out[:] = BG
        # The blend runs in strips of BAND text rows, into small buffers made once here and reused,
        # so memory stays small and flat. Strips meet in the gap between two text rows.
        nw = self.native[0]
        bh = BAND * self.ch
        self._glyphs = np.empty((BAND, cols, self.ch, self.cw), np.uint8)
        self._alpha = np.empty((bh, nw), np.uint8)
        self._a3 = np.empty((bh, nw, 3), np.uint8)
        self._col = np.empty((bh, nw, 3), np.uint8)
        self.sy = self.target[1] / self.native[1]
        self._fit = None if self.native == self.target else np.empty((int(np.ceil(bh * self.sy)) + 2, self.target[0], 3), np.uint8)
        self._view = self.out[self.oy:self.oy + self.target[1], self.ox:self.ox + self.target[0]]
        self.set_range(lo, hi)

    def set_range(self, lo, hi):
        self.lo, self.hi = lo, hi
        v = np.clip((np.arange(256, dtype=np.float32) - lo) / max(1, hi - lo), 0, 1)
        shade = v ** GAMMA
        self.lut_shade = shade.astype(np.float32)
        self.lut_idx = np.floor(shade * (self.n - 1) + 0.5).astype(np.uint8)

    def grid(self, frame):
        """Two-step shrink (crop -> 3x grid -> grid) to avoid shimmer. Returns (small BGR, grey)."""
        x, y, w, h = self.region
        roi = frame[y:y + h, x:x + w]
        mid = cv2.resize(roi, (self.cols * 3, self.rows * 3), interpolation=cv2.INTER_AREA)
        sm = cv2.resize(mid, (self.cols, self.rows), interpolation=cv2.INTER_AREA)
        return sm, cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)

    def colours(self, sm, grey):
        shade = self.lut_shade[grey]
        v = 70.0 + 185.0 * shade  # brightness of each character
        if self.mono:
            col = np.empty(sm.shape, np.float32)
            col[:] = TINT
            col *= (v / 255.0)[..., None]
        else:
            c = sm.astype(np.float32)
            mx = c.max(axis=2)
            mn = c.min(axis=2)
            d = mx - mn
            k = np.where(d > 0, np.minimum(SAT, mx / np.maximum(d, 1e-6)), 0.0)  # saturation x1.45 (capped)
            f = v / np.maximum(mx, 1e-6)
            col = (mx[..., None] - (mx[..., None] - c) * k[..., None]) * f[..., None]
            col = np.where((mx > 0)[..., None], col, v[..., None])
        return np.clip(col + 0.5, 0, 255).astype(np.uint8)

    def keys(self, grey):
        """Draw-in order: edges first, then bright cells, plus a little randomness."""
        shade = self.lut_shade[grey]
        gx = cv2.Sobel(shade, cv2.CV_32F, 1, 0, ksize=3, borderType=cv2.BORDER_REPLICATE)
        gy = cv2.Sobel(shade, cv2.CV_32F, 0, 1, ksize=3, borderType=cv2.BORDER_REPLICATE)
        e = cv2.magnitude(gx, gy)
        mx = float(e.max())
        e = e / mx if mx > 0 else np.zeros_like(e)
        key = 0.45 * (1 - e) + 0.35 * (1 - shade) + 0.20 * self.rng.random(shade.shape, dtype=np.float32)
        lo, hi = float(key.min()), float(key.max())
        return ((key - lo) / (hi - lo) * KEY_MAX if hi - lo > 1e-9 else np.zeros_like(key)).astype(np.float32)

    def render(self, sm, grey, keys=None, progress=None):
        idx = self.lut_idx[grey]
        if keys is not None and progress is not None:
            shown = keys < progress
            band = ~shown & (keys < progress + FRONT)  # cells about to arrive flicker, as if decoding
            idx = np.where(shown, idx, 0).astype(np.uint8)
            nb = int(band.sum())
            if nb:
                idx[band] = self.rng.integers(self.flick0, self.n, nb, dtype=np.uint8)
        rows, cols = idx.shape
        colour = self.colours(sm, grey)
        ch, cw, nw = self.ch, self.cw, self.native[0]
        tw = self.target[0]
        interp = cv2.INTER_AREA if nw > tw else cv2.INTER_LINEAR
        for r0 in range(0, rows, BAND):
            n = min(BAND, rows - r0)
            hh = n * ch
            # one alpha image from the glyph masks: index by shade -> (n, cols, ch, cw) -> (n*ch, cols*cw)
            g = self._glyphs[:n]
            np.take(self.masks, idx[r0:r0 + n], axis=0, out=g, mode="clip")
            alpha = self._alpha[:hh]
            alpha.reshape(n, ch, cols, cw)[...] = g.transpose(0, 2, 1, 3)
            # blend with uint8 OpenCV ops: colour * alpha + background * (255 - alpha), all / 255
            a3, col = self._a3[:hh], self._col[:hh]
            cv2.cvtColor(alpha, cv2.COLOR_GRAY2BGR, dst=a3)
            cv2.resize(colour[r0:r0 + n], (nw, hh), dst=col, interpolation=cv2.INTER_NEAREST)
            cv2.multiply(col, a3, dst=col, scale=1 / 255.0)
            cv2.bitwise_not(a3, dst=a3)
            cv2.multiply(a3, BG_SCALAR, dst=a3, scale=1 / 255.0)
            cv2.add(col, a3, dst=col)
            if self._fit is None:
                self._view[r0 * ch:r0 * ch + hh] = col
            else:  # shrink to the exact 96% fit, strip by strip
                y0, y1 = int(round(r0 * ch * self.sy)), int(round((r0 + n) * ch * self.sy))
                if y1 > y0:
                    self._view[y0:y1] = cv2.resize(col, (tw, y1 - y0), dst=self._fit[:y1 - y0], interpolation=interp)
        return self.out


# ---------------------------------------------------------------- export (streaming, no window)
_PMC = None


def working_set():
    """Bytes of RAM this process uses right now (Windows only, else None)."""
    global _PMC
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        if _PMC is None:
            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                    (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                                   "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                                   "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi = ctypes.WinDLL("psapi")
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
            _PMC = (PMC, k32, psapi)
        PMC, k32, psapi = _PMC
        c = PMC()
        c.cb = ctypes.sizeof(c)
        if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
            return int(c.WorkingSetSize)
    except Exception:
        pass
    return None


def trim_working_set():
    """Windows only: give back RAM pages the one-off setup (sampling pass, glyph drawing, start-up code)
    touched but will never touch again, before the long encode. Measured: about 30 MB less at the peak."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi = ctypes.WinDLL("psapi")
        psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
        psapi.EmptyWorkingSet(k32.GetCurrentProcess())
    except Exception:
        pass


class PacedWriter:
    """Windows' built-in H.264 encoder (what OpenCV uses for avc1 there) takes every frame at once and
    keeps the ones it hasn't encoded yet in RAM: 150 quick 1080p frames briefly cost +1.2 GB, 450 cost 2.7 GB.
    It is built for real-time capture, so never hand it frames faster than the video's own frame rate.
    Measured: memory stays flat at that pace. Export then runs at about playback speed."""

    def __init__(self, writer, fps):
        self.w = writer
        self.dt = 1.0 / fps
        self.next = None
        self.waited = 0.0

    def write(self, frame):
        now = time.perf_counter()
        if self.next is not None and now < self.next:
            time.sleep(self.next - now)
            self.waited += self.next - now
        self.w.write(frame)
        self.next = max(now, self.next or now) + self.dt

    def release(self):
        self.w.release()


def open_writer(path, fps, size):
    for code in ("avc1", "mp4v"):  # avc1 (H.264) first; it fails on many setups, so fall back
        with quiet_stderr():
            w = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*code), fps, size)
        if w.isOpened():
            try:
                backend = w.getBackendName()
            except Exception:
                backend = "?"
            return (PacedWriter(w, fps) if backend == "MSMF" else w), f"{code} via {backend}"
        w.release()
    raise OpenError(f"Can't write {path}. Try a .mp4 name in a folder you can write to.")


def export(src, glyphs, args, out_path):
    global DECODE_THREADS
    DECODE_THREADS = 1  # export isn't real-time, so trade a little speed for less memory
    W, H = args.size or (1920, 1080)
    t_start = time.time()
    print("Getting ready (one quick pass over the clip)...", flush=True)
    a = src.analyse()
    r = Renderer(glyphs, W, H, args.cols, args.fill, args.mono)
    r.setup(a["crop"], a["lo"], a["hi"])
    fps = float(round(src.fps)) if src.kind == "video" else 30.0
    fps = min(60.0, max(1.0, fps))
    trim_working_set()
    writer, codec = open_writer(out_path, fps, (W, H))
    written = 0
    total = int(round(DRAWIN * fps)) + (int(round(PHOTO_HOLD * fps)) if src.kind == "image"
                                       else max(1, src.count) * args.loops)

    def put(frame):
        nonlocal written
        writer.write(frame)
        written += 1
        if written % 15 == 0:
            print(f"\rExporting... {min(100, 100 * written // max(1, total))}%", end="", file=sys.stderr, flush=True)

    # first non-black frame that has finished fading in
    src.rewind()
    frame, skipped, prev = src.read(), 0, 0.0
    while frame is not None and src.kind == "video":
        mean = float(r.grid(frame)[1].mean())
        if settled(mean, prev, a) or skipped > MAX_WAIT * fps:
            break
        frame, skipped, prev = src.read(), skipped + 1, mean
    if frame is None:
        src.rewind()
        frame = src.read()
    sm, grey = r.grid(frame)
    keys = r.keys(grey)
    n_draw = int(round(DRAWIN * fps))
    for i in range(n_draw):
        put(r.render(sm, grey, keys, smoothstep(i / n_draw)))
    full = r.render(sm, grey)
    put(full)
    if src.kind == "image":
        for _ in range(int(round(PHOTO_HOLD * fps)) - 1):
            put(full)
    else:
        for loop in range(args.loops):
            if loop > 0:
                src.rewind()
            while True:
                frame = src.read()
                if frame is None:
                    break
                put(r.render(*r.grid(frame)))
    writer.release()
    secs = written / fps
    waited = f", {writer.waited:.1f} s of it waiting for the encoder" if isinstance(writer, PacedWriter) else ""
    print(f"\rSaved {out_path}: {W}x{H}, {secs:.2f} s ({written} frames at {fps:g} fps), codec {codec},"
          f" made in {time.time() - t_start:.1f} s{waited}", flush=True)
    if not codec.startswith("avc1"):
        base, _ = os.path.splitext(out_path)
        print("Note: this file uses the mp4v codec, which Instagram and browsers may reject. Re-encode it with:\n"
              f'  ffmpeg -i "{out_path}" -c:v libx264 -pix_fmt yuv420p -crf 18 -movflags +faststart "{base}_h264.mp4"',
              flush=True)
    return 0


# ---------------------------------------------------------------- file dialog (tkinter in a subprocess)
TK_DIALOG = r"""
import sys
try:
    import tkinter as tk
    from tkinter import filedialog
except Exception:
    sys.exit(3)
root = tk.Tk()
root.withdraw()
try:
    root.attributes("-topmost", True)
except Exception:
    pass
p = filedialog.askopenfilename(title="Choose a video or photo", filetypes=[
    ("Videos and photos", "*.mp4 *.mov *.m4v *.webm *.mkv *.avi *.jpg *.jpeg *.png *.bmp *.webp *.tif *.tiff *.gif"),
    ("All files", "*.*")])
sys.stdout.reconfigure(encoding="utf-8")
sys.stdout.write(p or "")
"""


def ask_file_async(q):
    """Runs the file dialog in another process (tkinter + pygame in one process can crash on macOS)."""
    def work():
        try:
            r = subprocess.run([sys.executable, "-c", TK_DIALOG], capture_output=True, timeout=900,
                               encoding="utf-8", errors="replace")
            if r.returncode == 3:
                q.put((None, "The file browser needs tkinter. Drop a file on the window instead."))
            else:
                q.put((r.stdout.strip() or None, None))
        except Exception:
            q.put((None, "The file browser couldn't open. Drop a file on the window instead."))
    threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------- the window
class App:
    def __init__(self, args, glyphs):
        self.args, self.g = args, glyphs
        self.mono = args.mono
        self.fullscreen = not args.windowed
        self.src = None
        self.screen = None
        self.r = None
        self.phase = "drop"
        self.paused = False
        self.message = ""
        self.dialog = None
        self.music = False
        self.ui_font = None
        self.note = None
        self.dirty = False

    # ----- display
    def set_mode(self, playing):
        if playing and self.fullscreen:
            screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
            pygame.mouse.set_visible(False)
        else:
            size = self.args.size or ((1280, 720) if playing else (960, 600))
            screen = pygame.display.set_mode(size, pygame.RESIZABLE)
            pygame.mouse.set_visible(True)
        if min(screen.get_size()) < 64:  # some drivers report no desktop size
            screen = pygame.display.set_mode((1280, 720))
        self.screen = screen
        pygame.display.set_caption("ASCII Eyes")

    def text(self, s, size, color, center):
        if self.ui_font is None or self.ui_font[0] != size:
            self.ui_font = (size, self.g.font(size))
        surf = self.ui_font[1].render(s, True, color)
        self.screen.blit(surf, surf.get_rect(center=center))

    def draw_drop(self):
        self.screen.fill(BG_RGB)
        w, h = self.screen.get_size()
        lines = START_EYE.split("\n")
        fs = max(10, min(18, h // 34))
        f = self.g.font(fs)
        x0 = (w - max(f.size(ln)[0] for ln in lines)) // 2  # centre the block, keep the lines aligned
        y = h * 0.30 - len(lines) * fs * LINE_H / 2
        for ln in lines:
            surf = f.render(ln, True, ACCENT)
            self.screen.blit(surf, (x0, int(y - surf.get_height() / 2)))
            y += fs * LINE_H
        self.text("ASCII EYES", max(22, h // 16), (244, 232, 220), (w // 2, int(h * 0.56)))
        self.text("Drop a video or photo here", max(14, h // 30), ACCENT, (w // 2, int(h * 0.67)))
        self.text("O to browse  ·  Q to quit", max(12, h // 42), DIM, (w // 2, int(h * 0.74)))
        if self.message:
            self.text(self.message, max(12, h // 44), (255, 140, 120), (w // 2, int(h * 0.83)))

    def show(self, frame):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        self.screen.blit(pygame.image.frombuffer(rgb.data, (rgb.shape[1], rgb.shape[0]), "RGB"), (0, 0))
        if self.note:  # a short message over the picture (e.g. a file that won't open)
            w, h = self.screen.get_size()
            size = max(14, h // 40)
            if self.ui_font is None or self.ui_font[0] != size:
                self.ui_font = (size, self.g.font(size))
            surf = self.ui_font[1].render(self.note[0], True, (255, 222, 190))
            box = surf.get_rect(center=(w // 2, h - size * 3)).inflate(size * 1.4, size)
            pygame.draw.rect(self.screen, (18, 21, 34), box, border_radius=size // 2)
            self.screen.blit(surf, surf.get_rect(center=box.center))

    def say(self, msg):
        """Show a message: on the drop screen, or over the picture for 5 seconds while playing."""
        print(msg, file=sys.stderr, flush=True)
        if self.phase == "drop":
            self.message = msg
        else:
            self.note = (msg, time.time() + 5.0)
            self.dirty = True

    # ----- sources
    def open(self, src, label):
        if self.src is not None:
            self.src.close()
        self.src = src
        self.message = ""
        print(f"Playing: {label}", flush=True)
        if self.screen is not None:
            self.screen.fill(BG_RGB)
            w, h = self.screen.get_size()
            self.text("Getting ready...", max(14, h // 30), ACCENT, (w // 2, h // 2))
            pygame.display.flip()
        self.info = src.analyse()
        self.set_mode(playing=True)
        self.layout()
        self.replay()

    def open_path(self, path):
        try:
            src = open_source(path)
        except OpenError as e:
            self.say(str(e))
            return False
        self.note = None
        self.open(src, os.path.basename(path))
        return True

    def layout(self):
        w, h = self.screen.get_size()
        self.r = Renderer(self.g, w, h, self.args.cols, self.args.fill, self.mono)
        self.r.setup(self.info["crop"], self.info["lo"], self.info["hi"])
        self.need_range = self.src.kind == "camera"
        self.grid = None
        self.dirty = True

    def replay(self):
        self.src.rewind()
        self.phase = "preroll"
        self.paused = False
        self.skipped = 0
        self.pre_mean = 0.0
        self.cam_t0 = time.time()
        self.acc = 0.0
        self.grid = None

    # ----- events
    def handle(self, ev):
        if ev.type == pygame.QUIT:
            return False
        if ev.type == pygame.DROPFILE:
            self.open_path(ev.file)
        elif ev.type == pygame.VIDEORESIZE and self.phase != "drop" and not self.fullscreen:
            self.screen = pygame.display.get_surface()
            self.layout()
            if self.phase == "drawin":
                self.phase = "preroll"  # re-sketch at the new size
        elif ev.type == pygame.KEYDOWN:
            k = ev.key
            if k in (pygame.K_ESCAPE, pygame.K_q):
                return False
            if k == pygame.K_o and self.dialog is None:
                self.dialog = queue.Queue()
                ask_file_async(self.dialog)
            if self.phase == "drop":
                return True
            if k == pygame.K_SPACE:
                self.paused = not self.paused
                if self.music:
                    pygame.mixer.music.pause() if self.paused else pygame.mixer.music.unpause()
            elif k == pygame.K_c:
                self.mono = self.r.mono = not self.r.mono
                self.dirty = True
            elif k == pygame.K_r:
                self.replay()
        return True

    def poll_dialog(self):
        if self.dialog is None:
            return
        try:
            path, err = self.dialog.get_nowait()
        except queue.Empty:
            return
        self.dialog = None
        if err:
            self.say(err)
        elif path:
            self.open_path(path)

    # ----- one tick
    def start_music(self):
        if not self.args.music:
            return
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.load(self.args.music)
            pygame.mixer.music.play(-1)
            self.music = True
        except Exception as e:
            print(f"Music couldn't play ({e}). Carrying on without it.", file=sys.stderr, flush=True)
            self.args.music = None

    def step(self, dt):
        src, r = self.src, self.r
        if self.phase == "preroll":
            if self.paused:
                return
            frame = src.read()
            if frame is None:
                src.rewind()
                frame = src.read()
                if frame is None:
                    self.message = CANT_VIDEO
                    self.phase = "drop"
                    return
            sm, grey = r.grid(frame)
            mean, prev = float(grey.mean()), self.pre_mean
            self.pre_mean = mean
            if src.kind == "camera":
                waited = time.time() - self.cam_t0
                if waited < 0.5 or not (settled(mean, prev, self.info) or (waited > MAX_WAIT and mean > CAM_BLACK)):
                    self.screen.fill(BG_RGB)
                    return
                if self.need_range:  # camera: one range from the first good frame
                    a = analyse([make_thumb(frame)], src.w, src.h, allow_crop=False)
                    r.set_range(a["lo"], a["hi"])
                    self.need_range = False
                    sm, grey = r.grid(frame)
            elif src.kind == "video" and not settled(mean, prev, self.info) and self.skipped <= MAX_WAIT * src.fps:
                self.skipped += 1
                self.screen.fill(BG_RGB)
                return
            self.grid = (sm, grey)
            self.keys = r.keys(grey)
            self.draw_t = 0.0
            self.phase = "drawin" if DRAWIN > 0 else "play"
            self.start_music()
        if self.phase == "drawin":
            if not self.paused:
                self.draw_t += dt
            x = self.draw_t / DRAWIN
            if x >= 1:
                self.phase = "play"
                self.dirty = True
                self.acc = 0.0
            else:
                self.show(r.render(*self.grid, keys=self.keys, progress=smoothstep(x)))
                return
        # play
        new = None
        if not self.paused:
            if src.kind == "camera":
                new = src.read()
            elif src.kind == "video":
                self.acc += dt * src.fps
                n = int(self.acc)
                self.acc -= n
                for i in range(n):
                    if i < n - 1:
                        if not src.grab():
                            src.rewind()
                        continue
                    new = src.read()
                    if new is None:  # end of clip: loop without drawing in again
                        src.rewind()
                        new = src.read()
        if new is not None:
            self.grid = r.grid(new)
            self.dirty = True
        if self.dirty and self.grid is not None:
            self.show(r.render(*self.grid))
            self.dirty = False

    def run(self):
        clock = pygame.time.Clock()
        while True:
            for ev in pygame.event.get():
                if not self.handle(ev):
                    return 0
            self.poll_dialog()
            dt = min(clock.tick(FPS_CAP) / 1000.0, 0.25)
            if self.note and time.time() > self.note[1]:
                self.note, self.dirty = None, True  # message timed out: redraw without it
            if self.phase == "drop":
                self.draw_drop()
            else:
                self.step(dt)
            pygame.display.flip()


# ---------------------------------------------------------------- command line
def parse_size(s):
    m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", s or "")
    if not m:
        raise argparse.ArgumentTypeError("use WIDTHxHEIGHT, for example 1080x1920")
    w, h = int(m.group(1)), int(m.group(2))
    if not (64 <= w <= 7680 and 64 <= h <= 7680):
        raise argparse.ArgumentTypeError("size must be between 64 and 7680 pixels")
    return w - w % 2, h - h % 2  # video encoders want even sizes


def build_parser():
    p = argparse.ArgumentParser(
        prog="ascii_eyes.py",
        description="Turn a close-up video or photo into living, coloured ASCII art.",
        epilog="Keys: Esc/Q quit · Space pause · C colour/mono · R replay · O open a file. "
               "With no file, a window opens: drop a video or photo on it.")
    p.add_argument("file", nargs="?", help="video or photo to play (leave out to get a drop window)")
    p.add_argument("--windowed", action="store_true", help="play in a window instead of full screen")
    p.add_argument("--fill", action="store_true", help="crop the picture so it fills the whole frame")
    p.add_argument("--cols", type=int, default=DEFAULT_COLS, metavar="N", help="characters per line (default 160)")
    p.add_argument("--mono", action="store_true", help="one warm colour instead of the video's colours")
    p.add_argument("--music", metavar="FILE", help="play a song (mp3/ogg/wav) while it plays on screen")
    p.add_argument("--webcam", action="store_true", help="use your camera instead of a file")
    p.add_argument("--camera", type=int, default=None, metavar="N",
                   help="which camera to use (default 0); turns on --webcam")
    p.add_argument("--export", metavar="OUT", help="save a video (draw-in, then the clip) instead of playing")
    p.add_argument("--size", type=parse_size, metavar="WxH", help="output size, e.g. 1080x1920 (export default 1920x1080)")
    p.add_argument("--loops", type=int, default=1, metavar="N", help="how many plays of the clip to export (default 1)")
    return p


def windows_dpi_aware():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                import ctypes
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.cols = max(20, min(400, args.cols))
    args.loops = max(1, args.loops)
    if args.camera is not None:  # --camera N means "use the camera"
        args.webcam = True
    args.camera = args.camera or 0
    if args.music and not os.path.isfile(args.music):
        print(f"Can't find the music file: {args.music}. Carrying on without it.", file=sys.stderr)
        args.music = None

    src = None
    try:
        if args.webcam:
            src = CameraSource(args.camera)
        elif args.file:
            src = open_source(args.file)
    except OpenError as e:
        print(e, file=sys.stderr)
        return 1

    if args.export:
        if src is None or src.kind == "camera":
            print("Export needs a video or photo file, e.g. python ascii_eyes.py clip.mp4 --export out.mp4",
                  file=sys.stderr)
            return 2
        pygame.font.init()
        try:
            return export(src, Glyphs(), args, args.export)
        except OpenError as e:
            print(e, file=sys.stderr)
            return 1
        finally:
            src.close()

    windows_dpi_aware()
    pygame.display.init()
    pygame.font.init()
    app = App(args, Glyphs())
    try:
        if src is not None:
            app.set_mode(playing=True)
            app.open(src, "camera" if args.webcam else os.path.basename(args.file))
        else:
            app.set_mode(playing=False)
        return app.run()
    finally:
        if app.src is not None:
            app.src.close()
        pygame.quit()


if __name__ == "__main__":
    sys.exit(main())
