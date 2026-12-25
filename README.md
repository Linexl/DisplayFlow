# DisplayFlow

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue" alt="Python">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-blue" alt="Platform">
  <img src="https://img.shields.io/badge/UI-PySide6%20Fluent-0078D4" alt="PySide6 Fluent">
  <img src="https://img.shields.io/badge/License-MIT-green" alt="License">
</p>

一款 Windows 10/11 系统托盘显示器管理工具（Fluent Design / Twinkle Tray 风格），用于统一管理显示器亮度、色温、刷新率、定时计划与按前台应用自动切换场景。

A Windows 10/11 system tray display manager with a native Fluent Design UI (Twinkle Tray style) for managing brightness, colour temperature, refresh rate, solar/fixed schedules, and app-aware profile switching.

---

## 主要特性 / Features

- **Windows 11 Fluent 界面**：基于 `PySide6` + `PySide6-Fluent-Widgets`，支持浅色 / 深色 / 跟随系统主题、Windows 原生蓝 (`#0078D4`)、云母模糊（Mica）及无闪烁关闭。
- **快捷托盘弹窗**：左键点击托盘从右下角平滑浮现，提供统一的亮度/色温滑块（对全部已检测显示器生效）、自动换行圆角胶囊场景切换、底部显示器名称展示及 **环境光 / 一键调暗 / 锁定 / 设置** 按钮，Tooltip 实时同步全局快捷键状态。
- **精简自定义通知**：切换场景时在右下角弹出非抢焦点的 Fluent 迷你通知，2 秒自动淡出关闭。
- **场景配置（自动保存）**：内置 **办公 / 编程 / 游戏 / 影院** 四个场景，支持自由增删；刷新率默认设置为 **最高（具体 Hz）**，也可手动指定其他刷新率。
- **应用感知（防闪烁优先级）**：支持 **游戏自动切换**、**办公应用自动切换** 与 **自定义应用规则**；严格优先级 `自定义规则 > 游戏 > 办公应用`，游戏运行期间切窗不会闪烁亮度。
- **环境光模式**：根据「定时调整」中的经纬度坐标（默认北京 `39.90, 116.40`）随太阳高度平滑过渡色温（3500K–6500K）。开启时与定时/办公场景职责分离（保留亮度/刷新率切换）；游戏/自定义规则期间自动暂停并退出后恢复；手动调节色温时提示并自动关闭环境光。
- **定时调整**：支持日出/日落自动切换与固定时间规则，支持一键 IP 定位。
- **全局快捷键**：支持总开关与自由绑定/解绑（点击按键框录入，`Delete` 清除），功能快捷键保留一键调暗与锁定/解锁。
- **调试模式（仅命令行）**：通过 `--debug` / `--dry-run` 启动，仅预览 UI 交互而不修改真实显示器值。
- **多语言**：启动自动识别系统语言（支持简体中文 / English）。

---

## 快速开始 / Quick Start

```powershell
pip install -r requirements.txt
pythonw main.py
```

调试模式（不改动真实显示器）：

```powershell
python main.py --debug
```

### 打包 / Build

```powershell
pyinstaller --noconfirm --windowed --name "DisplayFlow" --icon "assets/icon.ico" --add-data "assets;assets" --add-data "lang;lang" --collect-all qfluentwidgets main.py
```

安装脚本见 [installer.iss](installer.iss)（Inno Setup 6+）。

---

## 注意事项 / Requirements

- **Windows 10 / 11**，Python 3.10+
- 外接显示器需在 OSD 菜单中开启 **DDC/CI**
- 如安装了 **f.lux**，请先关闭以免 Gamma 曲线冲突

---

## 开源协议与声明 / License & Attribution

本项目基于 **MIT License** 开源，详见 [LICENSE](LICENSE)。

- Upstream / 原项目：基于开源项目 [MorlachAU/DisplayPal](https://github.com/MorlachAU/DisplayPal)（MIT License，`Copyright (c) 2026 Ben Kirtland (MorlachAU)`）进行二次开发与界面重构。
- Modifications / 维护者：`Copyright (c) 2026 Linexl`（[Linexl/DisplayFlow](https://github.com/Linexl/DisplayFlow)）。
