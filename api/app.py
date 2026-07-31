# app.py
from flask import Flask, request, jsonify
from flask_cors import CORS
import core
import os

app = Flask(__name__)
CORS(app)

# ===== 状态与信息接口 =====
@app.route('/api/status', methods=['GET'])
def status():
    return jsonify(core.get_status())

@app.route('/api/screenshot', methods=['GET'])
def screenshot():
    b64 = core.get_screenshot_base64()
    if b64:
        return jsonify({"image": b64})
    return jsonify({"error": "No screenshot"}), 404

@app.route('/api/devices', methods=['GET'])
def devices():
    return jsonify(core.get_devices())

# ===== 控制接口 =====
@app.route('/api/start', methods=['POST'])
def start():
    data = request.json or {}
    max_ads = data.get('maxAds', 120)
    threshold = data.get('threshold', 0.8)
    timeout = data.get('timeout', 45)
    template_dir = data.get('templateDir', 'templates')
    if core.running:
        return jsonify({"success": False, "message": "脚本已在运行"}), 400
    success = core.start_script(max_ads, threshold, timeout, template_dir)
    return jsonify({"success": success})

@app.route('/api/stop', methods=['POST'])
def stop():
    success = core.stop_script()
    return jsonify({"success": success})

@app.route('/api/pause', methods=['POST'])
def pause():
    success = core.pause_script()
    return jsonify({"success": success})

@app.route('/api/resume', methods=['POST'])
def resume():
    success = core.resume_script()
    return jsonify({"success": success})

@app.route('/api/step', methods=['POST'])
def step():
    success = core.step_script()
    return jsonify({"success": success, "message": "单步执行（模拟）"})

# ===== 模板管理接口 =====
@app.route('/api/templates', methods=['GET'])
def list_templates():
    return jsonify(core.get_templates())

@app.route('/api/templates/grouped', methods=['GET'])
def list_templates_grouped():
    return jsonify(core.get_templates_grouped())

@app.route('/api/templates/groups', methods=['GET'])
def list_groups():
    groups = core.get_templates_grouped()
    return jsonify(list(groups.keys()))

@app.route('/api/templates', methods=['POST'])
def add_template():
    data = request.json
    name = data.get('name')
    label = data.get('label', name)
    group = data.get('group', '未分组')
    threshold = data.get('threshold', core.THRESHOLD)
    if not name:
        return jsonify({"success": False, "message": "缺少模板名称"}), 400
    success = core.add_template(name, label, group, threshold)
    return jsonify({"success": success})

@app.route('/api/templates/<name>', methods=['PUT'])
def update_template(name):
    data = request.json
    update_data = {}
    if 'label' in data:
        update_data['label'] = data['label']
    if 'group' in data:
        update_data['group'] = data['group']
    if 'enabled' in data:
        update_data['enabled'] = data['enabled']
    if 'threshold' in data:
        update_data['threshold'] = data['threshold']
    success = core.update_template(name, update_data)
    return jsonify({"success": success})

@app.route('/api/templates/<name>', methods=['DELETE'])
def delete_template(name):
    success = core.delete_template(name)
    return jsonify({"success": success})

@app.route('/api/templates/upload', methods=['POST'])
def upload_template():
    if 'file' not in request.files:
        return jsonify({"success": False, "message": "未上传文件"}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({"success": False, "message": "文件名为空"}), 400

    name = request.form.get('name')
    if not name:
        name = os.path.splitext(file.filename)[0]

    group = request.form.get('group', '未分组')
    label = request.form.get('label', name)
    threshold = float(request.form.get('threshold', core.THRESHOLD))

    file_data = file.read()
    core.save_template_file(name, group, file_data)

    exists = any(t['name'] == name for t in core.get_templates())
    if not exists:
        core.add_template(name, label, group, threshold)

    return jsonify({"success": True, "name": name, "group": group})

# ===== 健康检查 =====
@app.route('/api/health', methods=['GET'])
def health():
    return jsonify({"status": "ok"})

if __name__ == '__main__':
    os.makedirs(core.TEMPLATE_DIR, exist_ok=True)
    print("=" * 50)
    print("🚀 广告脚本后端启动中...")
    print(f"📁 模板目录: {core.TEMPLATE_DIR}")
    print(f"📄 配置文件: {core.TEMPLATES_CONFIG_FILE}")
    print("=" * 50)
    app.run(host='0.0.0.0', port=5000, debug=False)