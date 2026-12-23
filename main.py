# -*- coding: utf-8 -*-
# ============================================================
#  绿巨能 TK3「时间小方」模拟器 —— 运行于 乐动掌控2.0 (ESP32-S3)
#
#  交互映射（模拟 TK3 四面翻转计时器）：
#   · 立在下边缘(USB口朝下)  -> 5 分钟档「整理桌面」，翻转即启动
#   · 立在右边缘            -> 30 分钟档「刷视频」
#   · 立在左边缘            -> 60 分钟档「玩游戏」
#   · 立在上边缘            -> 自定义档(A/B 键调 1~99 分钟)
#   · 平放屏幕朝上          -> 时钟模式
#   · 平放屏幕朝下          -> 暂停 / 翻回原档位恢复
#   · 长按 A 键             -> 番茄钟循环(25分钟专注 + 5分钟休息, 无限循环)
#   · B 键                  -> 时钟模式下调分钟；其他模式切换提醒模式
#   · 倒计时结束            -> 喇叭蜂鸣 + RGB 灯闪烁提醒
#   · 三组闹钟              -> 见下方 ALARMS 常量, 时钟模式自动触发
#
#  开机自启 main.py, 永久循环运行 = "无限模拟" TK3
# ============================================================
from mpython import *
from lv_gui import *
import music
import time
import math

gui = GUI()
gui.set_bg_color(0x000000)

# ---------------- 可按需修改的配置 ----------------
ALARMS = [(7, 0), (12, 30), (21, 30)]   # 三组闹钟 (时, 分)
POM_FOCUS = 25 * 60                      # 番茄钟专注时长(秒)
POM_BREAK = 5 * 60                       # 番茄钟休息时长(秒)
RING_SEG = 60                            # 彩环分段数
CX, CY, R1, R2 = 160, 92, 58, 70         # 彩环圆心与内外半径

PRESETS = {                              # 姿态 -> (时长秒, 标题)
    "bottom": (5 * 60, "5分钟 整理桌面"),
    "right":  (30 * 60, "30分钟 刷视频"),
    "left":   (60 * 60, "60分钟 玩游戏"),
    "top":    (15 * 60, "自定义"),
}
FACE_NAMES = ("bottom", "right", "left", "top")

# ---------------- 全局状态 ----------------
state = "clock"          # clock / count / paused / pomodoro / ringing
face = None              # 当前档位
total_ms = 0
remain_ms = 0
end_tick = 0
custom_min = 15          # 自定义档时长(分钟)
remind_mode = 0          # 0=声音+灯 1=仅灯 2=静音
pom_phase = 0            # 0=专注 1=休息
pom_end = 0
pom_total = 0
pom_paused = False
pom_stored = 0
ring_until = 0
posture = None
cand = None
cand_t0 = 0
a_t0 = -1
a_consumed = False
b_block = False
last_draw_sec = -1

# 软时钟 (优先从文件恢复, 否则 12:00:00; 时钟模式 A 调时 / B 调分)
try:
    with open('/tk3clk.txt') as _f:
        _saved = int(_f.read().strip())
    clk_base = _saved % (24 * 3600) if 0 <= _saved < 24 * 3600 else 12 * 3600
except Exception:
    clk_base = 12 * 3600
clk_anchor = time.ticks_ms()
last_save_h = int(clk_base // 3600)

# ---------------- 工具函数 ----------------
def hsv_rgb(h, s, v):
    h = h % 360
    c = v * s
    x = c * (1 - abs((h / 60) % 2 - 1))
    m = v - c
    if h < 60:   r, g, b = c, x, 0
    elif h < 120: r, g, b = x, c, 0
    elif h < 180: r, g, b = 0, c, x
    elif h < 240: r, g, b = 0, x, c
    elif h < 300: r, g, b = x, 0, c
    else:         r, g, b = c, 0, x
    return (int((r + m) * 255), int((g + m) * 255), int((b + m) * 255))

def beep(freq, ms):
    if remind_mode < 2:
        try:
            music.pitch(freq, ms)
        except Exception:
            pass

def set_rgb(color):
    rgb.fill(color)
    rgb.write()

def mmss(sec):
    sec = int(sec)
    return "%02d:%02d" % (sec // 60 % 100, sec % 60)

def classify():
    x = accelerometer.get_x()
    y = accelerometer.get_y()
    z = accelerometer.get_z()
    ax = abs(x)
    ay = abs(y)
    if ax > 0.65 and ax >= ay and abs(z) < 0.7:
        return "bottom" if x > 0 else "top"
    if ay > 0.65 and ay > ax and abs(z) < 0.7:
        return "right" if y > 0 else "left"
    if z <= -0.6:
        return "flatup"
    if z >= 0.6:
        return "flatdown"
    return None

# ---------------- 绘制 ----------------
def draw_ring(frac, title, sub):
    gui.fill(type=0)
    lit = int(round(frac * RING_SEG))
    for i in range(RING_SEG):
        a0 = 2 * math.pi * i / RING_SEG - math.pi / 2
        a1 = a0 + 2 * math.pi / RING_SEG * 0.72
        x1 = int(CX + R1 * math.cos(a0)); y1 = int(CY + R1 * math.sin(a0))
        x2 = int(CX + R2 * math.cos(a1)); y2 = int(CY + R2 * math.sin(a1))
        if i < lit:
            col = hsv_rgb(300.0 * i / RING_SEG, 1.0, 1.0)
            ci = (col[0] << 16) | (col[1] << 8) | col[2]
        else:
            ci = 0x101010
        gui.draw_line(x1, y1, x2, y2, 4, ci, 1)
    gui.draw_label(text=title, x=8, y=6, width=300, color=0x9adcff, wrap=False)
    gui.draw_label(text=mmss(frac * total_ms / 1000), x=105, y=72, width=120,
                   color=0xffffff, wrap=False)
    gui.draw_label(text=sub, x=8, y=146, width=300, color=0x888888, wrap=False)
    gui.update()

def draw_clock():
    gui.fill(type=0)
    t = int(clk_base + (time.ticks_diff(time.ticks_ms(), clk_anchor)) / 1000)
    hh = t // 3600 % 24
    mm = t // 60 % 60
    ss = t % 60
    on = ss % 2 == 0
    colon = ":" if on else " "
    gui.draw_label(text="%02d%s%02d" % (hh, colon, mm), x=88, y=52, width=160,
                   color=0xffffff, wrap=False)
    gui.draw_label(text="%02d" % ss, x=238, y=70, width=50, color=0x666666, wrap=False)
    n = 0
    for i in range(len(ALARMS)):
        if ALARMS[i]:
            n += 1
    gui.draw_label(text="闹钟 x%d  提醒:%s" % (n, ("声音+灯", "仅灯光", "静音")[remind_mode]),
                   x=8, y=146, width=300, color=0x9adcff, wrap=False)
    gui.update()

# ---------------- 交互处理 ----------------
def start_count(f, secs_ms, title):
    global state, face, total_ms, remain_ms, end_tick
    state = "count"
    face = f
    total_ms = secs_ms
    remain_ms = secs_ms
    end_tick = time.ticks_add(time.ticks_ms(), secs_ms)
    secs, name = PRESETS[f]
    beep(880, 100)
    draw_ring(1.0, title, "翻转暂停 | 长按A番茄钟")

def stop_alarm():
    global state
    set_rgb((0, 0, 0))
    state = "clock"

def handle_posture(p):
    """姿态稳定变化后调用"""
    global state, pom_phase, pom_end
    if state == "ringing":
        stop_alarm()
        return
    if state == "pomodoro":
        if p == "flatup":
            state = "clock"          # 平放退出番茄钟
            set_rgb((0, 0, 0))
        elif p == "flatdown" and not pom_paused:
            pom_stored = remain_pom()
            pom_paused = True
        elif p in FACE_NAMES and pom_paused:
            pom_paused = False
            pom_end = time.ticks_add(time.ticks_ms(), int(pom_stored * 1000))
        return
    if p == "flatup":
        state = "clock"
        return
    if p == "flatdown":
        if state == "count":
            remain_ms = max(0, time.ticks_diff(end_tick, time.ticks_ms()))
            state = "paused"
        return
    # 立边 -> 选择档位
    secs, name = PRESETS[p]
    ms = secs * 1000
    if p == "top":
        ms = custom_min * 60 * 1000
    if state == "paused" and face == p:
        end_tick = time.ticks_add(time.ticks_ms(), remain_ms)
        state = "count"
    else:
        start_count(p, ms, name)

def remain_pom():
    return max(0, time.ticks_diff(pom_end, time.ticks_ms()) / 1000)

def toggle_pomodoro():
    global state, pom_phase, pom_end, pom_total
    if state == "pomodoro":
        state = "clock"
        set_rgb((0, 0, 0))
    else:
        state = "pomodoro"
        pom_phase = 0
        pom_total = POM_FOCUS
        pom_paused = False
        pom_end = time.ticks_add(time.ticks_ms(), POM_FOCUS * 1000)
        beep(1200, 150)

# ---------------- 主循环 ----------------
draw_clock()
while True:
    now = time.ticks_ms()
    time.sleep_ms(40)

    # --- 姿态检测(400ms 消抖) ---
    p = classify()
    if p is not None and p != cand:
        cand = p
        cand_t0 = now
    elif p is not None and cand is not None and \
            time.ticks_diff(now, cand_t0) > 400 and p != posture:
        posture = p
        handle_posture(p)
    if p is None:
        cand = None

    # --- 按键 A: 短按=设置/加, 长按=番茄钟 ---
    if button_a.value() == 0:
        if a_t0 < 0:
            a_t0 = now
            a_consumed = False
        elif not a_consumed and time.ticks_diff(now, a_t0) > 1200:
            a_consumed = True
            toggle_pomodoro()
    else:
        if a_t0 >= 0:
            if state == "ringing":
                stop_alarm()
            elif not a_consumed and time.ticks_diff(now, a_t0) < 1200:
                if state == "clock":
                    t = clk_base + time.ticks_diff(now, clk_anchor) / 1000
                    clk_base = (t + 3600) % (24 * 3600)
                    clk_anchor = now
                elif state == "count" and face == "top":
                    custom_min = min(99, custom_min + 5)
                    start_count("top", custom_min * 60000, "自定义")
                elif state == "paused" and face == "top":
                    custom_min = min(99, custom_min + 5)
            a_t0 = -1

    # --- 按键 B: 短按=调分/切提醒模式 ---
    if button_b.value() == 0:
        if not b_block:
            b_block = True
            if state == "ringing":
                stop_alarm()
            elif state == "clock":
                t = clk_base + time.ticks_diff(now, clk_anchor) / 1000
                clk_base = (t + 60 - t % 60) % (24 * 3600)
                clk_anchor = now
            elif state == "count" and face == "top":
                custom_min = max(1, custom_min - 5)
                start_count("top", custom_min * 60000, "自定义")
            else:
                remind_mode = (remind_mode + 1) % 3
                beep(660, 80)
    else:
        b_block = False

    # --- 各状态推进 ---
    if state == "count":
        remain = time.ticks_diff(end_tick, now)
        if remain <= 0:
            state = "ringing"
            ring_until = time.ticks_add(now, 30000)
        else:
            sec = remain // 1000
            if sec != last_draw_sec:
                last_draw_sec = sec
                frac = remain / total_ms
                _, name = PRESETS[face]
                draw_ring(frac, name, "翻转暂停 | 长按A番茄钟")
    elif state == "paused":
        sec = remain_ms // 1000
        if sec != last_draw_sec:
            last_draw_sec = sec
            frac = remain_ms / total_ms if total_ms else 0
            draw_ring(frac, "已暂停", "翻回原档位继续 | 平放朝上回时钟")
    elif state == "pomodoro":
        if pom_paused:
            remain = pom_stored
            sec = int(remain)
            if sec != last_draw_sec:
                last_draw_sec = sec
                draw_ring(remain / pom_total, "番茄钟 已暂停", "翻回任意档位继续 | 平放朝上退出")
        else:
            remain = remain_pom()
        if remain <= 0:
            if pom_phase == 0:
                pom_phase = 1
                pom_total = POM_BREAK
                pom_end = time.ticks_add(time.ticks_ms(), POM_BREAK * 1000)
                for _ in range(3):
                    beep(1000, 150)
                    time.sleep_ms(120)
            else:
                pom_phase = 0
                pom_total = POM_FOCUS
                pom_end = time.ticks_add(time.ticks_ms(), POM_FOCUS * 1000)
                for _ in range(3):
                    beep(1400, 150)
                    time.sleep_ms(120)
            remain = remain_pom()
        sec = int(remain)
        if sec != last_draw_sec:
            last_draw_sec = sec
            title = "番茄钟 专注中" if pom_phase == 0 else "番茄钟 休息一下"
            draw_ring(remain / pom_total, title,
                      "专注25min+休息5min 循环 | 长按A退出")
        if pom_phase == 0:
            set_rgb((0, 30, 0))
        else:
            set_rgb((30, 15, 0))
    elif state == "ringing":
        phase = (now // 300) % 2
        if phase == 0:
            set_rgb((60, 0, 0))
            beep(2000, 120)
        else:
            set_rgb((0, 0, 0))
        draw_ring(0.0, "时间到!", "任意按键或翻转停止")
        if time.ticks_diff(ring_until, now) <= 0:
            stop_alarm()
    elif state == "clock":
        sec = int(time.ticks_diff(now, clk_anchor) / 1000)
        t = int(clk_base + sec)
        if sec != last_draw_sec:
            last_draw_sec = sec
            draw_clock()
            if t // 3600 != last_save_h:      # 每小时存一次时间
                last_save_h = t // 3600
                try:
                    with open('/tk3clk.txt', 'w') as f:
                        f.write(str(t))
                except Exception:
                    pass
            for hh, mm in ALARMS:
                if hh == t // 3600 % 24 and mm == t // 60 % 60 and t % 60 < 30:
                    state = "ringing"
                    ring_until = time.ticks_add(now, 30000)
                    break
