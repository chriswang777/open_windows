# Window Switcher

[English](README.md) | [简体中文](README_zh.md)

A lightweight Windows utility that randomly switches between open application windows at configurable intervals, simulating Alt+Tab behavior. Keeps your screen looking active when you're away from the keyboard.

> 🟢 **Pure Python standard library — zero dependencies, no pip install required.**

## Features

- **Random window switching** — switches between visible application windows at random intervals
- **Burst mode** — occasionally performs 2–3 rapid switches to mimic real user behavior
- **Idle detection** — skips switching if mouse or keyboard activity is detected recently
- **Idle auto start/stop** — stays in the tray; auto-starts switching after a configurable idle period and auto-stops when you return (on by default, 300s threshold)
- **Daily auto-stop** — automatically stops switching at a configurable time (default: 6:00 PM)
- **System tray icon** — green when active, gray when stopped
- **Single instance** — prevents multiple copies from running simultaneously
- **Silent background operation** — no console window when launched normally

## System Requirements

| Requirement | Details |
|---|---|
| **OS** | Windows 10 (version 1809+) / Windows 11 |
| **Python** | Python 3.8 or newer |
| **Dependencies** | None (standard library only) |
| **Architecture** | 64-bit (x64) or 32-bit (x86) |

## Quick Start

### Method 1 — Pre-built EXE (easiest, no Python needed)
`WindowSwitcher-win64.exe` in this repository is a historical build. Rebuild it with `build.bat` after any source change, or use Method 2/4 instead.

### Method 2 — Double-click BAT (requires Python)
Double-click **`启动.bat`** — the switcher will start silently and appear in the system tray.

### Method 3 — Debug mode
Double-click **`调试启动.bat`** — launches with a visible console to show errors and status messages.

### Method 4 — Command line
```bash
pythonw window_switcher.pyw
```

## Tests

```bash
python test_window_switcher.py
```
Tests import the real source module and cover config normalization, time parsing, the switching path and auto-stop. tkinter is not required.

## Usage

### Tray Icon
| Action | Behavior |
|---|---|
| **Left-click** icon | Switch windows immediately |
| **Right-click** icon | Open control menu |

### Right-click Menu
| Menu Item | Description |
|---|---|
| Start / Stop Switching | Start or pause periodic switching (unavailable item is grayed out) |
| Switch Now | Perform one immediate switch |
| Settings... | Open a single settings window for intervals, burst, idle detection, auto-stop, input simulation, interface language and idle auto start/stop |
| Idle auto-start: ON / OFF | Toggle idle auto start/stop (auto-start when idle, auto-stop on activity) |
| Language: English (switch to 中文) | Toggle between English and Chinese UI; menus, settings and tips update immediately |
| Exit | Quit the application |

The bottom of the menu shows the current status (running / stopped). The Settings window also has an "Interface language" option with the same effect. Language only affects displayed text, not switching behavior.

### Idle Auto Start/Stop
When enabled (default), the app stays in the tray and checks keyboard/mouse idle time every 2 seconds:
- **Idle reaches the threshold** (default 300s) → switching starts automatically; the tray icon turns green with a notification.
- **Activity detected** (idle below threshold) → switching stops automatically; the icon turns gray with a notification.
- Only sessions started by idle auto-start are auto-stopped; if you **manually** start switching from the menu, returning to the PC will not stop it — use Stop manually.
- `idle_threshold` and `idle_auto_seconds` are separate mechanisms: the former skips individual switches while running when you are active; the latter decides when to auto-start/stop the whole switching session.

### Icon Colors
- 🟢 **Green** — switching is active
- ⚪ **Gray** — switching is stopped

## Configuration

Settings are stored in `switcher_config.json` in the same directory as the script. Edit directly or use the Settings menu.

| Parameter | Default | Range | Description |
|---|---|---|---|
| `min_interval` | 120 | 10–3600 | Minimum seconds between switches |
| `max_interval` | 300 | 10–3600 | Maximum seconds between switches |
| `burst_enabled` | true | true/false | Enable rapid consecutive switches |
| `burst_chance` | 0.15 | 0–1 | Probability of burst mode per cycle |
| `idle_threshold` | 60 | 0–600 | While running: skip switch if user active within N seconds (0=off) |
| `idle_auto_enabled` | true | true/false | Enable idle-based auto start/stop (while app stays in tray) |
| `idle_auto_seconds` | 300 | 10–3600 | Keyboard/mouse idle seconds before auto-starting switching |
| `auto_stop_time` | "18:00" | "HH:MM" or "" | Daily auto-stop time (empty=off) |
| `input_sim_enabled` | true | true/false | Simulate PageDown/Down after switching |
| `input_sim_chance` | 0.5 | 0–1 | Probability of simulating input per switch |
| `language` | "zh" | "zh" / "en" | Interface language: Chinese / English |

### Example Configuration
```json
{
  "min_interval": 120,
  "max_interval": 300,
  "burst_enabled": true,
  "burst_chance": 0.15,
  "idle_threshold": 60,
  "idle_auto_enabled": true,
  "idle_auto_seconds": 300,
  "auto_stop_time": "18:00",
  "input_sim_enabled": true,
  "input_sim_chance": 0.5,
  "language": "zh"
}
```

## Auto-start with Windows

1. Press `Win + R`, type `shell:startup`, press Enter
2. Create a shortcut to `启动.bat` in the startup folder
3. The switcher will launch automatically on login

## How It Works

### Window Switching
- Enumerates all visible top-level windows via `EnumWindows`
- Filters out invisible, cloaked (UWP), and empty-title windows
- Uses `AttachThreadInput` to bypass Windows foreground lock restrictions
- Selects a random target window and brings it to the foreground

### Idle Detection
- Uses `GetLastInputInfo` to check time since last user input (keyboard/mouse)
- If the user has been active within the idle threshold, the switch is skipped
- Ensures switching only happens when you're actually away

### Auto-stop
- Checks system time before each switch cycle
- When the configured stop time is reached, switching stops automatically
- Uses date tracking to prevent duplicate triggers within the same day

## Security

- **No network access** — runs entirely offline
- **Limited file access** — only `switcher_config.json` and the rotating `switcher_log.txt` next to the script; tray icons are temporary files in the system temp directory and cleaned up on exit
- **No system modifications** — only uses standard Windows APIs
- **Auditable source** — the application is pure Python; the bundled EXE is an optional build artifact that can be regenerated from source with `build.bat`
- **No data collection** — nothing is uploaded or transmitted; logs stay local

## FAQ

**Q: Why doesn't the icon appear after launching?**
A: The icon may be hidden in the system tray overflow area. Click the `^` arrow in the taskbar to find it, then drag it to the visible tray area.

**Q: Does this trigger antivirus software?**
A: The source only calls standard Windows APIs, with no downloads or system modifications. If you use the EXE, prefer rebuilding it from source with `build.bat` so you can verify it.

**Q: How do I change the switching frequency?**
A: Right-click the tray icon → Settings, or edit `switcher_config.json` directly.

**Q: Can I make it stop at 5 PM instead of 6 PM?**
A: Yes. Open Settings and change the auto-stop time to `17:00`, or edit the config file.

**Q: Does it work on Windows 11?**
A: Yes. Windows 10 and 11 are both fully supported.

## Compliance Notice

This tool switches windows periodically and can optionally simulate keypresses. Use it **only** on devices you are authorized to control, for legitimate scenarios such as:
- Keeping your session active when briefly stepping away from your desk
- Maintaining system availability during offline tasks

**Strictly prohibited** uses include (but are not limited to):
- Game botting / automated farming scripts
- Circumventing corporate attendance tracking or desktop security controls
- Batch automation to bypass system restrictions

Any account bans, corporate disciplinary actions, or legal liabilities resulting from misuse are the **sole responsibility of the user**. The author assumes no liability for any unauthorized or illegal use of this software.

## License

MIT
