import json
import os
import random
import shutil
import threading
import time
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, jsonify, render_template, request, send_from_directory, url_for

load_dotenv()

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}

# server/Move_To_3_Days_Later_Script 里的常驻脚本负责这两步:
#   1) 每天 8:00 把放满 3 天的图片从 .env 配置的文件夹挪进 Reached_3_Days;
#   2) 8:00-16:00 之间把 Reached_3_Days 里的图片匀速挪进 releasing。
# 网页/App 浏览、计数用到的都是 releasing 子文件夹的内容。
RELEASING_DIR_NAME = "releasing"

# 固定的文件夹 key,对应 .env 中的配置项
FOLDER_KEYS = [
    "Small_To_Remember",
    "Large_To_Remember",
    "ToDo",
    "Special_Picked_L",
    "Special_Picked_S",
]

# "精"文件夹:浏览页里的"移到精"按钮会把图片挪进对应的精文件夹 ——
# 大(Large_To_Remember) -> Special_Picked_L,小(Small_To_Remember) -> Special_Picked_S。
# ToDo 和精文件夹本身不显示这个按钮(不在映射表里)。每个精文件夹每天 8:00
# 由 Move_To_3_Days_Later_Script 清理,各自最多保留 50 张(从最旧的删)。
SPECIAL_PICKED_FOR_KEY = {
    "Large_To_Remember": "Special_Picked_L",
    "Small_To_Remember": "Special_Picked_S",
}
SPECIAL_PICKED_KEYS = set(SPECIAL_PICKED_FOR_KEY.values())

# ToDo / 精文件夹不走"放满 3 天才放出"的流程:文件夹里一有图片就要
# 立刻在网页/小部件里看到。跟 Move_To_3_Days_Later_Script 那边保持一致
# (那边也会跳过这些 key)。
IMMEDIATE_FOLDER_KEYS = {"ToDo"} | SPECIAL_PICKED_KEYS

# 两个"精"文件夹的全屏查看页里有个"30d"按钮,点了会把图片挪进对应的 30d 文件夹
# (Special_Picked_L -> 30d_L,Special_Picked_S -> 30d_S)暂存 30 天。
# 每个 30d 文件夹里的 records.json 记录着加入的图片和日期: {文件名: "YYYY-MM-DD"}。
# server/Everyday_30_days_Check/check_30_days.py 每天 8:00 检查这些记录,
# 满 30 天的图片会被挪回对应精文件夹的 releasing,并清掉记录。
# 这两个文件夹不算 FOLDER_KEYS,首页/小部件不会单独显示它们。
THIRTY_DAYS_FOR_SPECIAL_KEY = {
    "Special_Picked_L": "30d_L",
    "Special_Picked_S": "30d_S",
}
THIRTY_DAYS_FOLDER_KEYS = ["30d_L", "30d_S"]
RECORDS_FILENAME = "records.json"
RECORDS_LOCK = threading.Lock()

# "删除"/"移到精"支持撤销:被删除的图片先挪进各自文件夹下的这个隐藏子目录
# (而不是直接从磁盘抹掉),撤销时再挪回 releasing。撤销栈最多记录这么多步,
# 超出的最老一步会被"finalize"——如果是删除操作,这时才真正把文件从磁盘删掉。
TRASH_DIR_NAME = ".trash"
UNDO_MAX_STEPS = 5
UNDO_STACK = []


def load_folders():
    folders = {}
    for key in FOLDER_KEYS:
        raw = os.environ.get(key)
        if raw:
            path = Path(raw).expanduser()
            folders[key] = path
    return folders


FOLDERS = load_folders()


def load_thirty_days_folders():
    folders = {}
    for key in THIRTY_DAYS_FOLDER_KEYS:
        raw = os.environ.get(key)
        if raw:
            folders[key] = Path(raw).expanduser()
    return folders


THIRTY_DAYS_FOLDERS = load_thirty_days_folders()

app = Flask(__name__)


@app.context_processor
def inject_asset_version():
    # WebView 对静态资源缓存比较激进,style.css 改了内容却不改文件名的话
    # 客户端可能还在用旧样式。这里拿文件的修改时间当版本号拼到 URL 后面,
    # 内容一变 URL 就变,强制客户端重新拉取。
    try:
        mtime = os.path.getmtime(os.path.join(app.static_folder, "style.css"))
        version = str(int(mtime))
    except OSError:
        version = "0"
    return {"asset_version": version}


def get_folder_path(key):
    if key not in FOLDER_KEYS:
        abort(404, description=f"未知的文件夹 key: {key}")
    path = FOLDERS.get(key)
    if path is None:
        abort(404, description=f"文件夹 key '{key}' 未在 .env 中配置")
    return path


def flush_immediate_folder(key, base_path: Path) -> None:
    """对 IMMEDIATE_FOLDER_KEYS 里的文件夹(目前是 ToDo):把根目录下新出现的
    图片直接搬进 releasing 子文件夹,不经过 Reached_3_Days 和放出窗口,做到
    "一放进去就能立刻看到"。"""
    if not base_path.exists():
        return
    releasing_path = base_path / RELEASING_DIR_NAME
    for entry in list_images(base_path):
        releasing_path.mkdir(parents=True, exist_ok=True)
        dest = releasing_path / entry.name
        if dest.exists():
            stem, suffix = dest.stem, dest.suffix
            dest = releasing_path / f"{stem}_{int(time.time())}{suffix}"
        entry.rename(dest)


def get_releasing_path(key):
    """浏览/展示用的目录:每天匀速放出的图片会被移动脚本放进这个子文件夹。"""
    base_path = get_folder_path(key)
    if key in IMMEDIATE_FOLDER_KEYS:
        flush_immediate_folder(key, base_path)
    return base_path / RELEASING_DIR_NAME


def list_images(path: Path):
    """列出目录下所有图片,按修改时间从旧到新排序。"""
    if path is None or not path.exists():
        return []
    items = [
        entry
        for entry in path.iterdir()
        if entry.is_file() and entry.suffix.lower() in IMAGE_EXTENSIONS
    ]
    items.sort(key=lambda p: p.stat().st_mtime)  # 旧 -> 新
    return items


@app.route("/")
def index():
    summaries = []
    for key in FOLDER_KEYS:
        path = FOLDERS.get(key)
        configured = path is not None
        count = len(list_images(get_releasing_path(key))) if configured else 0
        summaries.append({
            "key": key,
            "configured": configured,
            "path": str(path) if configured else None,
            "count": count,
        })
    return render_template("index.html", folders=summaries)


@app.route("/api/folders")
def api_folders():
    result = []
    for key in FOLDER_KEYS:
        path = FOLDERS.get(key)
        configured = path is not None
        count = len(list_images(get_releasing_path(key))) if configured else 0
        result.append({
            "key": key,
            "name": key,
            "configured": configured,
            "count": count,
            "browse_url": url_for("browse", key=key, _external=True) if configured else None,
        })
    return jsonify(result)


@app.route("/api/folders/<key>/count")
def api_folder_count(key):
    count = len(list_images(get_releasing_path(key)))
    return jsonify({
        "key": key,
        "name": key,
        "count": count,
        "browse_url": url_for("browse", key=key, _external=True),
    })


@app.route("/browse/<key>")
def browse(key):
    path = get_releasing_path(key)
    images = list_images(path)
    return render_template(
        "gallery.html",
        key=key,
        images=[img.name for img in images],
        count=len(images),
    )


def _is_android_request() -> bool:
    """安卓手机端(客户端 GalleryActivity 的 WebView 以及手机浏览器)的
    User-Agent 里都带 "Android"。安卓端全屏浏览时不提供"移到精"和"30d"功能。"""
    return "android" in request.headers.get("User-Agent", "").lower()


@app.route("/view/<key>/<int:index>")
def view_image(key, index):
    path = get_releasing_path(key)
    images = list_images(path)
    if not images:
        abort(404, description="该文件夹下没有图片")
    index = max(0, min(index, len(images) - 1))
    if key in SPECIAL_PICKED_KEYS and len(images) > 1:
        # 两个精文件夹:概览仍按从旧到新排,但全屏切换时随机跳到另一张
        # (不按顺序,所以序号也会随机变化,比如 1/8 之后可能是 5/8)。
        choices = [i for i in range(len(images)) if i != index]
        prev_index = random.choice(choices)
        next_index = random.choice(choices)
        if len(choices) > 1:
            while next_index == prev_index:
                next_index = random.choice(choices)
    else:
        prev_index = index - 1 if index > 0 else None
        next_index = index + 1 if index < len(images) - 1 else None
    return render_template(
        "view.html",
        key=key,
        filename=images[index].name,
        index=index,
        total=len(images),
        prev_index=prev_index,
        next_index=next_index,
        show_pick=key in SPECIAL_PICKED_FOR_KEY and not _is_android_request(),
        show_30d=key in THIRTY_DAYS_FOR_SPECIAL_KEY and not _is_android_request(),
        # 安卓端全屏浏览时,"大/小"文件夹提供"3天后"按钮(把图片挪回父文件夹重新等 3 天);
        # ToDo/精文件夹是立刻显示的,不走 3 天流程,不显示这个按钮。
        show_postpone=key not in IMMEDIATE_FOLDER_KEYS and _is_android_request(),
    )


@app.route("/media/<key>/<path:filename>")
def media(key, filename):
    path = get_releasing_path(key)
    return send_from_directory(path, filename)


def _is_plain_filename(filename: str) -> bool:
    """只允许普通文件名,不允许路径分隔符/上跳,防止越权访问其它目录。"""
    return filename not in ("", ".", "..") and "/" not in filename and "\\" not in filename


def _unique_name(dir_path: Path, filename: str) -> str:
    """如果 dir_path 下已经有同名文件,拼上时间戳避免覆盖。"""
    if not (dir_path / filename).exists():
        return filename
    stem, suffix = Path(filename).stem, Path(filename).suffix
    return f"{stem}_{int(time.time())}{suffix}"


def _finalize_undo_entry(entry: dict) -> None:
    """一步操作被挤出撤销栈(超过 UNDO_MAX_STEPS)后彻底定型:
    删除操作这时才真正从磁盘上抹掉暂存的文件;移到精/3天后的操作本来就已经是
    最终状态,不用处理。"""
    if entry["action"] == "delete":
        base_path = get_folder_path(entry["key"])
        trash_file = base_path / TRASH_DIR_NAME / entry["trash_name"]
        if trash_file.is_file():
            trash_file.unlink()


def _push_undo(entry: dict) -> None:
    UNDO_STACK.append(entry)
    while len(UNDO_STACK) > UNDO_MAX_STEPS:
        _finalize_undo_entry(UNDO_STACK.pop(0))


@app.route("/api/pick/<key>/<path:filename>", methods=["POST"])
def pick_image(key, filename):
    """"移到精"按钮:把图片从当前文件夹的 releasing 挪进对应的精文件夹
    (大 -> Special_Picked_L,小 -> Special_Picked_S)的 releasing。
    保留原修改时间,方便按新旧排序/清理;支持撤销。安卓手机端不提供该功能。"""
    if _is_android_request():
        abort(403, description="安卓端不支持移到精")
    if not _is_plain_filename(filename):
        abort(400, description="非法文件名")
    target_key = SPECIAL_PICKED_FOR_KEY.get(key)
    if target_key is None:
        abort(400, description=f"'{key}' 文件夹不支持移到精")

    src = get_releasing_path(key) / filename
    if not src.is_file():
        abort(404, description="图片不存在或已被处理")

    original_mtime = src.stat().st_mtime

    sp_releasing = get_releasing_path(target_key)
    sp_releasing.mkdir(parents=True, exist_ok=True)
    dest_name = _unique_name(sp_releasing, filename)

    src.rename(sp_releasing / dest_name)

    _push_undo({
        "action": "pick",
        "key": key,
        "target": target_key,
        "filename": filename,
        "picked_name": dest_name,
        "mtime": original_mtime,
    })

    return jsonify({"ok": True, "undo_count": len(UNDO_STACK)})


def _load_records(folder_path: Path) -> dict:
    records_path = folder_path / RECORDS_FILENAME
    if not records_path.is_file():
        return {}
    try:
        data = json.loads(records_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_records(folder_path: Path, records: dict) -> None:
    """先写临时文件再替换,避免后台脚本同一时刻读到写了一半的 records.json。"""
    folder_path.mkdir(parents=True, exist_ok=True)
    records_path = folder_path / RECORDS_FILENAME
    tmp_path = folder_path / (RECORDS_FILENAME + ".tmp")
    tmp_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, records_path)


@app.route("/api/30d/<key>/<path:filename>", methods=["POST"])
def move_to_30d(key, filename):
    """精文件夹里的"30d"按钮:把图片从精文件夹的 releasing 挪进对应的 30d 文件夹
    (Special_Picked_L -> 30d_L,Special_Picked_S -> 30d_S),
    并在该 30d 文件夹的 records.json 里记下加入日期。安卓手机端不提供该功能。"""
    if _is_android_request():
        abort(403, description="安卓端不支持 30d")
    if not _is_plain_filename(filename):
        abort(400, description="非法文件名")
    target_key = THIRTY_DAYS_FOR_SPECIAL_KEY.get(key)
    if target_key is None:
        abort(400, description=f"'{key}' 文件夹不支持移到 30d")
    target_path = THIRTY_DAYS_FOLDERS.get(target_key)
    if target_path is None:
        abort(404, description=f"文件夹 key '{target_key}' 未在 .env 中配置")

    src = get_releasing_path(key) / filename
    if not src.is_file():
        abort(404, description="图片不存在或已被处理")

    target_path.mkdir(parents=True, exist_ok=True)
    dest_name = _unique_name(target_path, filename)
    shutil.move(str(src), str(target_path / dest_name))

    today = time.strftime("%Y-%m-%d")
    with RECORDS_LOCK:
        records = _load_records(target_path)
        records[dest_name] = today
        _save_records(target_path, records)

    return jsonify({"ok": True, "filename": dest_name, "date": today})


@app.route("/api/postpone/<key>/<path:filename>", methods=["POST"])
def postpone(key, filename):
    """"3天后"按钮:把图片从 releasing 挪回最上层文件夹(父文件夹),重置修改时间,
    回到流程最开始 —— 等再放满 3 天、且轮到当天的放出窗口,才会又出现在 releasing 里。
    支持撤销。"""
    if not _is_plain_filename(filename):
        abort(400, description="非法文件名")
    if key in IMMEDIATE_FOLDER_KEYS:
        abort(400, description=f"'{key}' 不使用 3 天后机制,无法推迟")

    releasing_path = get_releasing_path(key)
    base_path = get_folder_path(key)

    src = releasing_path / filename
    if not src.is_file():
        abort(404, description="图片不存在或已被处理")

    original_mtime = src.stat().st_mtime

    base_path.mkdir(parents=True, exist_ok=True)
    dest_name = _unique_name(base_path, filename)
    dest = base_path / dest_name

    src.rename(dest)
    now = time.time()
    os.utime(dest, (now, now))  # 重置修改时间,让 3 天计时重新开始

    _push_undo({
        "action": "postpone",
        "key": key,
        "filename": filename,
        "postponed_name": dest_name,
        "mtime": original_mtime,
    })

    return jsonify({"ok": True, "undo_count": len(UNDO_STACK)})


@app.route("/api/delete/<key>/<path:filename>", methods=["POST"])
def delete_image(key, filename):
    """删除按钮:把图片挪进 .trash 暂存(而不是立刻从磁盘抹掉),这样撤销栈里
    还留着这一步时可以恢复;真正的永久删除发生在这一步被挤出撤销栈的时候。"""
    if not _is_plain_filename(filename):
        abort(400, description="非法文件名")

    releasing_path = get_releasing_path(key)
    target = releasing_path / filename
    if not target.is_file():
        abort(404, description="图片不存在或已被处理")

    base_path = get_folder_path(key)
    trash_dir = base_path / TRASH_DIR_NAME
    trash_dir.mkdir(parents=True, exist_ok=True)

    original_mtime = target.stat().st_mtime
    trash_name = _unique_name(trash_dir, filename)
    trash_path = trash_dir / trash_name
    target.rename(trash_path)
    # 把 .trash 里文件的 mtime 记成删除时刻:Move_To_3_Days_Later_Script 每天
    # 8:00 检查 .trash,超过 50 张时按 mtime 从旧到新清掉(也就是最早删除的先删)。
    # 撤销时用的是下面 undo 记录里的 original_mtime,不受影响。
    now = time.time()
    os.utime(trash_path, (now, now))

    _push_undo({
        "action": "delete",
        "key": key,
        "filename": filename,
        "trash_name": trash_name,
        "mtime": original_mtime,
    })

    return jsonify({"ok": True, "undo_count": len(UNDO_STACK)})


@app.route("/api/undo/status")
def undo_status():
    return jsonify({"count": len(UNDO_STACK)})


@app.route("/api/undo", methods=["POST"])
def undo():
    """撤销栈顶的一步操作(删除、移到精或3天后),把图片挪回 releasing。"""
    if not UNDO_STACK:
        abort(400, description="没有可撤销的操作")

    entry = UNDO_STACK.pop()
    key = entry["key"]
    base_path = get_folder_path(key)
    releasing_path = get_releasing_path(key)
    releasing_path.mkdir(parents=True, exist_ok=True)

    if entry["action"] == "delete":
        src = base_path / TRASH_DIR_NAME / entry["trash_name"]
    elif entry["action"] == "postpone":
        src = base_path / entry["postponed_name"]
    else:  # pick:从对应的精文件夹挪回原来所在的文件夹
        src = get_releasing_path(entry["target"]) / entry["picked_name"]

    if not src.is_file():
        abort(404, description="要撤销的图片已不存在,可能已被其它流程处理")

    dest_name = _unique_name(releasing_path, entry["filename"])
    dest = releasing_path / dest_name
    src.rename(dest)
    os.utime(dest, (entry["mtime"], entry["mtime"]))

    # 撤销后直接跳到这张图在画廊里现在的位置,而不是退回到网格页。
    images = list_images(releasing_path)
    index = next((i for i, img in enumerate(images) if img.name == dest_name), 0)

    return jsonify({
        "ok": True,
        "action": entry["action"],
        "key": key,
        "filename": dest_name,
        "index": index,
        "remaining": len(UNDO_STACK),
    })


if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    app.run(host=host, port=port)
