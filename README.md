<div align="center">

# DisplayFlow

<p>
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue" alt="Python">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-blue" alt="Platform">
  <img src="https://img.shields.io/badge/UI-PySide6%20Fluent-0078D4" alt="PySide6 Fluent">
  <a href="https://github.com/Linexl/DisplayFlow/releases/latest"><img src="https://img.shields.io/badge/Version-2.0.5-informational" alt="Version"></a>
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
</p>

<p>
  <a href="#简体中文">简体中文</a> &nbsp;|&nbsp; <a href="#english">English</a>
</p>

</div>

---

## 简体中文

一款 **Windows 10/11** 系统托盘显示器管理工具（**Fluent Design / Twinkle Tray** 风格），用于统一管理显示器亮度、色温、刷新率、定时计划与按前台应用自动切换场景。

<table>
  <tr>
    <td align="center" valign="middle" width="35%">
      <img src="docs/screenshots/flyout_zh.png" alt="托盘悬浮窗" width="92%" />
    </td>
    <td align="center" valign="middle" width="65%">
      <img src="docs/screenshots/apps_zh.png" alt="应用感知设置界面" width="96%" />
    </td>
  </tr>
</table>

### 主要特性

- **原生 Win11 风格**：支持浅色 / 深色 / 跟随系统主题和云母模糊效果，贴近 Windows 11 视觉体验。
- **快捷托盘弹窗与状态指示**：左键点击托盘即可调节亮度、色温、切换场景，并快捷开关环境光、一键调暗与配置锁定；托盘图标角落小点直观显示当前状态（右上角橙黄：环境光，左下角灰黑：一键调暗，右下角红：已锁定）。
- **多场景配置**：内置办公、编程、游戏、影院四种场景，支持自由增删、修改自动保存；刷新率默认使用显示器最高值。
- **应用感知**：启动游戏或指定办公应用时自动切换对应场景，退出后自动恢复，切窗不会频繁闪烁。
- **环境光模式**：根据所在位置随一天中太阳变化平滑调节色温，玩游戏时自动暂停、退出后恢复。
- **定时调整**：支持按日出/日落或固定时间自动切换场景，支持一键自动定位。
- **开机 / 亮屏 / 唤醒自动校准**：开机、显示器亮屏或睡眠唤醒后，自动按当前规则重新核对并恢复应有的亮度、色温与刷新率，等待显示器就绪后再下发，避免错过定时切换。
- **全局快捷键**：支持全局快捷键，可随时开关、自定义或清除场景切换、一键调暗、环境光与锁定快捷键。
- **轻量通知**：切换场景时在右下角弹出简洁提示，2 秒自动消失，不打扰当前操作。
- **多语言与调试模式**：启动自动跟随系统语言（支持 简体中文 / English / Deutsch / Français / Español / 日本語）；支持通过 `--debug` 启动预览界面而不改动显示器。

### 下载安装

前往 [GitHub Releases（最新版本）](https://github.com/Linexl/DisplayFlow/releases/latest)，或直接下载：

- **[DisplayFlow_Setup.exe](https://github.com/Linexl/DisplayFlow/releases/latest/download/DisplayFlow_Setup.exe)** — Windows 安装程序（推荐，支持覆盖更新）
- **[DisplayFlow_Portable.zip](https://github.com/Linexl/DisplayFlow/releases/latest/download/DisplayFlow_Portable.zip)** — 绿色便携版，解压即用，无需安装

### 快速开始

```powershell
pip install -r requirements.txt
pythonw main.py
```

调试模式（不改动真实显示器）：

```powershell
python main.py --debug
```

### 打包构建

```powershell
pyinstaller --noconfirm --windowed --name "DisplayFlow" --icon "assets/icon.ico" --add-data "assets;assets" --add-data "lang;lang" --collect-all qfluentwidgets main.py
```

安装程序脚本见 [installer.iss](installer.iss)（Inno Setup 6+）。

### 环境要求与注意事项

- **Windows 10 / 11**，Python 3.10+
- 外接显示器需在 OSD 菜单中开启 **DDC/CI**
- 如安装了 **f.lux**，请先关闭以免 Gamma 曲线冲突

### 开源协议与声明

本项目基于 **MIT License** 开源，详见 [LICENSE](LICENSE)。

- **原项目声明**：基于 MIT 协议的开源项目 [MorlachAU/DisplayPal](https://github.com/MorlachAU/DisplayPal)（`Copyright (c) 2026 Ben Kirtland (MorlachAU)`）进行二次开发与界面重构。
- **维护者**：`Copyright (c) 2026 Linexl`（[Linexl/DisplayFlow](https://github.com/Linexl/DisplayFlow)）。

---

## English

A **Windows 10/11** system tray display manager with a native **Fluent Design (Twinkle Tray style)** UI for unified control of brightness, colour temperature, refresh rate, solar/fixed schedules, and app-aware profile switching.

<table>
  <tr>
    <td align="center" valign="middle" width="35%">
      <img src="docs/screenshots/flyout_en.png" alt="Tray Flyout" width="92%" />
    </td>
    <td align="center" valign="middle" width="65%">
      <img src="docs/screenshots/apps_en.png" alt="App-Aware Settings" width="96%" />
    </td>
  </tr>
</table>

### Features

- **Native Win11 Look**: Supports Light / Dark / Follow System themes and Mica blur for a clean Windows 11 feel.
- **Quick Tray Flyout & Status Dots**: Left-click the tray icon to adjust brightness and colour temperature, switch profiles, or toggle Ambient Mode, Quick Dim, and Lock. Subtle corner dots on the tray icon show active modes at a glance (top-right amber: Ambient, bottom-left dark gray: Quick Dim, bottom-right red: Locked).
- **Custom Profiles**: Includes Work, Code, Game, and Cinema profiles with auto-save and free add/delete; refresh rate defaults to the monitor's highest rate.
- **App-Aware Switching**: Automatically switches profiles when launching games or selected apps, and reverts when you close them without flickering on Alt-Tab.
- **Ambient Mode**: Smoothly shifts colour temperature throughout the day following the sun; pauses automatically during games and resumes on exit.
- **Schedule**: Switch profiles at sunrise/sunset or fixed times, with one-click location detection.
- **Auto-Sync on Boot, Wake & Screen-On**: After startup, monitor wake, or sleep resume, DisplayFlow automatically re-checks your current rules and restores the right brightness, colour temperature, and refresh rate once your monitor is ready—so scheduled changes aren't missed.
- **Global Hotkeys**: Supports customizable global shortcuts that can be enabled, disabled, rebound, or cleared for profiles, Ambient Mode, Quick Dim, and Lock.
- **Subtle Notifications**: Shows a minimal bottom-right toast on profile switch that auto-closes in 2 seconds without stealing focus.
- **Multi-Language & Preview Mode**: Automatically follows your system language (English / 简体中文 / Deutsch / Français / Español / 日本語); launch with `--debug` to preview UI changes safely.

### Download

Visit [GitHub Releases (Latest)](https://github.com/Linexl/DisplayFlow/releases/latest), or download directly:

- **[DisplayFlow_Setup.exe](https://github.com/Linexl/DisplayFlow/releases/latest/download/DisplayFlow_Setup.exe)** — Windows installer (recommended, supports overwrite updates)
- **[DisplayFlow_Portable.zip](https://github.com/Linexl/DisplayFlow/releases/latest/download/DisplayFlow_Portable.zip)** — Portable version, no install needed

### Quick Start

```powershell
pip install -r requirements.txt
pythonw main.py
```

Debug / dry-run mode (no real monitor changes):

```powershell
python main.py --debug
```

### Build

```powershell
pyinstaller --noconfirm --windowed --name "DisplayFlow" --icon "assets/icon.ico" --add-data "assets;assets" --add-data "lang;lang" --collect-all qfluentwidgets main.py
```

Installer script: [installer.iss](installer.iss) (Inno Setup 6+).

### Requirements & Notes

- **Windows 10 / 11**, Python 3.10+
- External monitors require **DDC/CI** enabled in their OSD settings
- Close **f.lux** if installed to avoid gamma ramp conflicts

### License & Attribution

Licensed under the **MIT License**. See [LICENSE](LICENSE) for full details.

- **Upstream**: Based on the MIT-licensed open-source project [MorlachAU/DisplayPal](https://github.com/MorlachAU/DisplayPal) (`Copyright (c) 2026 Ben Kirtland (MorlachAU)`), redesigned and customized.
- **Maintainer**: `Copyright (c) 2026 Linexl` ([Linexl/DisplayFlow](https://github.com/Linexl/DisplayFlow)).
