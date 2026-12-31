<!-- en-overview-added -->
> **English Overview** · *Full Chinese documentation is preserved below.*

# tk3-timer

TK3 flip timer simulator for Ledong Kongzhi 2.0 written in **MicroPython**.

- **Hardware / Platform**: Ledong Kongzhi 2.0 (MicroPython)
- **Author**: [Hebian (`wwhebian-sudo`)](https://github.com/wwhebian-sudo)

---

# 绿巨能 TK3 翻转计时器模拟器

在乐动掌控 2.0（ESP32-S3，MicroPython 1.26.1，320×172 彩屏）上模拟绿巨能 TK3 无限翻转计时器：四面翻转计时/番茄钟/暂停/时钟/彩环可视化、加速度姿态检测、按键与 RGB/喇叭反馈、Wi-Fi 校时。

- `main.py`：当前设备运行版
- `main_v4.py`：局部擦除 + 七段数码 + 四向旋转 + 姿态 2 帧消抖
- `main_v5.py`：含 Wi-Fi 校时配置（默认凭据已清空，请填自己的 Wi-Fi）
- `lv_gui_src.py`：GUI 绘图模块
- 自救入口：开机按住 A+B 清空 `main.py` 回 REPL

## 烧录
通过 mpremote / mPython IDE 把 `main.py` 传到设备根目录即可（设备需先装 MicroPython 1.26.1）。

## 许可
MIT，见 [LICENSE](LICENSE)。
