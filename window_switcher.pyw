#!/usr/bin/env python3
"""
窗口随机切换器 — 双击即用，定时随机切换前台窗口，模拟真人操作。
纯 Python 标准库实现，无需 pip 安装任何依赖。
兼容 Windows 10 / Windows 11。

使用方法：
  1. 双击 window_switcher.pyw 即可启动
  2. 系统托盘会出现圆形图标（灰色=已停止，绿色=运行中）
  3. 右键图标弹出菜单：开始切换 / 停止切换 / 设置间隔 / 退出
  4. 左键图标：快速切换一次
"""

import ctypes
from ctypes import wintypes, Structure, POINTER, sizeof, byref, cast
import struct
import random
import time
import threading
import json
import os
import sys
import tempfile
import atexit
from pathlib import Path

import logging
from logging.handlers import RotatingFileHandler

# 补充 wintypes 中缺失的指针大小整数类型
if ctypes.sizeof(ctypes.c_void_p) == 8:
    LONG_PTR = ctypes.c_longlong
    UINT_PTR = ctypes.c_ulonglong
else:
    LONG_PTR = ctypes.c_long
    UINT_PTR = ctypes.c_ulong

# =============================================================================
# 日志系统
# =============================================================================

def _setup_logging():
    """配置日志：文件轮转（500KB × 5 个备份）+ 控制台输出。"""
    try:
        script_dir = Path(sys.argv[0]).parent.resolve()
    except Exception:
        script_dir = Path.cwd()
    log_path = script_dir / "switcher_log.txt"

    logger = logging.getLogger("switcher")
    logger.setLevel(logging.DEBUG)
    if logger.handlers:
        return logger

    # 文件 handler：轮转，最多 5 个备份
    fh = RotatingFileHandler(
        str(log_path), maxBytes=500 * 1024, backupCount=5, encoding="utf-8"
    )
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    ))
    logger.addHandler(fh)

    # 控制台 handler：仅 WARNING 及以上
    ch = logging.StreamHandler(sys.stderr)
    ch.setLevel(logging.WARNING)
    ch.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    logger.addHandler(ch)

    return logger

log = _setup_logging()

# tkinter 延迟加载：纯逻辑（配置/切换决策）在没有 tkinter 的环境也能导入测试
_tk = None
_messagebox = None
_ttk = None


def _load_tk():
    """按需加载 tkinter / ttk / messagebox。"""
    global _tk, _messagebox, _ttk
    if _tk is None:
        import tkinter as tk
        from tkinter import messagebox, ttk
        _tk, _messagebox, _ttk = tk, messagebox, ttk
    return _tk, _messagebox, _ttk


# =============================================================================
# 配置默认值与纯工具函数（不依赖 WinAPI，便于单元测试）
# =============================================================================

DEFAULT_CONFIG = {
    "min_interval": 120,
    "max_interval": 300,
    "burst_enabled": True,
    "burst_chance": 0.15,
    "idle_threshold": 60,
    "auto_stop_time": "18:00",
    "input_sim_enabled": True,
    "input_sim_chance": 0.5,
    "language": "zh",           # 界面语言：zh=中文，en=English
    "idle_auto_enabled": True,      # 空闲自动启停总开关
    "idle_auto_seconds": 300,       # 键鼠空闲多少秒后自动开始（10–3600）
}

SUPPORTED_LANGUAGES = ("zh", "en")
UI_FONT = {"zh": "Microsoft YaHei UI", "en": "Segoe UI"}

# 界面文案表。所有面向用户的文本都从这里取，便于中英文切换与测试。
STRINGS = {
    "zh": {
        "app_name": "窗口切换器",
        "tray_running": "窗口切换器 — 运行中",
        "tray_stopped": "窗口切换器 — 已停止",
        "menu_start": "开始切换",
        "menu_stop": "停止切换",
        "menu_switch_now": "立即切换一次",
        "menu_settings": "设置...",
        "menu_status_running": "状态：运行中",
        "menu_status_stopped": "状态：已停止",
        "menu_exit": "退出",
        "menu_language": "语言：中文（切换到 English）",
        "menu_auto_idle_on": "空闲自动启停：已开启（空闲自动开始）",
        "menu_auto_idle_off": "空闲自动启停：已关闭",
        "group_auto_idle": "空闲自动启停",
        "label_auto_idle_enabled": "用户离开后自动开始切换",
        "label_auto_idle_seconds": "空闲时长（秒）",
        "label_auto_idle_hint": "键鼠空闲达到该时长自动开始，检测到操作自动停止",
        "balloon_idle_auto_started": "检测到空闲，窗口切换已自动开始",
        "balloon_idle_auto_stopped": "检测到操作，窗口切换已自动停止",
        "balloon_auto_stop": "已到 %(time)s，切换自动停止",
        "balloon_started": "窗口切换已启动",
        "balloon_stopped": "窗口切换已停止",
        "settings_title": "窗口切换器 — 设置",
        "group_rhythm": "切换节奏",
        "group_smart": "智能行为",
        "label_min": "最小间隔",
        "label_max": "最大间隔",
        "label_seconds": "秒",
        "label_burst": "启用连切（偶尔快速切换 2–3 次）",
        "label_burst_chance": "连切概率",
        "label_idle": "空闲检测",
        "label_idle_hint": "秒内有操作则跳过切换（0 = 关闭）",
        "label_auto_stop": "自动停止",
        "label_auto_stop_hint": "HH:MM，留空 = 不自动停止",
        "label_sim": "切换后模拟按键（PageDown / Down）",
        "label_sim_chance": "模拟概率",
        "label_language": "界面语言",
        "lang_zh": "中文",
        "lang_en": "English",
        "button_restore": "恢复默认",
        "button_cancel": "取消",
        "button_save": "保存",
        "error_settings": "设置",
        "error_bad_time": "自动停止时间格式不正确，请使用 HH:MM，例如 18:00",
        "duplicate_title": "窗口切换器",
        "duplicate_message": "窗口切换器已在运行中。\n\n请查看系统托盘（右下角）的切换器图标。",
    },
    "en": {
        "app_name": "Window Switcher",
        "tray_running": "Window Switcher — Running",
        "tray_stopped": "Window Switcher — Stopped",
        "menu_start": "Start Switching",
        "menu_stop": "Stop Switching",
        "menu_switch_now": "Switch Now",
        "menu_settings": "Settings...",
        "menu_status_running": "Status: Running",
        "menu_status_stopped": "Status: Stopped",
        "menu_exit": "Exit",
        "menu_language": "Language: English (switch to 中文)",
        "menu_auto_idle_on": "Idle auto-start: ON (starts when idle)",
        "menu_auto_idle_off": "Idle auto-start: OFF",
        "group_auto_idle": "Idle Auto Start/Stop",
        "label_auto_idle_enabled": "Auto-start switching when away",
        "label_auto_idle_seconds": "Idle time (sec)",
        "label_auto_idle_hint": "Auto-start after this much idle time; auto-stop on activity",
        "balloon_idle_auto_started": "Idle detected — switching started automatically",
        "balloon_idle_auto_stopped": "Activity detected — switching stopped automatically",
        "balloon_auto_stop": "Auto-stopped at %(time)s",
        "balloon_started": "Window switching started",
        "balloon_stopped": "Window switching stopped",
        "settings_title": "Window Switcher — Settings",
        "group_rhythm": "Switching Rhythm",
        "group_smart": "Smart Behavior",
        "label_min": "Min interval",
        "label_max": "Max interval",
        "label_seconds": "sec",
        "label_burst": "Burst mode (occasionally switch 2–3 times quickly)",
        "label_burst_chance": "Burst chance",
        "label_idle": "Idle detection",
        "label_idle_hint": "sec of activity skips switching (0 = off)",
        "label_auto_stop": "Auto-stop",
        "label_auto_stop_hint": "HH:MM, empty = no auto-stop",
        "label_sim": "Simulate key presses after switching (PageDown / Down)",
        "label_sim_chance": "Simulation chance",
        "label_language": "Interface language",
        "lang_zh": "中文 (Chinese)",
        "lang_en": "English",
        "button_restore": "Restore Defaults",
        "button_cancel": "Cancel",
        "button_save": "Save",
        "error_settings": "Settings",
        "error_bad_time": "Invalid auto-stop time. Use HH:MM, e.g. 18:00",
        "duplicate_title": "Window Switcher",
        "duplicate_message": "Window Switcher is already running.\n\nCheck the tray icon in the bottom-right corner.",
    },
}


def tr(key, lang="zh", **kwargs):
    """取界面文案；缺键时回退中文，再回退键名。kwargs 用于 %(name)s 格式化。"""
    table = STRINGS.get(lang) or STRINGS["zh"]
    text = table.get(key)
    if text is None:
        text = STRINGS["zh"].get(key, key)
    if kwargs:
        try:
            return text % kwargs
        except (KeyError, TypeError, ValueError):
            return text
    return text


def parse_hhmm(value):
    """解析 'HH:MM'，返回 (hour, minute)；空值或非法值返回 None。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) != 2:
        return None
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour, minute
    return None


def _as_int(value, default, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(low, min(high, number))


def _as_float(value, default, low, high):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return max(low, min(high, number))


def _as_bool(value, default):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "y", "on"):
            return True
        if text in ("0", "false", "no", "n", "off"):
            return False
    return default


def normalize_config(data):
    """把任意配置字典归一化为合法值，返回新字典。"""
    result = dict(DEFAULT_CONFIG)
    if not isinstance(data, dict):
        return result

    result["min_interval"] = _as_int(
        data.get("min_interval"), DEFAULT_CONFIG["min_interval"], 10, 3600
    )
    result["max_interval"] = _as_int(
        data.get("max_interval"), DEFAULT_CONFIG["max_interval"], 10, 3600
    )
    if result["max_interval"] < result["min_interval"]:
        result["max_interval"] = result["min_interval"]

    result["burst_enabled"] = _as_bool(
        data.get("burst_enabled"), DEFAULT_CONFIG["burst_enabled"]
    )
    result["burst_chance"] = _as_float(
        data.get("burst_chance"), DEFAULT_CONFIG["burst_chance"], 0.0, 1.0
    )
    result["idle_threshold"] = _as_int(
        data.get("idle_threshold"), DEFAULT_CONFIG["idle_threshold"], 0, 600
    )

    stop = data.get("auto_stop_time", DEFAULT_CONFIG["auto_stop_time"])
    if isinstance(stop, str):
        stop = stop.strip()
        if stop == "" or parse_hhmm(stop) is not None:
            result["auto_stop_time"] = stop

    result["input_sim_enabled"] = _as_bool(
        data.get("input_sim_enabled"), DEFAULT_CONFIG["input_sim_enabled"]
    )
    result["input_sim_chance"] = _as_float(
        data.get("input_sim_chance"), DEFAULT_CONFIG["input_sim_chance"], 0.0, 1.0
    )

    language = data.get("language")
    if language not in SUPPORTED_LANGUAGES:
        language = DEFAULT_CONFIG["language"]
    result["language"] = language

    result["idle_auto_enabled"] = _as_bool(
        data.get("idle_auto_enabled"), DEFAULT_CONFIG["idle_auto_enabled"]
    )
    result["idle_auto_seconds"] = _as_int(
        data.get("idle_auto_seconds"), DEFAULT_CONFIG["idle_auto_seconds"], 10, 3600
    )
    return result


def auto_idle_decision(enabled, idle_sec, threshold, running, auto_started):
    """根据键鼠空闲情况给出自动启停动作。

    返回 'start' / 'stop' / None。规则：
      - 功能关闭、空闲时间未知（<0）、或阈值非法时不动作；
      - 空闲达标且未运行 -> start；
      - 用户有操作且当前运行是由空闲自动触发的 -> stop；
      - 用户手动启动的运行不会被自动停止。
    """
    if not enabled or idle_sec < 0:
        return None
    try:
        threshold = int(threshold)
    except (TypeError, ValueError, OverflowError):
        return None
    if threshold <= 0:
        return None
    if idle_sec >= threshold:
        return "start" if not running else None
    # 用户正在操作：仅停止由空闲自动启动的会话
    if running and auto_started:
        return "stop"
    return None


# =============================================================================
# ICO 图标生成（纯 Python，无外部依赖）
# =============================================================================

def _generate_ico_bytes(size=32, r=76, g=175, b=80):
    """生成一个带圆形图案的 .ico 文件（字节数据）。
    使用 32-bit ARGB 格式，圆形外部为透明。
    """
    # BITMAPINFOHEADER (40 bytes)
    bih = struct.pack(
        "<IiiHHIIiiII",
        40,          # biSize
        size,         # biWidth
        size * 2,    # biHeight (双倍高度 — ICO 特有，包含 AND mask)
        1,            # biPlanes
        32,           # biBitCount
        0,            # biCompression (BI_RGB)
        0,            # biSizeImage (可为0)
        0, 0, 0, 0,   # 其余字段
    )

    # 像素数据（32-bit BGRA，自底向上）。4x 超采样做抗锯齿 + 轻微渐变/描边
    pixels = bytearray()
    center = (size - 1) / 2.0
    radius = size / 2.0 - 1.0
    supersample = 4

    # BMP 从底行到顶行
    for y in range(size - 1, -1, -1):
        for x in range(size):
            weight = 0.0
            sum_r = sum_g = sum_b = 0.0
            for sy in range(supersample):
                for sx in range(supersample):
                    px = x + (sx + 0.5) / supersample
                    py = y + (sy + 0.5) / supersample
                    dx = px - center
                    dy = py - center
                    dist = (dx * dx + dy * dy) ** 0.5
                    coverage = min(1.0, max(0.0, radius - dist + 0.5))
                    if coverage <= 0:
                        continue
                    # 左上略亮、右下略暗，外圈加描边
                    t = (dx + dy) / (2.0 * radius)
                    shade = 1.08 - 0.30 * (t + 1.0) / 2.0
                    if dist > radius - 1.2:
                        shade *= 0.75
                    sum_r += min(255, max(0, r * shade)) * coverage
                    sum_g += min(255, max(0, g * shade)) * coverage
                    sum_b += min(255, max(0, b * shade)) * coverage
                    weight += coverage

            if weight > 0:
                alpha = int(round(255 * weight / (supersample * supersample)))
                pixels.extend([
                    int(sum_b / weight),
                    int(sum_g / weight),
                    int(sum_r / weight),
                    alpha,
                ])
            else:
                pixels.extend([0, 0, 0, 0])

    # AND mask (1 bit per pixel, 4-byte aligned per row)
    and_row_bytes = (size + 7) // 8
    and_row_padded = (and_row_bytes + 3) // 4 * 4
    and_mask = bytearray(and_row_padded * size)  # 全0 = 所有像素为屏幕像素

    image_data = bih + bytes(pixels) + bytes(and_mask)

    # ICO 目录项 (16 bytes)
    data_offset = 6 + 16  # header + 1 entry
    entry = struct.pack(
        "<BBBBHHII",
        size if size < 256 else 0,  # width
        size if size < 256 else 0,  # height
        0,                            # palette
        0,                            # reserved
        1,                            # color planes
        32,                           # bits per pixel
        len(image_data),              # data size
        data_offset,                  # data offset
    )

    # ICO 头 (6 bytes)
    header = struct.pack("<HHH", 0, 1, 1)  # reserved, type=ICO, count=1

    return header + entry + image_data


def _create_temp_ico(color=(76, 175, 80)):
    """创建临时 .ico 文件并返回路径。应用退出时自动清理。"""
    ico_bytes = _generate_ico_bytes(size=32, r=color[0], g=color[1], b=color[2])
    fd, path = tempfile.mkstemp(suffix=".ico", prefix="switcher_")
    with os.fdopen(fd, "wb") as f:
        f.write(ico_bytes)
    atexit.register(lambda: _safe_unlink(path))
    return path


def _safe_unlink(path):
    """安全删除临时文件。"""
    try:
        os.unlink(path)
    except OSError:
        pass

# =============================================================================
# Windows API 类型与常量
# =============================================================================

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.windll.dwmapi
shell32 = ctypes.windll.shell32

# --- 窗口操作 ---
SW_RESTORE = 9
SW_SHOW = 5
VK_MENU = 0x12
VK_NEXT = 0x22   # PageDown
VK_DOWN = 0x28   # Down arrow
KEYEVENTF_KEYUP = 0x0002
DWMWA_CLOAKED = 14

# --- SendInput 键盘模拟 ---
INPUT_KEYBOARD = 1

class KEYBDINPUT_S(Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", UINT_PTR),
    ]


# INPUT = DWORD type + 4 字节对齐填充（仅 64 位）+ 32/24 字节 union。
# 必须与 Win32 的 sizeof(INPUT) 一致：x64=40，x86=28，否则 SendInput 直接失败。
if ctypes.sizeof(ctypes.c_void_p) == 8:
    class INPUT_S(Structure):
        _fields_ = [
            ("type", wintypes.DWORD),
            ("_pad0", wintypes.DWORD),
            ("ki", KEYBDINPUT_S),
            ("_pad1", ctypes.c_byte * 8),
        ]
else:
    class INPUT_S(Structure):
        _fields_ = [
            ("type", wintypes.DWORD),
            ("ki", KEYBDINPUT_S),
            ("_pad1", ctypes.c_byte * 8),
        ]

user32.SendInput.argtypes = [wintypes.UINT, POINTER(INPUT_S), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT

# --- 系统托盘 ---
NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIM_SETVERSION = 4
NIF_MESSAGE = 1
NIF_ICON = 2
NIF_TIP = 4
NIF_STATE = 8
NIF_INFO = 0x10
NIIF_INFO = 1
NIIF_NONE = 0

# --- 窗口子类化 ---
GWLP_WNDPROC = -4
WM_USER = 0x0400
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_LBUTTONDBLCLK = 0x0203
WM_TASKBARCREATED = 0  # 通过 RegisterWindowMessage 获取
WM_DESTROY = 0x0002

# 自定义消息 ID
WM_TRAY_CALLBACK = WM_USER + 100

# --- 弹出菜单 ---
TPM_LEFTALIGN = 0
TPM_RIGHTBUTTON = 2
TPM_BOTTOMALIGN = 0
TPM_TOPALIGN = 0
TPM_RETURNCMD = 0x100  # 让 TrackPopupMenu 返回选中的菜单项 ID

# =============================================================================
# Windows API 结构体
# =============================================================================

class POINT(Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class NOTIFYICONDATAW(Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", wintypes.BYTE * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


# =============================================================================
# WinAPI 函数签名
# =============================================================================

# 系统托盘
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL

# 窗口子类化（LONG_PTR 在 64 位系统为 c_longlong，32 位为 c_long）
# SetWindowLongPtrW 第三个参数用 c_void_p 以接受函数指针
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
user32.SetWindowLongPtrW.restype = LONG_PTR

user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = LONG_PTR

user32.CallWindowProcW.argtypes = [LONG_PTR, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.CallWindowProcW.restype = LONG_PTR

user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND

# 窗口枚举与操作
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL

user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int

user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int

user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL

user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL

user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND

user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL

# DWM 隐藏窗口检测
dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

# 图标加载
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.LoadImageW.restype = wintypes.HICON

user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010

# 鼠标位置
user32.GetCursorPos.argtypes = [POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL

# 弹出菜单
user32.CreatePopupMenu.argtypes = []
user32.CreatePopupMenu.restype = wintypes.HMENU

user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, UINT_PTR, wintypes.LPCWSTR]
user32.AppendMenuW.restype = wintypes.BOOL

user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
user32.TrackPopupMenu.restype = wintypes.BOOL

user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.DestroyMenu.restype = wintypes.BOOL

user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.BOOL]
user32.SetMenuDefaultItem.restype = wintypes.BOOL

MF_STRING = 0
MF_SEPARATOR = 0x800
MF_DEFAULT = 0x1000
MF_GRAYED = 1

# 获取顶层窗口 (用于弹出菜单定位)
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

# SendMessage
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = LONG_PTR

WM_NULL = 0

# --- 用户空闲检测 ---
class LASTINPUTINFO(Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]

user32.GetLastInputInfo.argtypes = [POINTER(LASTINPUTINFO)]
user32.GetLastInputInfo.restype = wintypes.BOOL

kernel32.GetTickCount.argtypes = []
kernel32.GetTickCount.restype = wintypes.DWORD

kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE

# =============================================================================
# 窗口管理器
# =============================================================================

class WindowManager:
    """封装所有 Windows 窗口枚举与切换操作。"""

    @staticmethod
    def is_window_cloaked(hwnd):
        """检查窗口是否为 Win8+ 隐藏窗口（不可见的 UWP 应用）。"""
        cloaked = ctypes.c_int(0)
        result = dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_CLOAKED, byref(cloaked), sizeof(cloaked)
        )
        return result == 0 and cloaked.value != 0

    @staticmethod
    def enum_visible_windows():
        """枚举当前所有可见且有标题的顶层窗口。
        返回: [(hwnd, title), ...]
        """
        windows = []
        current_pid = os.getpid()

        def callback(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            if WindowManager.is_window_cloaked(hwnd):
                return True
            title_len = user32.GetWindowTextLengthW(hwnd)
            if title_len == 0:
                return True
            buf = ctypes.create_unicode_buffer(title_len + 1)
            user32.GetWindowTextW(hwnd, buf, title_len + 1)
            title = buf.value.strip()
            if not title:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, byref(pid))
            if pid.value == current_pid:
                return True
            windows.append((hwnd, title))
            return True

        user32.EnumWindows(WNDENUMPROC(callback), 0)
        return windows

    @staticmethod
    def get_idle_seconds():
        """获取用户最后一次输入（键盘/鼠标）距今的秒数。
        返回 -1 表示无法获取。
        """
        lii = LASTINPUTINFO()
        lii.cbSize = sizeof(LASTINPUTINFO)
        if not user32.GetLastInputInfo(byref(lii)):
            return -1
        tick = kernel32.GetTickCount()
        idle_ms = tick - lii.dwTime
        # 处理 tick 回绕（系统运行超过 49.7 天）
        if idle_ms < 0:
            idle_ms = 0
        return idle_ms // 1000

    @staticmethod
    def simulate_key_press(vk_code):
        """使用 SendInput 模拟一次按键（按下 + 释放）。"""
        inp_down = INPUT_S()
        inp_down.type = INPUT_KEYBOARD
        inp_down.ki.wVk = vk_code
        inp_down.ki.dwFlags = 0

        inp_up = INPUT_S()
        inp_up.type = INPUT_KEYBOARD
        inp_up.ki.wVk = vk_code
        inp_up.ki.dwFlags = KEYEVENTF_KEYUP

        inputs = (INPUT_S * 2)(inp_down, inp_up)
        sent = user32.SendInput(2, inputs, ctypes.sizeof(INPUT_S))
        if sent != 2:
            log.warning(
                "SendInput failed: sent=%d/2, error=%d",
                sent, ctypes.get_last_error()
            )

    @staticmethod
    def simulate_scroll_action():
        """随机模拟一次滚动操作：PageDown 或连续 Down 方向键。"""
        roll = random.random()
        if roll < 0.6:
            # 60%: 按一次 PageDown
            WindowManager.simulate_key_press(VK_NEXT)
            log.debug("Input: PageDown")
        elif roll < 0.9:
            # 30%: 连续按几次 Down
            times = random.randint(2, 5)
            for i in range(times):
                WindowManager.simulate_key_press(VK_DOWN)
                time.sleep(random.uniform(0.05, 0.15))
            log.debug("Input: Down x%d", times)
        else:
            # 10%: 不操作
            log.debug("Input: none")

    @staticmethod
    def get_foreground_window():
        """获取当前前台窗口句柄。"""
        return user32.GetForegroundWindow()

    @staticmethod
    def switch_to_window(hwnd):
        """切换到指定窗口。
        使用 AttachThreadInput 获取前台切换权限，
        并先还原最小化的窗口。
        """
        # 还原最小化窗口
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.05)

        # 获取当前前台线程并附加输入
        fg_hwnd = user32.GetForegroundWindow()
        current_thread = kernel32.GetCurrentThreadId()
        fg_thread = user32.GetWindowThreadProcessId(fg_hwnd, None)

        if fg_thread and fg_thread != current_thread:
            user32.AttachThreadInput(current_thread, fg_thread, True)
            user32.SetForegroundWindow(hwnd)
            user32.AttachThreadInput(current_thread, fg_thread, False)
        else:
            user32.SetForegroundWindow(hwnd)


# =============================================================================
# 配置管理
# =============================================================================

class Config:
    """持久化配置，以 JSON 文件保存在脚本同目录。"""

    DEFAULT = DEFAULT_CONFIG

    def __init__(self, path=None):
        if path is None:
            try:
                script_dir = Path(sys.argv[0]).parent.resolve()
            except Exception:
                script_dir = Path.cwd()
            path = script_dir / "switcher_config.json"
        self.path = Path(path)
        self.data = dict(self.DEFAULT)
        self.load()

    def load(self):
        """从文件加载配置；非法或缺失的值回退到默认值。"""
        if not self.path.exists():
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            self.data = normalize_config(loaded)
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
            log.warning("Failed to load config %s: %s", self.path, exc)

    def save(self):
        """将配置归一化后写入文件。"""
        self.data = normalize_config(self.data)
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            log.warning("Failed to save config %s: %s", self.path, exc)

    @property
    def min_interval(self):
        return self.data["min_interval"]

    @property
    def max_interval(self):
        return self.data["max_interval"]

    @property
    def burst_enabled(self):
        return self.data["burst_enabled"]

    @property
    def burst_chance(self):
        return self.data["burst_chance"]

    @property
    def idle_threshold(self):
        return self.data["idle_threshold"]

    @property
    def auto_stop_time(self):
        return self.data["auto_stop_time"]

    @property
    def input_sim_enabled(self):
        return self.data["input_sim_enabled"]

    @property
    def input_sim_chance(self):
        return self.data["input_sim_chance"]

    @property
    def language(self):
        return self.data["language"]

    @property
    def idle_auto_enabled(self):
        return self.data["idle_auto_enabled"]

    @property
    def idle_auto_seconds(self):
        return self.data["idle_auto_seconds"]


# =============================================================================
# 切换引擎
# =============================================================================

class SwitcherEngine:
    """后台线程执行的窗口切换引擎。"""

    def __init__(self, config: Config):
        self.config = config
        self.running = False
        self._stop_event = threading.Event()
        self._thread = None
        self._last_hwnd = None
        self._lock = threading.Lock()          # 保护 _last_hwnd
        self._switch_lock = threading.Lock()   # 串行化切换，避免并发
        self._auto_stop_triggered_date = None  # 记录触发过的日期
        self._notify_stop_cb = None  # 自动停止时的托盘更新回调

    def set_stop_callback(self, callback):
        """设置自动停止时的回调函数（用于更新托盘图标）。"""
        self._notify_stop_cb = callback

    def start(self):
        """启动切换线程。"""
        if self.running:
            return
        log.info("Switcher started")
        self.running = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="switcher-thread"
        )
        self._thread.start()

    def stop(self):
        """停止切换线程；从切换线程内部调用时不会自我 join。"""
        if not self.running:
            return
        log.info("Switcher stopped")
        self.running = False
        self._stop_event.set()
        thread = self._thread
        if thread and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=2.0)

    def switch_now(self):
        """立即执行一次窗口切换；运行中也可调用，且与自动切换串行执行。"""
        with self._switch_lock:
            self._switch_once()

    def _run(self):
        """切换线程主循环 — 随机间隔 + 随机连切 + 空闲检测 + 自动停止。"""
        while not self._stop_event.is_set():
            try:
                if self._check_auto_stop():
                    break
                with self._switch_lock:
                    self._do_switch_cycle()
            except Exception:
                log.exception("Switch cycle error")

            wait = random.uniform(
                self.config.min_interval,
                self.config.max_interval,
            )
            self._stop_event.wait(wait)

    def _check_auto_stop(self):
        """检查是否到达每日自动停止时间，返回本次是否已触发。"""
        stop_text = self.config.auto_stop_time
        parsed = parse_hhmm(stop_text)
        if parsed is None:
            return False  # 配置为空或格式非法：功能关闭

        from datetime import datetime, date
        now = datetime.now()
        target_time = now.replace(
            hour=parsed[0], minute=parsed[1], second=0, microsecond=0
        )

        # 只在到达后的 5 分钟窗口内触发（防止长间隔等待期间漏检）
        if now < target_time or (now - target_time).total_seconds() > 300:
            return False

        today = date.today()
        if self._auto_stop_triggered_date == today:
            return False

        self._auto_stop_triggered_date = today
        log.info("Auto-stop triggered at %s", stop_text)
        self.stop()

        # 通知托盘更新（通过 after 回调切回主线程）
        if self._notify_stop_cb:
            try:
                self._notify_stop_cb()
            except Exception:
                log.exception("Auto-stop callback failed")
        return True

    def _do_switch_cycle(self):
        """执行一次切换周期（可能包含连切）。"""
        if self._stop_event.is_set():
            return

        should_burst = (
            self.config.burst_enabled
            and random.random() < self.config.burst_chance
        )

        if should_burst:
            times = random.randint(2, 3)
            for i in range(times):
                if self._stop_event.is_set():
                    return
                self._switch_once()
                if i < times - 1:
                    self._stop_event.wait(random.uniform(0.5, 1.5))
        else:
            self._switch_once()

    def _switch_once(self):
        """执行一次窗口切换（含空闲检测）。"""
        # 空闲检测：如果用户最近有操作，跳过本次切换
        threshold = self.config.idle_threshold
        if threshold > 0:
            idle_sec = WindowManager.get_idle_seconds()
            if 0 <= idle_sec < threshold:
                log.debug("Idle skip: user active %ds ago", idle_sec)
                return  # 用户正在操作，不切

        windows = WindowManager.enum_visible_windows()
        if not windows:
            log.debug("No visible windows found")
            return

        fg = WindowManager.get_foreground_window()
        candidates = windows
        if len(windows) > 1 and fg:
            candidates = [(h, t) for h, t in windows if h != fg]
            if not candidates:
                candidates = windows

        target_hwnd, target_title = random.choice(candidates)

        with self._lock:
            if len(candidates) > 1 and target_hwnd == self._last_hwnd:
                others = [(h, t) for h, t in candidates if h != self._last_hwnd]
                if others:
                    target_hwnd, target_title = random.choice(others)
            self._last_hwnd = target_hwnd

        log.debug("Switched to: %s (hwnd=%s)", target_title, target_hwnd)
        WindowManager.switch_to_window(target_hwnd)

        # 键盘模拟：切过去后随机按几下，看起来像在浏览
        if self.config.input_sim_enabled and random.random() < self.config.input_sim_chance:
            time.sleep(0.3)  # 等窗口完全前台化
            WindowManager.simulate_scroll_action()


# =============================================================================
# 系统托盘应用（ctypes Shell_NotifyIcon + tkinter 消息泵）
# =============================================================================

# 全局 WndProc 回调类型
WNDPROC_TYPE = ctypes.WINFUNCTYPE(
    LONG_PTR, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class TrayApp:
    """系统托盘应用程序。
    使用 Shell_NotifyIcon 创建托盘图标，
    通过子类化 tkinter 的窗口过程处理托盘消息。
    """

    # Win32 菜单命令 ID
    CMD_START = 1001
    CMD_STOP = 1002
    CMD_SETTINGS = 1003
    CMD_SWITCH_NOW = 1004
    CMD_EXIT = 1005
    CMD_LANGUAGE = 1006
    CMD_AUTO_IDLE = 1007

    def __init__(self):
        self._tk, self._messagebox, self._ttk = _load_tk()
        self.config = Config()
        self.engine = SwitcherEngine(self.config)
        self._lang = self.config.language

        def _on_auto_stop():
            self._idle_auto_started = False
            self._update_tray()
            self._show_balloon(
                self._t("app_name"),
                self._t("balloon_auto_stop", time=self.config.auto_stop_time),
            )
        self.engine.set_stop_callback(lambda: self._root.after(0, _on_auto_stop))
        self._running = True

        # 空闲自动启停状态（仅由空闲逻辑自动启动的会话才会被自动停止）
        self._idle_auto_started = False
        self._idle_monitor_stop = threading.Event()
        self._idle_monitor_thread = None

        # 创建图标文件
        self._ico_green = _create_temp_ico((76, 175, 80))
        self._ico_gray = _create_temp_ico((158, 158, 158))

        # 托盘数据
        self._nid = NOTIFYICONDATAW()
        self._tray_added = False

        # tkinter 根窗口（隐藏，仅用于消息泵）
        self._root = self._tk.Tk()
        self._root.withdraw()
        self._root.title("WindowSwitcher_TrayHost")
        self._root.protocol("WM_DELETE_WINDOW", lambda: None)  # 禁用关闭按钮

        # 强制创建窗口句柄
        self._root.update_idletasks()

    def _t(self, key, **kwargs):
        """按当前界面语言取文案。"""
        return tr(key, self._lang, **kwargs)

    def _set_language(self, lang):
        """切换界面语言：持久化、刷新托盘，并重建已打开的设置窗口。"""
        if lang not in SUPPORTED_LANGUAGES or lang == self._lang:
            return
        self._lang = lang
        self.config.data["language"] = lang
        self.config.save()
        self._update_tray()
        # 设置窗口开着时重建，让文案立即刷新
        settings = getattr(self, "_settings_window", None)
        if settings is not None:
            try:
                if settings.winfo_exists():
                    settings.destroy()
            except Exception:
                pass
            self._settings_window = None
            self._root.after(120, self._on_settings)
        log.info("Interface language switched to %s", lang)

    def _idle_monitor_loop(self):
        """常驻监控：键鼠空闲达标自动开始，用户恢复操作自动停止。"""
        while not self._idle_monitor_stop.wait(2.0):
            try:
                if not self.config.idle_auto_enabled:
                    continue
                idle_sec = WindowManager.get_idle_seconds()
                action = auto_idle_decision(
                    self.config.idle_auto_enabled,
                    idle_sec,
                    self.config.idle_auto_seconds,
                    self.engine.running,
                    self._idle_auto_started,
                )
                if action == "start":
                    # 回到主线程执行，避免跨线程操作 tkinter/引擎状态
                    self._root.after(0, self._apply_idle_auto_start)
                elif action == "stop":
                    self._root.after(0, self._apply_idle_auto_stop)
            except Exception:
                log.exception("Idle monitor error")

    def _apply_idle_auto_start(self):
        """空闲达标：自动开始切换并刷新托盘。"""
        if self.engine.running:
            return
        self._idle_auto_started = True
        self.engine.start()
        self._update_tray()
        self._show_balloon(self._t("app_name"), self._t("balloon_idle_auto_started"))
        log.info("Idle auto-start triggered (idle>=%ds)", self.config.idle_auto_seconds)

    def _apply_idle_auto_stop(self):
        """用户恢复操作：自动停止由空闲触发的切换。"""
        if not self.engine.running or not self._idle_auto_started:
            return
        self.engine.stop()
        self._idle_auto_started = False
        self._update_tray()
        self._show_balloon(self._t("app_name"), self._t("balloon_idle_auto_stopped"))
        log.info("Idle auto-stop triggered (user active)")

    def set_idle_auto_enabled(self, enabled):
        """手动开关自动启停；关闭时若为空闲触发的运行则一并停止。"""
        enabled = _as_bool(enabled, False)
        self.config.data["idle_auto_enabled"] = enabled
        self.config.save()
        if not enabled and self._idle_auto_started and self.engine.running:
            self._apply_idle_auto_stop()
        log.info("Idle auto-start %s", "enabled" if enabled else "disabled")

    def run(self):
        """启动托盘应用（阻塞主线程）。"""
        # 获取 HWND
        self._hwnd = self._get_tk_hwnd()
        if not self._hwnd:
            print("错误: 无法获取 tkinter 窗口句柄", file=sys.stderr)
            return

        # 注册 TaskbarCreated 消息
        global WM_TASKBARCREATED
        WM_TASKBARCREATED = user32.RegisterWindowMessageW("TaskbarCreated")

        # 子类化窗口过程
        self._original_wndproc = user32.GetWindowLongPtrW(self._hwnd, GWLP_WNDPROC)
        self._new_wndproc = WNDPROC_TYPE(self._wnd_proc)
        user32.SetWindowLongPtrW(self._hwnd, GWLP_WNDPROC, self._new_wndproc)

        # 添加托盘图标
        self._add_tray_icon(active=False)

        # 启动空闲自动启停监控（常驻，随进程存活）
        self._idle_monitor_thread = threading.Thread(
            target=self._idle_monitor_loop, daemon=True, name="idle-monitor"
        )
        self._idle_monitor_thread.start()

        # 启动消息循环
        try:
            self._root.mainloop()
        except KeyboardInterrupt:
            pass
        finally:
            self._cleanup()

    def _get_tk_hwnd(self):
        """获取 tkinter 根窗口的原生 HWND。"""
        try:
            # tkinter 的 frame() 返回十六进制字符串格式的 HWND
            hwnd_str = self._root.frame()
            if hwnd_str:
                return wintypes.HWND(int(hwnd_str, 16))
        except Exception:
            pass
        # 备用方案：通过窗口标题查找
        try:
            hwnd = user32.FindWindowW(None, "WindowSwitcher_TrayHost")
            if hwnd:
                return hwnd
        except Exception:
            pass
        return None

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        """自定义窗口过程 — 处理托盘回调消息。"""
        if msg == WM_TRAY_CALLBACK:
            evt = lparam & 0xFFFF
            if evt == WM_RBUTTONUP:
                self._show_popup_menu()
            elif evt == WM_LBUTTONUP:
                self._on_tray_click()
            return 0
        elif msg == WM_TASKBARCREATED:
            # 资源管理器重启后重新创建托盘图标
            self._add_tray_icon(active=self.engine.running)
            return 0
        elif msg == WM_DESTROY:
            self._cleanup()
            return 0

        # 调用原始窗口过程
        return user32.CallWindowProcW(
            self._original_wndproc, hwnd, msg, wparam, lparam
        )

    def _add_tray_icon(self, active=False):
        """添加或更新托盘图标。"""
        icon_path = self._ico_green if active else self._ico_gray
        hicon = user32.LoadImageW(None, icon_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
        if not hicon:
            # 如果 32x32 加载失败，尝试系统默认小图标尺寸
            hicon = user32.LoadImageW(None, icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)

        tip_text = self._t("tray_running" if active else "tray_stopped")

        self._nid = NOTIFYICONDATAW()
        self._nid.cbSize = sizeof(NOTIFYICONDATAW)
        self._nid.hWnd = self._hwnd
        self._nid.uID = 1
        self._nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        self._nid.uCallbackMessage = WM_TRAY_CALLBACK
        self._nid.hIcon = hicon or 0
        self._nid.szTip = tip_text
        self._nid.dwState = 0
        self._nid.dwStateMask = 0

        if self._tray_added:
            shell32.Shell_NotifyIconW(NIM_MODIFY, byref(self._nid))
        else:
            shell32.Shell_NotifyIconW(NIM_ADD, byref(self._nid))
            self._tray_added = True

        # 通知托盘使用新版 API（Win2K+）
        self._nid.uTimeoutOrVersion = 4  # NOTIFYICON_VERSION_4
        shell32.Shell_NotifyIconW(NIM_SETVERSION, byref(self._nid))

    def _update_tray(self):
        """根据引擎状态更新托盘图标外观。"""
        icon_path = self._ico_green if self.engine.running else self._ico_gray
        hicon = user32.LoadImageW(None, icon_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
        if not hicon:
            hicon = user32.LoadImageW(None, icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)

        tip_text = self._t("tray_running" if self.engine.running else "tray_stopped")

        self._nid.hIcon = hicon or 0
        self._nid.szTip = tip_text
        self._nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        shell32.Shell_NotifyIconW(NIM_MODIFY, byref(self._nid))

    def _show_balloon(self, title, message):
        """弹出托盘气泡提示。"""
        if not self._tray_added or not self._hwnd:
            return
        self._nid.uFlags = NIF_INFO
        self._nid.dwInfoFlags = NIIF_INFO
        self._nid.szInfoTitle = title
        self._nid.szInfo = message
        self._nid.uTimeoutOrVersion = 3000  # 3 秒
        shell32.Shell_NotifyIconW(NIM_MODIFY, byref(self._nid))
        self._nid.uTimeoutOrVersion = 4  # 恢复版本号，避免影响后续 NIM_SETVERSION

    def _show_popup_menu(self):
        """在光标位置显示 Win32 右键弹出菜单。"""
        running = self.engine.running

        # 创建弹出菜单
        menu = user32.CreatePopupMenu()

        if running:
            user32.AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, self._t("menu_start"))
            user32.AppendMenuW(menu, MF_STRING, self.CMD_STOP, self._t("menu_stop"))
        else:
            user32.AppendMenuW(menu, MF_STRING, self.CMD_START, self._t("menu_start"))
            user32.AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, self._t("menu_stop"))
        user32.AppendMenuW(menu, MF_STRING, self.CMD_SWITCH_NOW, self._t("menu_switch_now"))

        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, self.CMD_SETTINGS, self._t("menu_settings"))
        auto_idle_key = "menu_auto_idle_on" if self.config.idle_auto_enabled else "menu_auto_idle_off"
        user32.AppendMenuW(menu, MF_STRING, self.CMD_AUTO_IDLE, self._t(auto_idle_key))
        user32.AppendMenuW(menu, MF_STRING, self.CMD_LANGUAGE, self._t("menu_language"))
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)

        status_text = self._t("menu_status_running" if running else "menu_status_stopped")
        user32.AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, status_text)
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, self.CMD_EXIT, self._t("menu_exit"))

        # 设置默认项
        user32.SetMenuDefaultItem(menu, self.CMD_STOP if running else self.CMD_START, False)

        # 获取光标位置
        pt = POINT()
        user32.GetCursorPos(byref(pt))

        # 确保窗口能接收菜单消息
        user32.SetForegroundWindow(self._hwnd)

        # 显示并跟踪菜单
        cmd = user32.TrackPopupMenu(
            menu,
            TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON | TPM_RETURNCMD,
            pt.x, pt.y,
            0,        # 保留参数
            self._hwnd,
            None,     # 不限制矩形
        )

        user32.DestroyMenu(menu)

        # 处理菜单选择
        self._handle_menu_cmd(cmd)

        # 恢复消息状态
        user32.SendMessageW(self._hwnd, WM_NULL, 0, 0)

    def _handle_menu_cmd(self, cmd):
        """处理弹出菜单的命令。"""
        if cmd == self.CMD_START:
            self._on_start()
        elif cmd == self.CMD_STOP:
            self._on_stop()
        elif cmd == self.CMD_SWITCH_NOW:
            self._on_switch_now()
        elif cmd == self.CMD_SETTINGS:
            # 使用 after 延迟执行，避免阻塞菜单消息循环
            self._root.after(100, self._on_settings)
        elif cmd == self.CMD_LANGUAGE:
            # 在 zh / en 之间切换
            self._set_language("en" if self._lang == "zh" else "zh")
        elif cmd == self.CMD_AUTO_IDLE:
            self.set_idle_auto_enabled(not self.config.idle_auto_enabled)
        elif cmd == self.CMD_EXIT:
            self._root.after(100, self._on_exit)

    def _on_tray_click(self):
        """左键点击托盘图标 — 立即切换一次窗口。"""
        t = threading.Thread(target=self._switch_now_thread, daemon=True)
        t.start()

    def _switch_now_thread(self):
        """在后台线程执行立即切换。"""
        self.engine.switch_now()

    def _on_start(self):
        """开始切换（手动；空闲自动启停不会自动停止手动会话）。"""
        self._idle_auto_started = False
        self.engine.start()
        self._update_tray()
        self._show_balloon(self._t("app_name"), self._t("balloon_started"))

    def _on_stop(self):
        """停止切换（手动）。"""
        self.engine.stop()
        self._idle_auto_started = False
        self._update_tray()
        self._show_balloon(self._t("app_name"), self._t("balloon_stopped"))

    def _on_switch_now(self):
        """手动触发一次切换。"""
        t = threading.Thread(target=self.engine.switch_now, daemon=True)
        t.start()

    def _on_settings(self):
        """打开统一设置窗口（单个表单，替代连续弹窗）。"""
        existing = getattr(self, "_settings_window", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return
            except Exception:
                pass

        tk, ttk = self._tk, self._ttk
        dialog = tk.Toplevel(self._root)
        self._settings_window = dialog
        dialog.title(self._t("settings_title"))
        dialog.resizable(False, False)
        dialog.attributes("-topmost", True)
        try:
            dialog.iconbitmap(self._ico_green)
        except Exception:
            pass

        width, height = 470, 545
        screen_w = dialog.winfo_screenwidth()
        screen_h = dialog.winfo_screenheight()
        dialog.geometry("%dx%d+%d+%d" % (
            width, height, (screen_w - width) // 2, (screen_h - height) // 2
        ))

        font_name = UI_FONT.get(self._lang, UI_FONT["zh"])
        style = ttk.Style(dialog)
        style.configure("TLabel", font=(font_name, 10))
        style.configure("TButton", font=(font_name, 10), padding=5)
        style.configure("TCheckbutton", font=(font_name, 10))
        style.configure("TRadiobutton", font=(font_name, 10))
        style.configure("TLabelframe.Label", font=(font_name, 10, "bold"))

        cfg = self.config
        v_min = tk.IntVar(value=cfg.min_interval)
        v_max = tk.IntVar(value=cfg.max_interval)
        v_burst = tk.BooleanVar(value=cfg.burst_enabled)
        v_burst_pct = tk.IntVar(value=round(cfg.burst_chance * 100))
        v_idle = tk.IntVar(value=cfg.idle_threshold)
        v_stop = tk.StringVar(value=cfg.auto_stop_time)
        v_sim = tk.BooleanVar(value=cfg.input_sim_enabled)
        v_sim_pct = tk.IntVar(value=round(cfg.input_sim_chance * 100))
        v_lang = tk.StringVar(value=self._lang)
        v_auto_idle = tk.BooleanVar(value=cfg.idle_auto_enabled)
        v_auto_idle_sec = tk.IntVar(value=cfg.idle_auto_seconds)
        burst_label = tk.StringVar(value="%d%%" % v_burst_pct.get())
        sim_label = tk.StringVar(value="%d%%" % v_sim_pct.get())

        host = ttk.Frame(dialog, padding=14)
        host.pack(fill="both", expand=True)

        def add_scale(parent, row, text, var, label_var):
            ttk.Label(parent, text=text).grid(row=row, column=0, sticky="w", pady=4)
            ttk.Scale(
                parent, from_=0, to=100, orient="horizontal",
                variable=var, length=210,
                command=lambda value: label_var.set("%d%%" % int(float(value))),
            ).grid(row=row, column=1, sticky="w", pady=4)
            ttk.Label(parent, textvariable=label_var, width=5).grid(
                row=row, column=2, sticky="w", pady=4
            )

        frame_rhythm = ttk.LabelFrame(host, text=self._t("group_rhythm"), padding=10)
        frame_rhythm.pack(fill="x", pady=(0, 10))
        ttk.Label(frame_rhythm, text=self._t("label_min")).grid(
            row=0, column=0, sticky="w", pady=4)
        ttk.Spinbox(frame_rhythm, from_=10, to=3600, textvariable=v_min, width=8).grid(
            row=0, column=1, sticky="w", pady=4
        )
        ttk.Label(frame_rhythm, text=self._t("label_seconds")).grid(
            row=0, column=2, sticky="w", pady=4)
        ttk.Label(frame_rhythm, text=self._t("label_max")).grid(
            row=1, column=0, sticky="w", pady=4)
        ttk.Spinbox(frame_rhythm, from_=10, to=3600, textvariable=v_max, width=8).grid(
            row=1, column=1, sticky="w", pady=4
        )
        ttk.Label(frame_rhythm, text=self._t("label_seconds")).grid(
            row=1, column=2, sticky="w", pady=4)
        ttk.Checkbutton(
            frame_rhythm, text=self._t("label_burst"), variable=v_burst
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 2))
        add_scale(frame_rhythm, 3, self._t("label_burst_chance"), v_burst_pct, burst_label)

        frame_smart = ttk.LabelFrame(host, text=self._t("group_smart"), padding=10)
        frame_smart.pack(fill="x", pady=(0, 10))
        ttk.Label(frame_smart, text=self._t("label_idle")).grid(
            row=0, column=0, sticky="w", pady=4)
        ttk.Spinbox(frame_smart, from_=0, to=600, textvariable=v_idle, width=8).grid(
            row=0, column=1, sticky="w", pady=4
        )
        ttk.Label(frame_smart, text=self._t("label_idle_hint")).grid(
            row=0, column=2, sticky="w", pady=4
        )
        ttk.Label(frame_smart, text=self._t("label_auto_stop")).grid(
            row=1, column=0, sticky="w", pady=4)
        ttk.Entry(frame_smart, textvariable=v_stop, width=10).grid(
            row=1, column=1, sticky="w", pady=4
        )
        ttk.Label(frame_smart, text=self._t("label_auto_stop_hint")).grid(
            row=1, column=2, sticky="w", pady=4
        )
        ttk.Checkbutton(
            frame_smart, text=self._t("label_sim"), variable=v_sim
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 2))
        add_scale(frame_smart, 3, self._t("label_sim_chance"), v_sim_pct, sim_label)

        ttk.Label(frame_smart, text=self._t("label_language")).grid(
            row=4, column=0, sticky="w", pady=(8, 2))
        lang_row = ttk.Frame(frame_smart)
        lang_row.grid(row=4, column=1, columnspan=2, sticky="w", pady=(8, 2))
        ttk.Radiobutton(
            lang_row, text=self._t("lang_zh"), variable=v_lang, value="zh"
        ).pack(side="left", padx=(0, 12))
        ttk.Radiobutton(
            lang_row, text=self._t("lang_en"), variable=v_lang, value="en"
        ).pack(side="left")

        frame_auto = ttk.LabelFrame(host, text=self._t("group_auto_idle"), padding=10)
        frame_auto.pack(fill="x", pady=(0, 10))
        ttk.Checkbutton(
            frame_auto, text=self._t("label_auto_idle_enabled"), variable=v_auto_idle
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(2, 4))
        ttk.Label(frame_auto, text=self._t("label_auto_idle_seconds")).grid(
            row=1, column=0, sticky="w", pady=4)
        ttk.Spinbox(frame_auto, from_=10, to=3600, textvariable=v_auto_idle_sec, width=8).grid(
            row=1, column=1, sticky="w", pady=4)
        ttk.Label(frame_auto, text=self._t("label_seconds")).grid(
            row=1, column=2, sticky="w", pady=4)
        ttk.Label(frame_auto, text=self._t("label_auto_idle_hint")).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(2, 2))

        def restore_defaults():
            defaults = DEFAULT_CONFIG
            v_min.set(defaults["min_interval"])
            v_max.set(defaults["max_interval"])
            v_burst.set(defaults["burst_enabled"])
            v_burst_pct.set(round(defaults["burst_chance"] * 100))
            v_idle.set(defaults["idle_threshold"])
            v_stop.set(defaults["auto_stop_time"])
            v_sim.set(defaults["input_sim_enabled"])
            v_sim_pct.set(round(defaults["input_sim_chance"] * 100))
            v_lang.set(defaults["language"])
            v_auto_idle.set(defaults["idle_auto_enabled"])
            v_auto_idle_sec.set(defaults["idle_auto_seconds"])
            burst_label.set("%d%%" % v_burst_pct.get())
            sim_label.set("%d%%" % v_sim_pct.get())

        def on_save():
            stop_text = v_stop.get().strip()
            if stop_text and parse_hhmm(stop_text) is None:
                self._messagebox.showerror(
                    self._t("error_settings"), self._t("error_bad_time"),
                    parent=dialog,
                )
                return
            new_lang = v_lang.get()
            if new_lang not in SUPPORTED_LANGUAGES:
                new_lang = self._lang
            self.config.data = normalize_config({
                "min_interval": v_min.get(),
                "max_interval": v_max.get(),
                "burst_enabled": v_burst.get(),
                "burst_chance": v_burst_pct.get() / 100.0,
                "idle_threshold": v_idle.get(),
                "auto_stop_time": stop_text,
                "input_sim_enabled": v_sim.get(),
                "input_sim_chance": v_sim_pct.get() / 100.0,
                "language": new_lang,
                "idle_auto_enabled": v_auto_idle.get(),
                "idle_auto_seconds": v_auto_idle_sec.get(),
            })
            self.config.save()
            dialog.destroy()
            # 关闭自动启停时，若当前为空闲触发的运行则立即停止
            if not self.config.idle_auto_enabled and self._idle_auto_started:
                self._apply_idle_auto_stop()
            # 语言变化后即时刷新（此时设置窗口已销毁，不会重建）
            if new_lang != self._lang:
                self._set_language(new_lang)

        buttons = ttk.Frame(host)
        buttons.pack(fill="x", pady=(4, 0))
        ttk.Button(buttons, text=self._t("button_restore"), command=restore_defaults).pack(side="left")
        ttk.Button(buttons, text=self._t("button_cancel"), command=dialog.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text=self._t("button_save"), command=on_save).pack(side="right")

        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.bind("<Destroy>", lambda _event: setattr(self, "_settings_window", None))
        dialog.grab_set()
        dialog.focus_force()

    def _on_exit(self):
        """退出应用。"""
        log.info("Application exiting")
        self.engine.stop()
        self._cleanup()
        self._root.quit()
        self._root.destroy()

    def _cleanup(self):
        """清理资源 — 停止监控线程并移除托盘图标。"""
        self._idle_monitor_stop.set()
        if self.engine.running:
            self.engine.stop()
        if self._tray_added and self._hwnd:
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, byref(self._nid))
            except Exception:
                pass
            self._tray_added = False


# =============================================================================
# 主入口
# =============================================================================

def main():
    """应用程序主入口。"""
    # 设置工作目录
    try:
        script_dir = Path(sys.argv[0]).parent.resolve()
        os.chdir(script_dir)
    except Exception:
        pass

    log.info("Window Switcher starting (PID=%d)", os.getpid())

    # 托盘界面依赖 tkinter；提前失败并给出清晰提示
    try:
        _load_tk()
    except ImportError as exc:
        log.error("tkinter is required but unavailable: %s", exc)
        print("ERROR: tkinter is required. Install a Python build that includes tkinter.", file=sys.stderr)
        sys.exit(1)

    # 确保 tkinter 根窗口在 Windows DPI 感知下正常
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_SYSTEM_DPI_AWARE
    except Exception:
        pass

    # 互斥锁检测：防止重复运行
    ERROR_ALREADY_EXISTS = 183
    mutex_name = "Local\\WindowSwitcher_SingleInstance_Mutex"
    ctypes.set_last_error(0)
    mutex = kernel32.CreateMutexW(None, False, mutex_name)
    if not mutex:
        log.warning("Failed to create single-instance mutex (error=%d)", ctypes.get_last_error())
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        # 已有实例在运行，弹窗提示并退出
        tk, messagebox, _ = _load_tk()
        lang = Config().language
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(
            tr("duplicate_title", lang),
            tr("duplicate_message", lang),
        )
        root.destroy()
        sys.exit(0)

    app = TrayApp()
    app.run()


if __name__ == "__main__":
    main()
