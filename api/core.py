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
TEMPLATE_DIR = "templates"
THRESHOLD = 0.8
MAX_ADS = 120
TIMEOUT = 45
ADB_DEVICE = ""

# ADB 绝对路径（请根据你的环境修改）
ADB_PATH = r"D:\Brush ads\platform-tools-latest-windows\platform-tools\adb.exe"

# ===== 模板管理 =====
TEMPLATES_CONFIG_FILE = "templates.json"
templates_config = []

def load_templates_config():
    global templates_config
    if os.path.exists(TEMPLATES_CONFIG_FILE):
        with open(TEMPLATES_CONFIG_FILE, 'r', encoding='utf-8') as f:
            templates_config = json.load(f)
        for t in templates_config:
            if 'group' not in t:
                t['group'] = t.get('label', t['name'])
            if t.get('threshold', 0.8) > 1.0 or t.get('threshold', 0.8) < 0.1:
                print(f"[FIX] 修正阈值: {t['name']} 从 {t.get('threshold', 0.8)} -> 0.80")
                t['threshold'] = 0.8
            # 确保 priority 字段存在
            if 'priority' not in t:
                t['priority'] = 0
    else:
        templates_config = [
            {"name": "watch_ad", "label": "首页看广告入口", "group": "watch_ad", "enabled": True, "threshold": 0.80, "priority": 0},
            {"name": "close_ad_1", "label": "广告结束关闭(样式1)", "group": "close_ad", "enabled": True, "threshold": 0.80, "priority": 0},
            {"name": "close_ad_2", "label": "广告结束关闭(样式2)", "group": "close_ad", "enabled": True, "threshold": 0.80, "priority": 1},
            {"name": "continue_ad", "label": "再看一个继续", "group": "continue_ad", "enabled": True, "threshold": 0.80, "priority": 0},
            {"name": "popup_cancel", "label": "弹窗取消", "group": "popup", "enabled": True, "threshold": 0.82, "priority": 0},
            {"name": "popup_close", "label": "通用弹窗关闭", "group": "popup", "enabled": True, "threshold": 0.78, "priority": 1},
            {"name": "update_close", "label": "更新提示关闭", "group": "popup", "enabled": True, "threshold": 0.75, "priority": 2},
            {"name": "cancel", "label": "取消按钮", "group": "popup", "enabled": False, "threshold": 0.80, "priority": 3},
            {"name": "skip", "label": "跳过按钮", "group": "popup", "enabled": True, "threshold": 0.80, "priority": 4},
            {"name": "live_exit_1", "label": "直播退出(样式1)", "group": "live_exit", "enabled": True, "threshold": 0.80, "priority": 0},
            {"name": "live_exit_2", "label": "直播退出(样式2)", "group": "live_exit", "enabled": True, "threshold": 0.80, "priority": 1},
            {"name": "live_exit_confirm", "label": "退出直播确认", "group": "live_exit", "enabled": True, "threshold": 0.80, "priority": 2},
            {"name": "limit_text", "label": "次数已达上限", "group": "limit", "enabled": True, "threshold": 0.85, "priority": 0},
            {"name": "confirm_exit", "label": "确认退出(返回键)", "group": "popup", "enabled": True, "threshold": 0.80, "priority": 5},
        ]
        save_templates_config()

def save_templates_config():
    with open(TEMPLATES_CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(templates_config, f, indent=2, ensure_ascii=False)

load_templates_config()

def get_groups():
    groups = {}
    for t in templates_config:
        group = t.get('group', '未分组')
        if group not in groups:
            groups[group] = []
        groups[group].append(t)
    return groups

def get_templates_by_group(group_name):
    """返回该分组下启用的模板名称列表，按 priority 升序排列"""
    filtered = [t for t in templates_config if t.get('group') == group_name and t.get('enabled', True)]
    filtered.sort(key=lambda x: x.get('priority', 0))
    return [t['name'] for t in filtered]

# ===== ADB 基础函数 =====
def adb_cmd(cmd):
    prefix = f'"{ADB_PATH}"'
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

    subprocess.run(f'"{ADB_PATH}" shell screencap /sdcard/screen.png', shell=True, capture_output=False)
    time.sleep(0.2)
    subprocess.run(f'"{ADB_PATH}" pull /sdcard/screen.png {SCREEN_FILE}', shell=True, capture_output=False)
    time.sleep(0.2)
    subprocess.run(f'"{ADB_PATH}" shell rm /sdcard/screen.png', shell=True, capture_output=False)
    time.sleep(0.1)

    if os.path.exists(SCREEN_FILE) and os.path.getsize(SCREEN_FILE) > 1000:
        print(f"[OK] 截图成功，大小: {os.path.getsize(SCREEN_FILE)} 字节")
    else:
        print(f"[WARN] 截图文件可能有问题，大小: {os.path.getsize(SCREEN_FILE) if os.path.exists(SCREEN_FILE) else 0} 字节")

def tap(x, y):
    offset_x = random.randint(-3, 3)
    offset_y = random.randint(-3, 3)
    adb_cmd(f"shell input tap {x + offset_x} {y + offset_y}")

def back():
    adb_cmd("shell input keyevent 4")

# ===== 模板匹配 =====
def find_template(template_name, threshold=None):
    tpl_path = os.path.join(TEMPLATE_DIR, f"{template_name}.png")
    if not os.path.exists(tpl_path):
        return None

    img = cv2.imread(SCREEN_FILE)
    template = cv2.imread(tpl_path)
    if img is None:
        print(f"[ERROR] 无法读取截图文件: {SCREEN_FILE}")
        return None
    if template is None:
        print(f"[ERROR] 无法读取模板文件: {tpl_path}")
        return None
    if template.shape[0] > img.shape[0] or template.shape[1] > img.shape[1]:
        print(f"[WARN] 模板比截图大，无法匹配: {template_name}")
        return None

        # 🔧 修改：始终使用全局 THRESHOLD，忽略模板自身的阈值
        if threshold is None:
            threshold = THRESHOLD

    res = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val >= threshold:
        h, w = template.shape[:2]
        cx = max_loc[0] + w // 2
        cy = max_loc[1] + h // 2
        print(f"[FOUND] {template_name} ({cx},{cy}) confidence:{max_val:.2f}")
        return (cx, cy)
    print(f"[NOT FOUND] {template_name} confidence:{max_val:.2f} < threshold:{threshold}")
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
    current_interval = interval
    while time.time() - start < timeout:
        screencap()
        for tpl in template_list:
            pos = find_template(tpl)
            if pos:
                return tpl, pos
        current_interval = min(current_interval * 1.2, 10)
        time.sleep(current_interval)
    return None, None

def handle_popups():
    popup_names = get_templates_by_group('popup')
    for pop in popup_names:
        pos = find_template(pop)
        if pos:
            tap(pos[0], pos[1])
            print(f"关闭弹窗: {pop}")
            time.sleep(1)
            return True
    return False

# ===== 恢复操作 =====
def _do_recovery():
    print("尝试恢复操作...")
    tap(540, 1204)
    time.sleep(1)
    screencap()
    adb_cmd("shell input swipe 540 1800 540 400 300")
    time.sleep(1)
    screencap()
    back()
    time.sleep(1.5)
    screencap()
    pos = find_template("confirm_exit") or find_template("确定")
    if pos:
        tap(pos[0], pos[1])
    time.sleep(1)

# ===== 主循环 =====
def main_loop(max_ads, threshold, timeout, template_dir):
    global running, paused, stop_requested, current_ad_count, current_loop_count, current_step, THRESHOLD, TIMEOUT, MAX_ADS, TEMPLATE_DIR
    try:
        MAX_ADS = max_ads
        THRESHOLD = threshold
        TIMEOUT = timeout
        TEMPLATE_DIR = template_dir or "templates"
        os.makedirs(TEMPLATE_DIR, exist_ok=True)

        current_ad_count = 0
        current_loop_count = 0
        stop_requested = False
        paused = False
        running = True

        close_templates = get_templates_by_group('close_ad')
        if not close_templates:
            close_templates = [t['name'] for t in templates_config if t['enabled'] and t['name'].startswith('close_ad_')]

        print(f"[INFO] 开始运行，最大广告数: {MAX_ADS}，阈值: {THRESHOLD}，超时: {TIMEOUT}s")
        print(f"[INFO] 关闭模板列表: {close_templates}")
        print(f"[INFO] 看广告模板列表: {get_templates_by_group('watch_ad')}")
        print(f"[INFO] 继续模板列表: {get_templates_by_group('continue_ad')}")

        while running and current_ad_count < MAX_ADS:
            while paused and running and not stop_requested:
                time.sleep(0.5)
            if stop_requested or not running:
                break

            print(f"[STEP] 开始第 {current_ad_count + 1} 轮")
            screencap()

            if handle_popups():
                continue

            if find_template("limit_text"):
                current_step = "检测到上限，停止"
                print("检测到今日广告次数已用完，脚本退出。")
                break

            # 优先点击“再看一个”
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

            # 点击“看广告”入口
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
                # 固定等待（方案五）
                wait_time = 45  # 40秒广告 + 4秒缓冲
                print(f"[WAIT] 广告播放中，固定等待 {wait_time} 秒（期间不截图）...")
                time.sleep(wait_time)
                screencap()
                print(f"[WAIT] 等待结束，尝试查找关闭按钮...")
                found_tpl, close_pos = wait_and_find_any(close_templates, timeout=10, interval=1)
                if close_pos:
                    tap(close_pos[0], close_pos[1])
                    current_step = f"关闭广告（{found_tpl}）"
                    print(f"广告关闭（模板: {found_tpl}）")
                    time.sleep(1)
                    continue
                else:
                    print("[WARN] 固定等待后未找到关闭按钮，进入超时恢复流程...")
                    current_step = "广告超时，尝试恢复"
                    _do_recovery()
                    continue

            # 兜底
            print("[WARN] 未找到看广告入口，进入等待关闭兜底逻辑...")
            found_tpl, close_pos = wait_and_find_any(close_templates, timeout=TIMEOUT, interval=2)
            if close_pos:
                tap(close_pos[0], close_pos[1])
                current_step = f"关闭广告（{found_tpl}）"
                print(f"广告关闭（模板: {found_tpl}）")
                time.sleep(1)
                continue
            else:
                current_step = "广告超时，尝试恢复"
                print("等待广告结束超时，尝试恢复...")
                _do_recovery()
                continue

        running = False
        current_step = "已停止"
        print(f"脚本运行完毕，总共观看了 {current_ad_count} 个广告。")

    except Exception as e:
        print(f"[ERROR] 主循环异常: {e}")
        import traceback
        traceback.print_exc()
    finally:
        running = False
        current_step = "异常终止或已停止"
        print("[INFO] 状态已重置，可以再次启动")

# ===== 线程管理 =====
_loop_thread = None

def start_script(max_ads, threshold, timeout, template_dir):
    global _loop_thread, running
    if running:
        print("[WARN] 检测到 running 残留，强制重置")
        running = False
        _loop_thread = None
    if running:
        return False
    print("[DEBUG] 准备启动线程...")
    _loop_thread = threading.Thread(target=main_loop, args=(max_ads, threshold, timeout, template_dir))
    _loop_thread.daemon = True
    _loop_thread.start()
    print("[DEBUG] 线程已启动")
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
    import subprocess
    import os
    print("[DEBUG] 开始获取设备列表...")
    try:
        result = subprocess.run(f'"{ADB_PATH}" devices', shell=True, capture_output=True, text=True, timeout=5)
        print(f"[DEBUG] 返回码: {result.returncode}")
        print(f"[DEBUG] 标准输出: {result.stdout}")
        print(f"[DEBUG] 错误输出: {result.stderr}")

        if result.returncode != 0:
            print(f"[ERROR] adb 命令执行失败，返回码 {result.returncode}")
            return []

        lines = result.stdout.strip().splitlines()
        devices = []
        for line in lines[1:]:
            line = line.strip()
            if line and "device" in line:
                dev = line.split()[0]
                devices.append(dev)
        print(f"[DEBUG] 解析到的设备: {devices}")
        return devices
    except Exception as e:
        print(f"[ERROR] get_devices 异常: {e}")
        import traceback
        traceback.print_exc()
        return []

# ===== 模板管理 =====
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
        "threshold": threshold,
        "priority": 0  # 新增优先级字段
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
    filepath = os.path.join(TEMPLATE_DIR, f"{name}.png")
    if os.path.exists(filepath):
        os.remove(filepath)
    return True

def save_template_file(name, group, file_data):
    os.makedirs(TEMPLATE_DIR, exist_ok=True)
    filepath = os.path.join(TEMPLATE_DIR, f"{name}.png")
    with open(filepath, 'wb') as f:
        f.write(file_data)
    return filepath