# -*- coding: utf-8 -*-
# ============================================================
#  绿巨能 TK3「时间小方」模拟器 v4  —— 乐动掌控2.0 (ESP32-S3)
#
#  设计要点（针对 v2 慢 / 字不转 / v3 死锁 重做）：
#   · 仍然用 lv_gui 的 canvas 帧缓冲（与固件事件循环同线程，安全）
#   · 数码管七段自绘：不依赖字体缩放，任意方向都锐利
#   · 四向旋转：立在哪个边，数字就转成那个方向
#   · 局部擦除：每秒只重画变化的那一位数字，不再整屏重绘
#   · 姿态两帧确认（约 40ms），翻转即响应
#
#  【自救】开机时按住 A+B 两秒 → 清空 main.py 并重启，回到 REPL
# ============================================================
import time
import math
from mpython import *

# ---------- 自救入口（在任何 GUI 初始化之前） ----------
if button_a.value() == 0 and button_b.value() == 0:
    try:
        with open('main.py', 'w') as f:
            f.write('# safe mode: hold nothing, upload new main.py\n')
    except Exception:
        pass
    import machine
    machine.reset()

from lv_gui import *
import music

gui = GUI()
gui.set_bg_color(0x000000)

# ---------------- 配置 ----------------
ALARMS = [(7, 0), (12, 30), (21, 30)]
POM_FOCUS = 25 * 60
POM_BREAK = 5 * 60
RING_N = 36
ROT_OF = {"bottom": 0, "right": 90, "left": 270, "top": 180}
PRESET_MIN = {"bottom": 5, "right": 30, "left": 60, "top": 15}
FACES = ("bottom", "right", "left", "top")

C_OFF = 0x101010
C_DIG = 0xFFFFFF
C_DIM = 0x3A3A3A
C_RED = 0xFF3226
C_CYAN = 0x3CD8FF
C_GREEN = 0x3FE08C
C_AMBER = 0xFFAF1F
C_RING_OFF = 0x0B1218
C_PAUSE = 0x2A2A2A

SEGMAP = {0: "abcdef", 1: "bc", 2: "abdeg", 3: "abcdg", 4: "bcfg",
          5: "acdfg", 6: "acdefg", 7: "abc", 8: "abcdefg", 9: "abcdfg"}
SEG_ORDER = "abcdefg"

ROT = 0
DW, DH = 320, 172
GEO = {}


def hsv(h, s, v):
    h = h % 360.0
    c = v * s
    x = c * (1 - abs((h / 60.0) % 2 - 1))
    m = v - c
    if h < 60:    r, g, b = c, x, 0
    elif h < 120: r, g, b = x, c, 0
    elif h < 180: r, g, b = 0, c, x
    elif h < 240: r, g, b = 0, x, c
    elif h < 300: r, g, b = x, 0, c
    else:         r, g, b = c, 0, x
    return ((int((r + m) * 255) << 16) | (int((g + m) * 255) << 8) | int((b + m) * 255))


def T(x, y, w, h):
    """逻辑矩形 -> 面板矩形（按 ROT 旋转）"""
    if ROT == 0:
        return x, y, w, h
    if ROT == 180:
        return DW - x - w, DH - y - h, w, h
    if ROT == 90:
        return DH - y - h, x, h, w
    return y, DW - x - w, h, w


def frect(x, y, w, h, color, radius=0):
    px, py, pw, ph = T(x, y, w, h)
    gui.draw_rect(px, py, pw, ph, 0, color, color, radius, 1, 1)


def seg_rect(name, w, h, t):
    half = h // 2
    if name == "a": return 0, 0, w, t
    if name == "d": return 0, h - t, w, t
    if name == "g": return 0, half - t // 2, w, t
    if name == "b": return w - t, 0, t, half + t // 2
    if name == "c": return w - t, half - t // 2, t, half + t // 2
    if name == "e": return 0, half - t // 2, t, half + t // 2
    if name == "f": return 0, 0, t, half + t // 2
    return 0, 0, 1, 1


def build_geo(rot):
    """按旋转方向计算所有几何"""
    global ROT, DW, DH
    ROT = rot
    land = rot in (0, 180)
    if land:
        DW, DH = 320, 172
        dh, dw, t = 52, 28, 8
        gap, cgap = 8, 14
        rr, dot = 78, 8
    else:
        DW, DH = 172, 320
        dh, dw, t = 72, 34, 10
        gap, cgap = 5, 12
        rr, dot = 76, 9

    cx, cy = DW // 2, DH // 2
    ring = []
    for i in range(RING_N):
        a = 2 * math.pi * i / RING_N - math.pi / 2
        ring.append((int(cx + rr * math.cos(a)) - dot // 2,
                     int(cy + rr * math.sin(a)) - dot // 2, dot))
    total = 4 * dw + 2 * gap + 2 * cgap + t
    x = cx - total // 2
    y = cy - dh // 2
    digits = []
    for d in range(4):
        digits.append((x, y))
        x += dw + gap
        if d == 1:
            x += 2 * cgap + t
    colx = digits[1][0] + dw + gap + cgap // 2
    GEO.clear()
    GEO.update(dict(dw=dw, dh=dh, t=t, digits=digits, ring=ring,
                    colon=(colx, y, dh), cx=cx, cy=cy))


def draw_digit(idx, val, color, off=C_OFF):
    dw = GEO["dw"]; dh = GEO["dh"]; t = GEO["t"]
    x, y = GEO["digits"][idx]
    pat = SEGMAP[val % 10]
    for s in range(7):
        nm = SEG_ORDER[s]
        rx, ry, rw, rh = seg_rect(nm, dw, dh, t)
        frect(x + rx, y + ry, rw, rh, color if nm in pat else off, 1)


def erase_digit(idx):
    dw = GEO["dw"]; dh = GEO["dh"]; t = GEO["t"]
    x, y = GEO["digits"][idx]
    frect(x - 1, y - 1, dw + 2, dh + 2, 0x000000, 0)


def draw_colon(on, color=C_DIG):
    x, y, dh = GEO["colon"]
    t = GEO["t"]
    c = color if on else 0x000000
    frect(x, y + dh // 2 - dh // 5, t, t, c, t // 2)
    frect(x, y + dh // 2 + dh // 5 - t, t, t, c, t // 2)


def draw_ring_lit(i, lit, hue0=0.0):
    x, y, d = GEO["ring"][i]
    if lit:
        frect(x, y, d, d, hsv(hue0 + 300.0 * i / RING_N, 1, 1), d // 2)
    else:
        frect(x, y, d, d, C_RING_OFF, d // 2)


def draw_ring(frac, hue0=0.0):
    n = int(round(max(0.0, min(1.0, frac)) * RING_N))
    for i in range(RING_N):
        draw_ring_lit(i, i < n, hue0)
    return n


def full_frame(values, frac, dig_color, ring_hue=0.0, colon_on=True,
               colon_color=C_DIG, off=C_OFF):
    gui.fill(type=0)
    draw_ring(frac, ring_hue)
    for d in range(4):
        draw_digit(d, values[d], dig_color, off)
    draw_colon(colon_on, colon_color)
    gui.update()
    CACHE["digits"] = list(values)
    CACHE["lit"] = int(round(max(0.0, min(1.0, frac)) * RING_N))
    CACHE["color"] = dig_color
    CACHE["off"] = off


CACHE = {"digits": [None, None, None, None], "lit": -1, "color": None, "off": None}


def set_time(sec, frac, color, force=False, colon_on=True, colon_color=C_DIG, off=C_OFF):
    """每秒增量刷新：只重画变化的那几位"""
    sec = max(0, int(sec))
    vals = [sec // 60 // 10 % 10, sec // 60 % 10, sec % 60 // 10, sec % 60 % 10]
    if force:
        full_frame(vals, frac, color, 0.0, colon_on, colon_color, off)
        return
    changed = False
    for d in range(4):
        if vals[d] != CACHE["digits"][d] or color != CACHE["color"]:
            erase_digit(d)
            draw_digit(d, vals[d], color, off)
            changed = True
    n = int(round(max(0.0, min(1.0, frac)) * RING_N))
    if n != CACHE["lit"]:
        if CACHE["lit"] < 0:
            for i in range(RING_N):
                draw_ring_lit(i, i < n)
        elif n < CACHE["lit"]:
            for i in range(n, CACHE["lit"]):
                draw_ring_lit(i, False)
        else:
            for i in range(CACHE["lit"], n):
                draw_ring_lit(i, True)
        CACHE["lit"] = n
        changed = True
    draw_colon(colon_on, colon_color)
    if changed:
        gui.update()
    CACHE["digits"] = vals
    CACHE["color"] = color
    CACHE["off"] = off


def draw_clock(t, force=False):
    hh = t // 3600 % 24
    mm = t // 60 % 60
    ss = t % 60
    vals = [hh // 10, hh % 10, mm // 10, mm % 10]
    frac = ss / 60.0
    if force or CACHE["digits"][0] is None:
        full_frame(vals, frac, C_DIG, 170.0, ss % 2 == 0, C_CYAN)
        return
    changed = False
    for d in range(4):
        if vals[d] != CACHE["digits"][d]:
            erase_digit(d)
            draw_digit(d, vals[d], C_DIG, C_OFF)
            changed = True
    n = int(round(frac * RING_N))
    if n != CACHE["lit"]:
        if CACHE["lit"] < 0:
            for i in range(RING_N):
                draw_ring_lit(i, i < n, 170.0)
        else:
            for i in range(min(n, CACHE["lit"]), max(n, CACHE["lit"])):
                draw_ring_lit(i, i < n, 170.0)
        CACHE["lit"] = n
        changed = True
    draw_colon(ss % 2 == 0, C_CYAN)
    if changed:
        gui.update()
    CACHE["digits"] = vals


def beep(f, ms):
    try:
        music.pitch(int(f), int(ms))
    except Exception:
        pass


def rgb_set(c):
    rgb.fill((c[0], c[1], c[2]))
    rgb.write()


def classify():
    x = accelerometer.get_x()
    y = accelerometer.get_y()
    z = accelerometer.get_z()
    ax, ay = abs(x), abs(y)
    if ax > 0.62 and ax >= ay and abs(z) < 0.72:
        return "bottom" if x > 0 else "top"
    if ay > 0.62 and ay > ax and abs(z) < 0.72:
        return "right" if y > 0 else "left"
    if z <= -0.60:
        return "flatup"
    if z >= 0.60:
        return "flatdown"
    return None


# ---------------- 状态 ----------------
state = "clock"
face = None
total_ms = 0
end_tick = 0
remain_ms = 0
custom_min = PRESET_MIN["top"]
remind = 0
pom_phase = 0
pom_total = 0
pom_end = 0
pom_paused = False
pom_stored = 0
ring_until = 0
last_sec = -1
cur_rot = -1
posture = None
cand = None
cand_n = 0
a_t = -1
a_used = False
b_lock = False
save_h = -1

try:
    with open('/tk3clk.txt') as f:
        _v = int(f.read().strip())
    clk = _v % 86400 if 0 <= _v < 86400 else 12 * 3600
except Exception:
    clk = 12 * 3600
clk_t = time.ticks_ms()

build_geo(0)
full_frame([1, 2, 0, 0], 0.0, C_DIG, 0.0, True, C_DIG)


def goto_face(f):
    global state, face, total_ms, end_tick, remain_ms, cur_rot, last_sec
    mins = custom_min if f == "top" else PRESET_MIN[f]
    rot = ROT_OF[f]
    if rot != cur_rot:
        build_geo(rot)
        cur_rot = rot
    state = "count"
    face = f
    total_ms = mins * 60 * 1000
    end_tick = time.ticks_add(time.ticks_ms(), total_ms)
    remain_ms = total_ms
    last_sec = -1
    full_frame([mins // 10 % 10, mins % 10, 0, 0], 1.0, C_DIG, 0.0, True, C_DIG)
    beep(1046, 50)


def to_clock():
    global state, cur_rot, last_sec
    state = "clock"
    if cur_rot != 0:
        build_geo(0)
        cur_rot = 0
    last_sec = -1
    CACHE["digits"] = [None, None, None, None]
    CACHE["lit"] = -1
    rgb_set((0, 0, 0))


def stop_alarm():
    rgb_set((0, 0, 0))
    to_clock()


def on_posture(p):
    global state, remain_ms, end_tick, pom_paused, pom_stored, pom_end, last_sec
    if state == "ringing":
        stop_alarm()
        return
    if state == "pomodoro":
        if p == "flatup":
            to_clock()
        elif p == "flatdown" and not pom_paused:
            pom_stored = max(0, time.ticks_diff(pom_end, time.ticks_ms())) / 1000.0
            pom_paused = True
            last_sec = -1
        elif p in FACES and pom_paused:
            pom_paused = False
            pom_end = time.ticks_add(time.ticks_ms(), int(pom_stored * 1000))
            last_sec = -1
        return
    if p == "flatup":
        to_clock()
    elif p == "flatdown":
        if state == "count":
            remain_ms = max(0, time.ticks_diff(end_tick, time.ticks_ms()))
            state = "paused"
            last_sec = -1
            set_time(remain_ms // 1000, remain_ms / total_ms, C_PAUSE, True, False, C_PAUSE, C_OFF)
            rgb_set((0, 0, 0))
    elif p in FACES:
        if state == "count" and face == p:
            pass
        elif state == "paused" and face == p:
            end_tick = time.ticks_add(time.ticks_ms(), remain_ms)
            state = "count"
            last_sec = -1
        else:
            goto_face(p)


def toggle_pom():
    global state, pom_phase, pom_total, pom_end, pom_paused, cur_rot, last_sec
    if state == "pomodoro":
        to_clock()
        return
    if cur_rot != 0:
        build_geo(0)
        cur_rot = 0
    state = "pomodoro"
    pom_phase = 0
    pom_total = POM_FOCUS
    pom_paused = False
    pom_end = time.ticks_add(time.ticks_ms(), POM_FOCUS * 1000)
    last_sec = -1
    rgb_set((0, 26, 0))
    beep(1318, 60)


# ---------------- 主循环 ----------------
while True:
    now = time.ticks_ms()

    p = classify()
    if p is not None and p == cand:
        cand_n += 1
        if cand_n >= 2 and p != posture:
            posture = p
            on_posture(p)
    else:
        cand = p
        cand_n = 0 if p is None else 1

    if button_a.value() == 0:
        if a_t < 0:
            a_t = now
            a_used = False
        elif not a_used and time.ticks_diff(now, a_t) > 900:
            a_used = True
            toggle_pom()
    else:
        if a_t >= 0:
            if state == "ringing":
                stop_alarm()
            elif not a_used and time.ticks_diff(now, a_t) < 900:
                if state == "clock":
                    clk = (clk + 3600) % 86400
                    clk_t = now
                    last_sec = -1
                elif face == "top" and state in ("count", "paused"):
                    custom_min = min(99, custom_min + 5)
                    goto_face("top")
            a_t = -1

    if button_b.value() == 0:
        if not b_lock:
            b_lock = True
            if state == "ringing":
                stop_alarm()
            elif state == "clock":
                clk = (clk + 60 - clk % 60) % 86400
                clk_t = now
                last_sec = -1
            elif face == "top" and state in ("count", "paused"):
                custom_min = max(1, custom_min - 5)
                goto_face("top")
            else:
                remind = (remind + 1) % 3
                beep(660, 50)
    else:
        b_lock = False

    if state == "count":
        remain = time.ticks_diff(end_tick, now)
        if remain <= 0:
            state = "ringing"
            ring_until = time.ticks_add(now, 30000)
            set_time(0, 0.0, C_RED, True, False, C_RED)
            last_sec = -2
        else:
            s = remain // 1000
            if s != last_sec:
                last_sec = s
                set_time(s, remain / total_ms, C_DIG, False, True, C_DIG)
    elif state == "paused":
        if last_sec != -3:
            last_sec = -3
            set_time(remain_ms // 1000, remain_ms / total_ms, C_PAUSE, True, False, C_PAUSE)
    elif state == "pomodoro":
        if pom_paused:
            sec = int(pom_stored)
            if sec != last_sec:
                last_sec = sec
                set_time(sec, pom_stored / pom_total, C_AMBER)
        else:
            remain = max(0, time.ticks_diff(pom_end, time.ticks_ms()))
            if remain <= 0:
                if pom_phase == 0:
                    pom_phase = 1
                    pom_total = POM_BREAK
                    pom_end = time.ticks_add(time.ticks_ms(), POM_BREAK * 1000)
                    rgb_set((34, 20, 0))
                    beep(1046, 120)
                else:
                    pom_phase = 0
                    pom_total = POM_FOCUS
                    pom_end = time.ticks_add(time.ticks_ms(), POM_FOCUS * 1000)
                    rgb_set((0, 26, 0))
                    beep(1568, 120)
                remain = pom_total * 1000
                last_sec = -1
            s = remain // 1000
            if s != last_sec:
                last_sec = s
                set_time(s, remain / (pom_total * 1000.0),
                         C_GREEN if pom_phase == 0 else C_AMBER)
    elif state == "ringing":
        ph = (now // 250) % 2
        rgb_set((70, 0, 0) if ph == 0 else (0, 0, 0))
        if ph == 0:
            beep(2200, 80)
        if time.ticks_diff(ring_until, now) <= 0:
            stop_alarm()
    elif state == "clock":
        t = int(clk + time.ticks_diff(now, clk_t) / 1000) % 86400
        if t != last_sec:
            last_sec = t
            draw_clock(t)
            if t // 3600 != save_h:
                save_h = t // 3600
                try:
                    with open('/tk3clk.txt', 'w') as f:
                        f.write(str(t))
                except Exception:
                    pass
            for hh, mm in ALARMS:
                if hh == t // 3600 and mm == t // 60 % 60 and t % 60 == 0:
                    state = "ringing"
                    ring_until = time.ticks_add(now, 30000)
                    set_time(0, 0.0, C_RED, True, True, C_RED)
                    break

    time.sleep_ms(15)
