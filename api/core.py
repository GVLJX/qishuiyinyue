# core.py
import cv2
import numpy as np
import subprocess
import time
import random
import os
import threading
import json
from typing import Optional, Tuple, List, Dict
import base64

# ===== 全局状态 =====
running = False
paused = False
stop_requested = False
current_ad_count = 0
current_loop_count = 0
current_step = "就绪"
status_lock = threading.Lock()

# ===== 配置 =====
SCREEN_FILE = "screen.png"
TEMPLATE_DIR = "templates"          # 所有模板图片直接放此目录
THRESHOLD = 0.8
MAX_ADS = 120
TIMEOUT = 45
ADB_DEVICE = ""

# ===== 模板管理（从JSON加载）=====
TEMPLATES_CONFIG_FILE = "templates.json"
templates_config = []  # 每个元素：{name, label, group, enabled, threshold}

def load_templates_config():
    global templates_config
    if os.path.exists(TEMPLATES_CONFIG_FILE):
        with open(TEMPLATES_CONFIG_FILE, 'r', encoding='utf-8') as f:
            templates_config = json.load(f)
        # 兼容旧数据：为没有 group 的条目自动分配 group
        for t in templates_config:
            if 'group' not in t:
                t['group'] = t.get('label', t['name'])
    else:
        # 默认配置
        templates_config = [
            {"name": "watch_ad", "label": "首页看广告入口", "group": "watch_ad", "enabled": True, "threshold": 0.80},
            {"name": "close_ad_1", "label": "广告结束关闭(样式1)", "group": "close_ad", "enabled": True, "threshold": 0.80},
            {"name": "close_ad_2", "label": "广告结束关闭(样式2)", "group": "close_ad", "enabled": True, "threshold": 0.80},
            {"name": "continue_ad", "label": "再看一个继续", "group": "continue_ad", "enabled": True, "threshold": 0.80},
            {"name": "popup_cancel", "label": "弹窗取消", "group": "popup", "enabled": True, "threshold": 0.82},
            {"name": "popup_close", "label": "通用弹窗关闭", "group": "popup", "enabled": True, "threshold": 0.78},
            {"name": "update_close", "label": "更新提示关闭", "group": "popup", "enabled": True, "threshold": 0.75},
            {"name": "cancel", "label": "取消按钮", "group": "popup", "enabled": False, "threshold": 0.80},
            {"name": "skip", "label": "跳过按钮", "group": "popup", "enabled": True, "threshold": 0.80},
            {"name": "live_exit_1", "label": "直播退出(样式1)", "group": "live_exit", "enabled": True, "threshold": 0.80},
            {"name": "live_exit_2", "label": "直播退出(样式2)", "group": "live_exit", "enabled": True, "threshold": 0.80},
            {"name": "live_exit_confirm", "label": "退出直播确认", "group": "live_exit", "enabled": True, "threshold": 0.80},
            {"name": "limit_text", "label": "次数已达上限", "group": "limit", "enabled": True, "threshold": 0.85},
            {"name": "confirm_exit", "label": "确认退出(返回键)", "group": "popup", "enabled": True, "threshold": 0.80},
        ]
        save_templates_config()

def save_templates_config():
    with open(TEMPLATES_CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(templates_config, f, indent=2, ensure_ascii=False)

# 初始化加载
load_templates_config()

# ===== 获取所有分组（用于前端） =====
def get_groups():
    groups = {}
    for t in templates_config:
        group = t.get('group', '未分组')
        if group not in groups:
            groups[group] = []
        groups[group].append(t)
    return groups

def get_templates_by_group(group_name):
    """获取某分组下所有启用的模板名称"""
    return [t['name'] for t in templates_config if t.get('group') == group_name and t.get('enabled', True)]

# ===== ADB 基础函数 =====
def adb_cmd(cmd):
    prefix = "adb"
    if ADB_DEVICE:
        prefix += f" -s {ADB_DEVICE}"
    full_cmd = f"{prefix} {cmd}"
    print(f"[CMD] {full_cmd}")
    subprocess.run(full_cmd, shell=True, capture_output=False)

def screencap():
    try:
        if os.path.exists(SCREEN_FILE):
            os.remove(SCREEN_FILE)
    except Exception:
        pass
    with open(SCREEN_FILE, 'wb') as f:
        subprocess.run(f"adb exec-out screencap -p", shell=True, stdout=f)
    time.sleep(0.3)

def tap(x, y):
    offset_x = random.randint(-3, 3)
    offset_y = random.randint(-3, 3)
    adb_cmd(f"shell input tap {x+offset_x} {y+offset_y}")

def back():
    adb_cmd("shell input keyevent 4")

# ===== 模板匹配（仅从根目录读取，不查子目录）=====
def find_template(template_name, threshold=None):
    """在截图中寻找模板（仅从 templates/ 根目录读取）"""
    # 只从根目录读取
    tpl_path = os.path.join(TEMPLATE_DIR, f"{template_name}.png")
    if not os.path.exists(tpl_path):
        return None

    img = cv2.imread(SCREEN_FILE)
    template = cv2.imread(tpl_path)
    if img is None or template is None:
        return None
    if template.shape[0] > img.shape[0] or template.shape[1] > img.shape[1]:
        return None

    if threshold is None:
        for t in templates_config:
            if t['name'] == template_name:
                threshold = t.get('threshold', THRESHOLD)
                break
        else:
            threshold = THRESHOLD

    res = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val >= threshold:
        h, w = template.shape[:2]
        cx = max_loc[0] + w // 2
        cy = max_loc[1] + h // 2
        print(f"[FOUND] {template_name} ({cx},{cy}) confidence:{max_val:.2f}")
        return (cx, cy)
    return None

def wait_and_find(template_name, timeout=30, interval=2):
    start = time.time()
    while time.time() - start < timeout:
        screencap()
        pos = find_template(template_name)
        if pos:
            return pos
        time.sleep(interval)
    return None

def wait_and_find_any(template_list, timeout=45, interval=2):
    start = time.time()
    while time.time() - start < timeout:
        screencap()
        for tpl in template_list:
            pos = find_template(tpl)
            if pos:
                return tpl, pos
        time.sleep(interval)
    return None, None

def handle_popups():
    """处理弹窗（使用 popup 分组中的模板）"""
    popup_names = get_templates_by_group('popup')
    for pop in popup_names:
        pos = find_template(pop)
        if pos:
            tap(pos[0], pos[1])
            print(f"关闭弹窗: {pop}")
            time.sleep(1)
            return True
    return False

# ===== 主循环 =====
def main_loop(max_ads, threshold, timeout, template_dir):
    global running, paused, stop_requested, current_ad_count, current_loop_count, current_step, THRESHOLD, TIMEOUT, MAX_ADS, TEMPLATE_DIR
    MAX_ADS = max_ads
    THRESHOLD = threshold
    TIMEOUT = timeout
    TEMPLATE_DIR = template_dir or "templates"
    os.makedirs(TEMPLATE_DIR, exist_ok=True)  # 只创建根目录，不创建子目录

    current_ad_count = 0
    current_loop_count = 0
    stop_requested = False
    paused = False
    running = True

    # 获取各组启用的模板
    close_templates = get_templates_by_group('close_ad')
    if not close_templates:
        # 如果没有配置 close_ad 分组，回退到所有 close_ad_* 命名的模板
        close_templates = [t['name'] for t in templates_config if t['enabled'] and t['name'].startswith('close_ad_')]

    while running and current_ad_count < MAX_ADS:
        while paused and running and not stop_requested:
            time.sleep(0.5)
        if stop_requested or not running:
            break

        screencap()
        if handle_popups():
            continue

        if find_template("limit_text"):
            current_step = "检测到上限，停止"
            print("检测到今日广告次数已用完，脚本退出。")
            break

        # 优先点击“再看一个”（从 continue_ad 分组）
        continue_templates = get_templates_by_group('continue_ad')
        pos = None
        for tpl in continue_templates:
            pos = find_template(tpl)
            if pos:
                break
        if pos:
            tap(pos[0], pos[1])
            current_ad_count += 1
            current_loop_count += 1
            current_step = f"观看第 {current_ad_count} 个广告"
            print(f">>> 开始观看第 {current_ad_count} 个广告")
            time.sleep(random.uniform(1, 1.5))
            continue

        # 点击“看广告”入口（从 watch_ad 分组）
        watch_templates = get_templates_by_group('watch_ad')
        pos = None
        for tpl in watch_templates:
            pos = find_template(tpl)
            if pos:
                break
        if pos:
            tap(pos[0], pos[1])
            current_step = "点击看广告按钮"
            print("点击“看广告”按钮，等待广告加载...")
            time.sleep(random.uniform(1, 1.5))
            continue

        # 等待广告结束
        found_tpl, close_pos = wait_and_find_any(close_templates, timeout=TIMEOUT, interval=2)
        if close_pos:
            tap(close_pos[0], close_pos[1])
            current_step = f"关闭广告（{found_tpl}）"
            print(f"广告关闭（模板: {found_tpl}）")
            time.sleep(1)
            continue
        else:
            current_step = "广告超时，尝试恢复"
            print("等待广告结束超时，尝试点击屏幕中央...")
            # 硬编码坐标，可根据屏幕分辨率调整
            tap(540, 1204)
            time.sleep(1)
            screencap()
            pos = None
            for tpl in close_templates:
                pos = find_template(tpl)
                if pos:
                    break
            if pos:
                tap(pos[0], pos[1])
                current_step = "二次点击关闭广告"
                print("二次点击后关闭广告")
                time.sleep(0.5)
                continue

            adb_cmd("shell input swipe 540 1800 540 400 300")
            time.sleep(1)
            screencap()
            for tpl in close_templates:
                pos = find_template(tpl)
                if pos:
                    break
            if pos:
                tap(pos[0], pos[1])
                current_step = "滑动后关闭广告"
                print("滑动后关闭广告")
                time.sleep(1)
                continue

            back()
            time.sleep(1.5)
            screencap()
            pos = find_template("confirm_exit") or find_template("确定")
            if pos:
                tap(pos[0], pos[1])
            time.sleep(1)

        time.sleep(random.uniform(1, 1.5))

    running = False
    current_step = "已停止"
    print(f"脚本运行完毕，总共观看了 {current_ad_count} 个广告。")

# ===== 线程管理 =====
_loop_thread = None

def start_script(max_ads, threshold, timeout, template_dir):
    global _loop_thread, running
    if running:
        return False
    _loop_thread = threading.Thread(target=main_loop, args=(max_ads, threshold, timeout, template_dir))
    _loop_thread.daemon = True
    _loop_thread.start()
    return True

def stop_script():
    global stop_requested, running
    if running:
        stop_requested = True
        running = False
        return True
    return False

def pause_script():
    global paused
    if running and not paused:
        paused = True
        return True
    return False

def resume_script():
    global paused
    if running and paused:
        paused = False
        return True
    return False

def step_script():
    # 暂不支持真正的单步
    return False

# ===== 状态查询 =====
def get_status():
    return {
        "running": running,
        "paused": paused,
        "ad_count": current_ad_count,
        "loop_count": current_loop_count,
        "step": current_step,
        "max_ads": MAX_ADS,
        "threshold": THRESHOLD,
        "timeout": TIMEOUT,
        "template_dir": TEMPLATE_DIR,
    }

def get_screenshot_base64():
    if not os.path.exists(SCREEN_FILE):
        return None
    with open(SCREEN_FILE, 'rb') as f:
        data = f.read()
    return base64.b64encode(data).decode('utf-8')

def get_devices():
    result = subprocess.run("adb devices", shell=True, capture_output=True, text=True)
    lines = result.stdout.strip().splitlines()
    devices = []
    for line in lines[1:]:
        if line.strip() and "device" in line:
            dev = line.split()[0]
            devices.append(dev)
    return devices

# ===== 模板管理操作（group 字段仅用于前端显示）=====
def get_templates():
    return templates_config

def get_templates_grouped():
    groups = {}
    for t in templates_config:
        group = t.get('group', '未分组')
        if group not in groups:
            groups[group] = []
        groups[group].append(t)
    return groups

def add_template(name, label, group, threshold):
    for t in templates_config:
        if t['name'] == name:
            return False
    templates_config.append({
        "name": name,
        "label": label,
        "group": group,
        "enabled": True,
        "threshold": threshold
    })
    save_templates_config()
    return True

def update_template(name, data):
    for t in templates_config:
        if t['name'] == name:
            t.update(data)
            save_templates_config()
            return True
    return False

def delete_template(name):
    global templates_config
    templates_config = [t for t in templates_config if t['name'] != name]
    save_templates_config()
    # 删除对应的图片文件（根目录）
    filepath = os.path.join(TEMPLATE_DIR, f"{name}.png")
    if os.path.exists(filepath):
        os.remove(filepath)
    return True

def save_template_file(name, group, file_data):
    """保存模板图片到根目录（忽略 group）"""
    os.makedirs(TEMPLATE_DIR, exist_ok=True)
    filepath = os.path.join(TEMPLATE_DIR, f"{name}.png")
    with open(filepath, 'wb') as f:
        f.write(file_data)
    return filepath