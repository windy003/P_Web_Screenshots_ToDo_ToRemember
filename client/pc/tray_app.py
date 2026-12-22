"""
Win11 桌面仪表盘客户端。

- 启动后在桌面上显示一个无边框、可拖动的白底紧凑小部件(样式照搬安卓桌面小部件):
  顶部橙色标题(例如"融富府"),下面显示「大 / 小 / 待 / 精大 / 精小」;
  名称形如 "融富府-大 / 融富府-小 / 融富府-待 / 融富府-精大 / 融富府-精小" 的文件夹
  会自动合并到同一个标题下。已有"大/小"但没有"精大/精小"配置时,启动时会自动补齐
  精大(Special_Picked_L)/精小(Special_Picked_S)这两个文件夹。
  小部件位置会记住,下次启动自动恢复。
- 仪表盘像桌面小部件一样工作:始终压在所有普通应用窗口的最底层(其它应用窗口盖在它上面,
  点击它也不会跳到其它窗口上面),按 Win+D 显示桌面时会自动恢复显示,而且不修改系统桌面
  窗口,不会出现桌面变黑的问题。
- 系统托盘里只保留一个用于控制的主图标(不再为每个文件夹显示带数字的图标数据),
  右键菜单里有"显示仪表盘"、"新建文件夹"、"刷新"、"重启"、"退出"。
- "新建文件夹"会弹出一个小窗口,输入:
    名称  - 卡片上显示的名字
    URL   - 服务端某个文件夹的 API 地址,例如 http://127.0.0.1:5000/api/folders/ToDo/count
- 卡片底色可以在新建/编辑时选择:蓝色、绿色、橙色;不选(自动)时保持原来的规则:
  URL 指向 ToDo 文件夹为橙色,名称以"华隆"开头为红色,其余为蓝色
  (但"华隆"的 ToDo 图标仍然是橙色,待办的橙色优先)。手动选择的颜色优先于自动规则。
- 按住小部件任意位置(标题或某一行)即可拖动;右键某一行可以"编辑(E)"修改
  名称/URL/背景颜色,也可以"删除(D)"、"浏览图片(O)"、"立即刷新(S)"、"建立HTTP API服务器(H)"等。
- "建立HTTP API服务器(H)":在本机开一个 HTTP 反向代理,监听局域网,
  把请求转发到该图标 URL 所在的远程主机(通常是 Tailscale 地址)。这样手机等设备
  不需要安装 Tailscale,只要和这台电脑在同一个局域网,直接用这台电脑的局域网 IP
  加代理端口就能访问远程服务。同一个远程主机只需建立一次,配置会保存到 config.json,
  下次启动自动恢复。代理建立后这个菜单项会变成"编辑HTTP API服务器(H)",点击可以
  查看/修改端口,或者停止该代理。
- 所有已创建的文件夹配置和仪表盘位置会保存到 config.json,下次启动自动恢复。
"""

import datetime
import json
import queue
import socket
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import messagebox
from urllib.parse import urlsplit

import pystray
import requests
from PIL import Image, ImageDraw, ImageFont

# 这个工具只请求本机/局域网内的服务端,trust_env=False 让它彻底不理会系统/用户环境变量里
# 配置的 HTTP_PROXY / HTTPS_PROXY / ALL_PROXY,避免这些代理把本地请求绕道劫持导致请求失败。
SESSION = requests.Session()
SESSION.trust_env = False

# ---- 排查"刚启动时图标要等很久才显示数据"专用的调试日志 ----
# 定位完问题之后可以把这段和下面的 debug_log(...) 调用一起删掉。
DEBUG_LOG_PATH = Path(__file__).resolve().parent / "tray_debug.log"
_debug_log_lock = threading.Lock()


def debug_log(message):
    line = f"{datetime.datetime.now():%H:%M:%S.%f} [{threading.current_thread().name}] {message}"
    with _debug_log_lock:
        try:
            with DEBUG_LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

CONFIG_PATH = Path(__file__).resolve().parent / "config.json"
POLL_INTERVAL_SECONDS = 60
# 启动时如果一次性创建很多个托盘图标,每个图标"添加"+"第一次刷新数字"这两次
# Shell 通知几乎同时发生,短时间内挤给资源管理器(Explorer)一大堆图标重绘请求,
# 它可能来不及及时重绘,表现为图标在任务栏上卡在占位符很久才真正显示出数字。
# 这里在依次创建每个图标之间插入一点间隔,把这些通知错开发送,减轻突发压力。
ICON_STARTUP_STAGGER_SECONDS = 0.3
# 刚启动/刚失败时数据还没拿到,不想让用户对着"?"等满一整个 30 秒轮询周期
# (常见于开机自启时网络还没就绪、或服务端刚好还没起来)。所以失败时先用更短的
# 间隔连续重试一阵子,拿到数据或重试次数用完了才退回正常的 30 秒轮询。
FAST_RETRY_SECONDS = 1
FAST_RETRY_ATTEMPTS = 15
# requests 的 timeout 如果只传一个数字,连接和读取各自都能用满这个时间——网络还没就绪时
# "连不上"这一步本身就可能卡满这么久,retry 间隔再短也没用。这里把连接超时单独调短,
# 连不上就很快失败去重试;读取超时保持宽松一点,避免服务端正常响应慢被误判成失败。
CONNECT_TIMEOUT_SECONDS = 1.5
READ_TIMEOUT_SECONDS = 6
ICON_BG_COLOR = (66, 133, 244)  # 默认蓝色背景
ICON_TEXT_COLOR = (255, 255, 255)  # 固定白色数字
ICON_TODO_BG_COLOR = (245, 124, 0)  # ToDo 文件夹用橙色背景,便于一眼区分
ICON_HUALONG_BG_COLOR = (211, 47, 47)  # 华隆的图标用红色背景,和融富府区分开
# 用户可以在新建/编辑图标时选择的背景颜色(key 保存到 config.json 的 "color" 字段)。
# 没有这个字段(或者值为 "auto")时按下面的自动规则决定底色。
ICON_COLOR_CHOICES = (
    ("blue", "蓝色", ICON_BG_COLOR),
    ("green", "绿色", (52, 168, 83)),
    ("orange", "橙色", ICON_TODO_BG_COLOR),
)
ICON_COLOR_RGB = {key: rgb for key, _label, rgb in ICON_COLOR_CHOICES}
# URL 里出现这个文件夹名(不区分大小写)就认为这个图标监视的是 ToDo 文件夹。
TODO_FOLDER_KEY = "todo"
# 名称以这个前缀开头的图标算作"华隆"的图标。
HUALONG_NAME_PREFIX = "华隆"
# 示例地址,仅供参考:把 IP、端口换成你自己服务端的实际值,
# key 换成 Small_To_Remember / Large_To_Remember / ToDo 之一。
EXAMPLE_URL = "http://192.168.2.56:5000/api/folders/ToDo/count"


def load_config():
    data = {}
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    if isinstance(data, list):
        # 旧版本 config.json 本身就是图标数组,自动迁移成新结构(不丢已有图标)。
        data = {"icons": data, "proxies": []}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("icons", [])
    data.setdefault("proxies", [])
    return data


def save_config(config):
    CONFIG_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")


def get_lan_ip():
    """获取本机在局域网里的 IP,用来提示手机应该访问哪个地址。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # 不需要真的能连通,只是借此拿到出口网卡的局域网 IP
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


# 转发"请求"给远程服务端时,这些是逐跳头,以及 Host/Content-Length 需要
# 由 requests 库根据实际请求内容重新生成,不能照抄客户端发来的原始值。
_REQUEST_STRIP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length",
}
# 把远程"响应"传回客户端时,Content-Length 由我们读到的实际字节数重新计算并单独发送,
# 不能沿用远程响应头里的 Content-Length(否则下面会重复发送这个头);
# Content-Encoding/Transfer-Encoding 也要去掉,因为 requests 已经帮我们解压/解码好了。
_RESPONSE_STRIP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
    "content-encoding", "content-length",
}


class _ProxyRequestHandler(BaseHTTPRequestHandler):
    """把收到的请求原样转发给 target_base,再把远程响应原样传回来。"""

    target_base = ""  # 由 LocalProxyServer 在创建子类时注入
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass  # 局域网代理不需要在控制台刷屏

    def _forward(self, method):
        url = self.target_base + self.path
        headers = {
            k: v for k, v in self.headers.items()
            if k.lower() not in _REQUEST_STRIP_HEADERS
        }
        length = self.headers.get("Content-Length")
        body = self.rfile.read(int(length)) if length else None

        try:
            resp = SESSION.request(
                method, url, headers=headers, data=body,
                timeout=15, allow_redirects=False,
            )
        except Exception as exc:
            message = f"代理请求失败: {exc}".encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(message)
            return

        content = b"" if method == "HEAD" else resp.content
        self.send_response(resp.status_code)
        for k, v in resp.headers.items():
            if k.lower() not in _RESPONSE_STRIP_HEADERS:
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if content:
            self.wfile.write(content)
        resp.close()

    def do_GET(self):
        self._forward("GET")

    def do_HEAD(self):
        self._forward("HEAD")

    def do_POST(self):
        self._forward("POST")

    def do_PUT(self):
        self._forward("PUT")

    def do_DELETE(self):
        self._forward("DELETE")

    def do_PATCH(self):
        self._forward("PATCH")


class LocalProxyServer:
    """监听局域网某个端口,把请求转发到一个远程 base URL(比如 Tailscale 地址)。"""

    def __init__(self, target_base, port):
        self.target_base = target_base
        self.port = port
        handler_cls = type(
            "ProxyRequestHandler", (_ProxyRequestHandler,), {"target_base": target_base}
        )
        # 端口被占用时这里会抛 OSError,交给调用方处理提示。
        self._httpd = ThreadingHTTPServer(("0.0.0.0", port), handler_cls)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        try:
            self._httpd.shutdown()
            self._httpd.server_close()
        except Exception:
            pass


def is_todo_url(url):
    """判断这个图标的 URL 是不是指向 ToDo 文件夹(/api/folders/ToDo/count)。"""
    try:
        parts = [seg for seg in urlsplit(str(url)).path.split("/") if seg]
    except Exception:
        return False
    return any(seg.lower() == TODO_FOLDER_KEY for seg in parts)


def is_hualong_name(name):
    """判断这个图标是不是"华隆"的图标(名称以"华隆"开头)。"""
    return str(name or "").strip().startswith(HUALONG_NAME_PREFIX)


def rgb_to_hex(rgb):
    return "#%02x%02x%02x" % rgb


# ---- 桌面小部件窗口(不修改/不接管系统的桌面窗口) ----
# 之前用 SetParent 把窗口挂到 Windows 的 WorkerW/Progman 桌面层上,并给 Progman 发 0x052C。
# 在 Win11 24H2+ 上桌面改成了 WS_EX_NOREDIRECTIONBITMAP 的合成结构,这样做会让桌面变黑/不渲染。
# 现在参考 Rainmeter 的 "On Desktop" 做法:仪表盘保持普通顶层窗口,只设置
# WS_EX_TOOLWINDOW(不进任务栏/Alt+Tab) 和 WS_EX_NOACTIVATE(点击不抢焦点、不跳到最前)。
# 另建一个隐藏的辅助窗口待在窗口栈底部,通过它和桌面图标宿主窗口(Progman/WorkerW)的
# 前后顺序判断 Win+D "显示桌面" 是否生效:生效时把仪表盘临时设为置顶显示在桌面上,
# 一有其它应用切到前台就立刻放回最底层。整个过程不触碰系统桌面窗口,桌面不会变黑。
_user32 = None
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.windll.user32
    _WIN_EVENT_PROC = ctypes.WINFUNCTYPE(
        None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
        wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD,
    )
    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetAncestor.restype = wintypes.HWND
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _user32.SetWindowLongW.restype = ctypes.c_long
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.GetShellWindow.restype = wintypes.HWND
    _user32.FindWindowExW.argtypes = [
        wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR
    ]
    _user32.FindWindowExW.restype = wintypes.HWND
    _user32.EnumWindows.argtypes = [
        ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM),
        wintypes.LPARAM,
    ]
    _user32.EnumWindows.restype = wintypes.BOOL
    _kernel32 = ctypes.windll.kernel32
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HANDLE
    _user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HANDLE, wintypes.HANDLE, wintypes.LPVOID,
    ]
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.DestroyWindow.restype = wintypes.BOOL
    _user32.SetWinEventHook.argtypes = [
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE, _WIN_EVENT_PROC,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    ]
    _user32.SetWinEventHook.restype = wintypes.HANDLE
    _user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
    _user32.UnhookWinEvent.restype = wintypes.BOOL

def enable_dpi_awareness():
    """必须在创建 Tk 窗口前调用:让系统按真实分辨率绘制窗口文字,而不是把整个窗口拉伸放大(那样字会发虚)。"""
    if sys.platform != "win32":
        return
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def get_system_dpi():
    if sys.platform != "win32":
        return 96
    try:
        return int(ctypes.windll.user32.GetDpiForSystem())
    except Exception:
        try:
            hdc = ctypes.windll.user32.GetDC(0)
            dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
            ctypes.windll.user32.ReleaseDC(0, hdc)
            return int(dpi) if dpi else 96
        except Exception:
            return 96


GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
HWND_BOTTOM = 1
HWND_TOPMOST = -1
SWP_NO_MOVE_SIZE_ACTIVATE = 0x0001 | 0x0002 | 0x0010  # NOSIZE|NOMOVE|NOACTIVATE
SW_SHOWNOACTIVATE = 4
DESKTOP_HELPER_TITLE = "ToRememberDesktopHelper"


def get_desktop_icons_host_window():
    """返回桌面图标(SHELLDLL_DefView)所在的宿主窗口:24H2+ 是 Progman,旧版是 WorkerW。"""
    if _user32 is None:
        return None
    shell = _user32.GetShellWindow()
    if shell and _user32.FindWindowExW(shell, None, "SHELLDLL_DefView", None):
        return shell
    found = []
    enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, lparam):
        if _user32.IsWindowVisible(hwnd) and _user32.FindWindowExW(
            hwnd, None, "SHELLDLL_DefView", None
        ):
            found.append(hwnd)
        return True

    callback = enum_proc_type(_callback)
    _user32.EnumWindows(callback, 0)
    return found[0] if found else shell


# 桌面小部件样式(和 Client\Android 的安卓桌面小部件保持一致):
# 白底、紧凑排版,顶部橙色标题,下面「大 / 小 / 待 / 精大 / 精小」排成一列。
WIDGET_BG = "#FFFFFF"
WIDGET_BORDER = "#D6D6D6"
WIDGET_TITLE_COLOR = "#F57C00"
WIDGET_ROW_BLUE = "#1A73E8"
WIDGET_ROW_GREEN = "#2E7D32"
WIDGET_ROW_TEAL = "#00897B"
WIDGET_ROW_RED = "#E53935"
WIDGET_TIMER_COLOR = "#E53935"
WIDGET_MUTED_COLOR = "#8A8A8A"
WIDGET_FONT = "Microsoft YaHei UI"
WIDGET_FONT_SCALE_STEP = 0.1
WIDGET_FONT_SCALE_MIN = 0.6
WIDGET_FONT_SCALE_MAX = 3.0
WIDGET_ROW_LABELS = ("大", "小", "待", "精大", "精小")
WIDGET_ROW_ORDER = {label: idx for idx, label in enumerate(WIDGET_ROW_LABELS)}
# 所有行的名称(大/小/待/精大/精小)都用蓝色、数值都用红色(在 render_dashboard 里分开着色);
# 这里的颜色仅作为其它场景的兜底。
WIDGET_ROW_COLORS = {
    "大": WIDGET_ROW_BLUE,
    "小": WIDGET_ROW_BLUE,
    "待": WIDGET_ROW_BLUE,
    "精大": WIDGET_ROW_BLUE,
    "精小": WIDGET_ROW_BLUE,
}


def split_folder_row_name(name):
    """把 "融富府-大" 拆成 ("融富府", "大");不符合 标题-大/小/待/精大/精小 的返回 (原名, None)。"""
    text = str(name or "").strip()
    for sep in ("-", "_", " "):
        for label in WIDGET_ROW_LABELS:
            suffix = sep + label
            if text.endswith(suffix) and text[: -len(suffix)].strip():
                return text[: -len(suffix)].strip(), label
    return text, None


def infer_row_label_from_url(url):
    """没有按 "标题-大" 命名时,根据 API URL 里的文件夹 key 猜它属于哪一行。"""
    url_lower = str(url or "").lower()
    if "/todo" in url_lower:
        return "待"
    if "special_picked_l" in url_lower:
        return "精大"
    if "special_picked_s" in url_lower:
        return "精小"
    if "large" in url_lower:
        return "大"
    if "small" in url_lower:
        return "小"
    return None


def url_server_base(url):
    """取出 URL 的 协议://主机:端口,失败返回 None。"""
    try:
        parts = urlsplit(str(url).strip())
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
    except Exception:
        pass
    return None


def ensure_picked_folders(config):
    """给已有"大/小"分组的配置自动补齐缺失的"精大/精小"文件夹(只在启动时调用一次)。

    精大(Special_Picked_L)对应大,精小(Special_Picked_S)对应小;API 地址沿用同一服务器,
    这样覆盖升级后不用手动去新建这两项就能直接在小部件里看到数量。
    返回 True 表示配置有改动,需要写回 config.json。
    """
    icons = config.get("icons")
    if not isinstance(icons, list):
        return False
    groups = {}
    for item in icons:
        if not isinstance(item, dict):
            continue
        name = item.get("name", "")
        url = item.get("url", "")
        title, label = split_folder_row_name(name)
        if label is None:
            label = infer_row_label_from_url(url)
        if label is None:
            continue
        base = url_server_base(url)
        if not base:
            continue
        groups.setdefault((title, base), {})[label] = item
    changed = False
    for (title, base), rows in groups.items():
        for source_label, picked_label, folder_key in (
            ("大", "精大", "Special_Picked_L"),
            ("小", "精小", "Special_Picked_S"),
        ):
            if source_label in rows and picked_label not in rows:
                new_item = {
                    "id": str(uuid.uuid4()),
                    "name": f"{title}-{picked_label}",
                    "url": f"{base}/api/folders/{folder_key}/count",
                }
                icons.append(new_item)
                rows[picked_label] = new_item
                changed = True
    return changed


def make_icon_image(text, bg_color=ICON_BG_COLOR):
    # 用更大的画布渲染,缩小到实际托盘尺寸时数字仍然清晰、显得更粗更大。
    # 256 是 Windows ICO 格式支持的最大尺寸,再大也没有意义。
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    margin = 2
    # 方块尽量占满整个图标画布,底色由 bg_color 决定,数字固定白色,保证始终清楚易读。
    draw.rounded_rectangle(
        (margin, margin, size - margin, size - margin),
        radius=32,
        fill=bg_color,
    )

    text = str(text)
    font = None
    font_size = 184 if len(text) <= 2 else 128
    for candidate in ("arialbd.ttf", "seguisb.ttf", "arial.ttf"):
        try:
            font = ImageFont.truetype(candidate, font_size)
            break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), text, font=font)
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(
        ((size - w) / 2 - bbox[0], (size - h) / 2 - bbox[1]),
        text,
        fill=ICON_TEXT_COLOR,
        font=font,
    )
    return img


class FolderIcon:
    """代表一个被监视的文件夹。数据由后台线程轮询,界面展示在桌面仪表盘的卡片上。"""

    def __init__(self, app, config_id, name, url, color=None):
        self.app = app
        self.config_id = config_id
        self.name = name
        self.url = url
        # 用户手动选择的底色 key(blue/green/orange);None 表示按自动规则决定。
        self.color = color if color in ICON_COLOR_RGB else None
        self.browse_url = None
        self._last_text = "?"
        # None=还没拿到结果(加载中),True=最近一次成功,False=最近一次失败。
        self._last_ok = None
        self._last_success_at = None
        self._stop_event = threading.Event()
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)

    @property
    def auto_bg_color(self):
        """未手动选色时的自动配色:ToDo 文件夹橙色,华隆的其它文件夹红色,剩下的蓝色。

        待办的橙色优先级最高,所以"华隆-待"仍然是橙色。
        """
        if is_todo_url(self.url):
            return ICON_TODO_BG_COLOR
        if is_hualong_name(self.name):
            return ICON_HUALONG_BG_COLOR
        return ICON_BG_COLOR

    @property
    def bg_color(self):
        """手动选择的颜色优先,没选时用自动配色;数字都是白色。"""
        return ICON_COLOR_RGB.get(self.color, self.auto_bg_color)

    @property
    def bg_color_hex(self):
        return rgb_to_hex(self.bg_color)

    def start(self):
        debug_log(f"[{self.name}] start() 被调用,启动轮询线程")
        self._poll_thread.start()

    def stop(self):
        self._stop_event.set()

    def _poll_loop(self):
        # 每分钟请求一次数据;请求成功时刷新底部 Chronometer(归零重新计时),
        # 失败时保留上次成功时间,让计时器继续走,能看出数据已经多久没更新。
        while not self._stop_event.is_set():
            self._fetch_once()
            self._stop_event.wait(POLL_INTERVAL_SECONDS)

    def _fetch_once(self):
        t0 = time.time()
        debug_log(f"[{self.name}] 请求开始 url={self.url}")
        try:
            resp = SESSION.get(
                self.url, timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS)
            )
            resp.raise_for_status()
            data = resp.json()
            count = data.get("count", "?")
            self.browse_url = data.get("browse_url")
            debug_log(f"[{self.name}] 请求成功 耗时={time.time()-t0:.3f}s count={count}")
            self._last_text = str(count)
            self._last_ok = True
            self._last_success_at = time.time()
            self.app.notify_folder_updated(self)
            return True
        except Exception as exc:
            debug_log(f"[{self.name}] 请求失败 耗时={time.time()-t0:.3f}s error={exc!r}")
            self._last_text = "!"
            self._last_ok = False
            self.app.notify_folder_updated(self)
            return False

    def _on_refresh(self, icon=None, item=None):
        threading.Thread(target=self._fetch_once, daemon=True).start()

    def _on_open(self, icon=None, item=None):
        target = self.browse_url or self.url
        webbrowser.open(target)

    def _on_edit(self, icon=None, item=None):
        self.app.request_edit(self)

    def _on_remove(self, icon=None, item=None):
        self.app.remove_folder_icon(self)

    @property
    def target_base(self):
        """从图标 URL 里取出协议+主机+端口,即代理要转发到的远程地址。"""
        parts = urlsplit(self.url)
        return f"{parts.scheme}://{parts.netloc}"

    def to_config(self):
        data = {"id": self.config_id, "name": self.name, "url": self.url}
        if self.color:
            # 没手动选色时不写这个字段,继续按自动规则配色。
            data["color"] = self.color
        return data


class TrayApp:
    def __init__(self):
        enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.withdraw()  # 只用它来承载主循环和弹窗,不显示主窗口
        # 按实际屏幕 DPI 设置 Tk 的点→像素换算(96 DPI 下为 96/72),高分屏上文字清晰不发虚
        try:
            self.root.tk.call("tk", "scaling", get_system_dpi() / 72.0)
        except Exception:
            pass

        self.config = load_config()
        self.folder_icons = []
        self.proxies = {}  # target_base -> LocalProxyServer
        self.ui_queue = queue.Queue()
        self._drag_offset = (0, 0)
        # 用户点"隐藏"后为 True,此时 Win+D 恢复逻辑不该把它重新显示出来
        self._hidden_by_user = False
        # 当前是否处于 Win+D "显示桌面" 状态(由辅助窗口和桌面宿主的 Z 序判断)
        self._show_desktop = False
        self._helper_hwnd = None
        # [(Chronometer 标签, 该小部件对应的 FolderIcon 列表)]
        self._chronometer_labels = []
        # 小部件字体缩放比例、拖动边缘改出来的窗口尺寸(都持久化到 config.json)
        saved_dashboard = self.config.get("dashboard")
        if not isinstance(saved_dashboard, dict):
            saved_dashboard = {}
        try:
            self._widget_font_scale = max(
                WIDGET_FONT_SCALE_MIN,
                min(WIDGET_FONT_SCALE_MAX, float(saved_dashboard.get("font_scale", 1.0))),
            )
        except (TypeError, ValueError):
            self._widget_font_scale = 1.0
        saved_w = saved_dashboard.get("width")
        saved_h = saved_dashboard.get("height")
        self._widget_width = int(saved_w) if isinstance(saved_w, (int, float)) and saved_w >= 20 else None
        self._widget_height = int(saved_h) if isinstance(saved_h, (int, float)) and saved_h >= 20 else None
        self._drag_start = None
        self._resize_edges = set()

        # 右侧 +/- 控件默认隐藏,只有鼠标移到小部件(或控件)上时才显示
        self._controls_visible = False
        self._build_dashboard()
        self._build_controls()
        self._helper_hwnd = self._create_desktop_helper_window()

        # 系统托盘只保留这一个控制图标,不再为每个文件夹显示带数字的图标。
        self.main_icon = pystray.Icon(
            "watch_folders_hub",
            make_icon_image("★"),
            "图片文件夹仪表盘",
            menu=pystray.Menu(
                pystray.MenuItem(
                    "显示仪表盘(&W)",
                    lambda icon, item: self._post_ui(self.show_dashboard),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("新建文件夹(&N)", self._on_new_icon_clicked),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("刷新(&S)", self._on_refresh_all_clicked),
                pystray.MenuItem("重启(&R)", self._on_restart_clicked),
                pystray.MenuItem("退出(&X)", self._on_quit_clicked),
            ),
        )
        self.root.after(50, self._drain_ui_queue)

    # ---- 主线程调度 ----
    # 轮询线程和 pystray 菜单回调都在后台线程里跑,所有 tkinter 操作统一放进队列,
    # 由主线程定时取出执行,避免跨线程直接操作 Tk 控件。

    def _post_ui(self, func):
        self.ui_queue.put(func)

    def _drain_ui_queue(self):
        while True:
            try:
                func = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                func()
            except Exception:
                debug_log(f"UI 队列回调出错: {traceback.format_exc()}")
        self.root.after(50, self._drain_ui_queue)

    def notify_folder_updated(self, fi):
        self._post_ui(self.render_dashboard)

    # ---- 桌面仪表盘 ----

    def _build_dashboard(self):
        d = tk.Toplevel(self.root)
        self.dashboard = d
        d.withdraw()
        # 白底、无边框的小方块,像安卓桌面小部件一样贴在桌面上,尽量少占空间。
        d.overrideredirect(True)
        d.title("图片文件夹小部件")
        d.configure(
            bg=WIDGET_BG,
            highlightthickness=1,
            highlightbackground=WIDGET_BORDER,
            highlightcolor=WIDGET_BORDER,
            cursor="hand2",
        )

        scale = get_system_dpi() / 96.0
        self.cards_frame = tk.Frame(d, bg=WIDGET_BG)
        self.cards_frame.pack(
            fill="both", expand=True,
            padx=max(4, round(7 * scale)),
            pady=max(2, round(4 * scale)),
        )
        # 窗口四周的留白区域属于 Toplevel 本身,也要绑定边缘缩放/拖动事件
        self._bind_toplevel_background()
        # 空白区域:按住拖动位置/边缘拖动缩放,右键打开菜单
        self._bind_widget_interaction(self.cards_frame, self._show_widget_menu)

    def _build_controls(self):
        """小部件外侧右边的 + / - 控件窗口:点击放大/缩小字体。"""
        c = tk.Toplevel(self.root)
        self.controls = c
        c.withdraw()
        c.overrideredirect(True)
        c.title("字体缩放")
        c.configure(bg=WIDGET_BG, cursor="hand2")
        plus = tk.Label(
            c, text="+", bg=WIDGET_BG, fg=WIDGET_MUTED_COLOR,
            font=(WIDGET_FONT, 10, "bold"), padx=3, pady=0, cursor="hand2",
        )
        plus.pack()
        plus.bind(
            "<Button-1>",
            lambda e: self._change_font_scale(WIDGET_FONT_SCALE_STEP),
        )
        plus.bind("<Button-3>", self._show_widget_menu)
        minus = tk.Label(
            c, text="−", bg=WIDGET_BG, fg=WIDGET_MUTED_COLOR,
            font=(WIDGET_FONT, 10, "bold"), padx=3, pady=0, cursor="hand2",
        )
        minus.pack()
        minus.bind(
            "<Button-1>",
            lambda e: self._change_font_scale(-WIDGET_FONT_SCALE_STEP),
        )
        minus.bind("<Button-3>", self._show_widget_menu)

    def _position_controls(self):
        if not hasattr(self, "controls"):
            return
        try:
            self.dashboard.update_idletasks()
            self.controls.update_idletasks()
            cw = max(1, self.controls.winfo_reqwidth())
            ch = max(1, self.controls.winfo_reqheight())
            sw = self.dashboard.winfo_screenwidth()
            x = self.dashboard.winfo_x() + self.dashboard.winfo_width() + 3
            y = self.dashboard.winfo_y() + max(
                0, (self.dashboard.winfo_height() - ch) // 2
            )
            x = max(0, min(x, sw - cw))
            self.controls.geometry(f"+{x}+{y}")
        except Exception:
            pass

    def _pointer_over_widget(self, widget, margin=0):
        try:
            if not widget.winfo_viewable():
                return False
            px, py = self.root.winfo_pointerxy()
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            w, h = widget.winfo_width(), widget.winfo_height()
            return (
                x - margin <= px <= x + w + margin
                and y - margin <= py <= y + h + margin
            )
        except Exception:
            return False

    def _update_controls_visibility(self):
        """鼠标悬停在小部件或 +/- 控件上时显示 +/- 控件,移开后隐藏。"""
        if not hasattr(self, "controls") or self._hidden_by_user:
            return
        # 小部件和控件窗口之间只有 3px 间隙,留一点余量,鼠标移过去时不会闪烁
        over = self._pointer_over_widget(self.dashboard, 4) or (
            self._controls_visible and self._pointer_over_widget(self.controls, 4)
        )
        if over == self._controls_visible:
            return
        self._controls_visible = over
        if over:
            self._position_controls()
            self.controls.deiconify()
            self._apply_desktop_widget_style()
            hwnd = self._toplevel_hwnd(self.controls)
            if hwnd and _user32 is not None:
                target = HWND_TOPMOST if self._show_desktop else HWND_BOTTOM
                _user32.SetWindowPos(
                    hwnd, target, 0, 0, 0, 0, SWP_NO_MOVE_SIZE_ACTIVATE
                )
        else:
            self.controls.withdraw()

    def _toplevel_hwnd(self, widget):
        if _user32 is None:
            return None
        try:
            widget.update_idletasks()
            return _user32.GetAncestor(widget.winfo_id(), 2)  # GA_ROOT
        except Exception:
            return None

    def _dashboard_hwnd(self):
        return self._toplevel_hwnd(self.dashboard)

    def _apply_desktop_widget_style(self):
        """不进任务栏/Alt+Tab,点击时也不激活窗口(因此不会跳到其它应用窗口上面)。"""
        if _user32 is None:
            return
        for widget in (self.dashboard, getattr(self, "controls", None)):
            if widget is None:
                continue
            hwnd = self._toplevel_hwnd(widget)
            if not hwnd:
                continue
            try:
                ex_style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                _user32.SetWindowLongW(
                    hwnd,
                    GWL_EXSTYLE,
                    ex_style | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                )
            except Exception:
                debug_log(f"设置桌面小部件窗口样式失败: {traceback.format_exc()}")

    def _create_desktop_helper_window(self):
        """创建一个隐藏的辅助窗口,一直压在窗口栈最底部,用来判断桌面是否被 Win+D 抬到上面。"""
        if _user32 is None:
            return None
        try:
            hwnd = _user32.CreateWindowExW(
                WS_EX_TOOLWINDOW,
                "STATIC",
                DESKTOP_HELPER_TITLE,
                0x80000000 | 0x08000000,  # WS_POPUP | WS_DISABLED,不带 WS_VISIBLE 所以不显示
                0, 0, 0, 0,
                None, None, _kernel32.GetModuleHandleW(None), None,
            )
            if hwnd:
                _user32.SetWindowPos(
                    hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NO_MOVE_SIZE_ACTIVATE
                )
            return hwnd or None
        except Exception:
            debug_log(f"创建桌面辅助窗口失败: {traceback.format_exc()}")
            return None

    def _check_show_desktop(self):
        """辅助窗口压在底部;如果桌面宿主(Progman/WorkerW)被抬到了它上面,说明正在显示桌面。"""
        if _user32 is None or not self._helper_hwnd:
            return False
        host = get_desktop_icons_host_window()
        if not host or not _user32.IsWindowVisible(host):
            return False
        found = _user32.FindWindowExW(None, host, "STATIC", DESKTOP_HELPER_TITLE)
        return bool(found and found == self._helper_hwnd)

    def _apply_widget_z_order(self, hwnd=None):
        if _user32 is None:
            return
        hwnds = []
        if hwnd:
            hwnds.append(hwnd)
        if self._helper_hwnd:
            hwnds.append(self._helper_hwnd)
        if self._controls_visible:
            controls_hwnd = self._toplevel_hwnd(getattr(self, "controls", None))
            if controls_hwnd:
                hwnds.append(controls_hwnd)
        flags = SWP_NO_MOVE_SIZE_ACTIVATE
        if self._show_desktop:
            # Win+D 时桌面宿主会盖到普通窗口上面,临时把仪表盘(和旁边 +/- 窗口)设为置顶(不激活)
            # 才能继续显示;辅助窗口仍留在最底部,这样还能继续判断桌面状态。
            for h in hwnds:
                if h != self._helper_hwnd:
                    _user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, flags)
        else:
            # 正常状态:压到所有普通应用窗口下面,其它窗口始终盖在它上面。
            for h in hwnds:
                _user32.SetWindowPos(h, HWND_BOTTOM, 0, 0, 0, 0, flags)

    def _check_desktop_state(self):
        if _user32 is None:
            return
        show_desktop = self._check_show_desktop()
        state_changed = show_desktop != self._show_desktop
        if state_changed:
            debug_log(f"桌面状态变化: show_desktop={show_desktop}")
            self._show_desktop = show_desktop
        hwnd = self._dashboard_hwnd()
        if not hwnd or self._hidden_by_user:
            return
        was_iconic = False
        widgets = [self.dashboard]
        if self._controls_visible:
            widgets.append(getattr(self, "controls", None))
        for widget in widgets:
            if widget is None:
                continue
            h = self._toplevel_hwnd(widget)
            if not h:
                continue
            if _user32.IsIconic(h) or not _user32.IsWindowVisible(h):
                _user32.ShowWindow(h, SW_SHOWNOACTIVATE)
                was_iconic = True
        if state_changed or was_iconic:
            self._apply_widget_z_order(hwnd)
        elif not show_desktop:
            # 平时每次检查都确保它还压在最底层(不会因点击等操作跳到别的应用上面)
            _user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NO_MOVE_SIZE_ACTIVATE)
            if self._controls_visible:
                controls_hwnd = self._toplevel_hwnd(getattr(self, "controls", None))
                if controls_hwnd:
                    _user32.SetWindowPos(
                        controls_hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NO_MOVE_SIZE_ACTIVATE
                    )

    def _watch_desktop_state(self):
        self._check_desktop_state()
        self._update_controls_visibility()
        self.root.after(100, self._watch_desktop_state)

    def _widget_font_px(self, base_size):
        return max(6, int(round(base_size * self._widget_font_scale)))

    def _edge_from_point(self, lx, ly, w, h):
        margin = max(6, round(8 * get_system_dpi() / 96.0))
        edges = set()
        if lx <= margin:
            edges.add("left")
        elif lx >= w - margin:
            edges.add("right")
        if ly <= margin:
            edges.add("top")
        elif ly >= h - margin:
            edges.add("bottom")
        return edges

    def _cursor_for_edges(self, edges):
        if "left" in edges and "top" in edges:
            return "size_nw_se"
        if "right" in edges and "bottom" in edges:
            return "size_nw_se"
        if "right" in edges and "top" in edges:
            return "size_ne_sw"
        if "left" in edges and "bottom" in edges:
            return "size_ne_sw"
        if "left" in edges or "right" in edges:
            return "size_we"
        if "top" in edges or "bottom" in edges:
            return "size_ns"
        return "hand2"

    def _on_hover(self, event):
        try:
            self.dashboard.update_idletasks()
            lx = event.x_root - self.dashboard.winfo_rootx()
            ly = event.y_root - self.dashboard.winfo_rooty()
            edges = self._edge_from_point(
                lx, ly, self.dashboard.winfo_width(), self.dashboard.winfo_height()
            )
            event.widget.configure(cursor=self._cursor_for_edges(edges))
        except Exception:
            pass

    def _on_leave_widget(self, event):
        try:
            event.widget.configure(cursor="hand2")
        except Exception:
            pass

    def _bind_widget_interaction(self, widget, right_click):
        """左键:按住非边缘拖动位置,按住边缘拖动缩放;右键:菜单。"""
        widget.configure(cursor="hand2")
        widget.bind("<ButtonPress-1>", self._start_drag)
        widget.bind("<B1-Motion>", self._on_drag)
        widget.bind("<ButtonRelease-1>", self._end_drag)
        widget.bind("<Motion>", self._on_hover)
        widget.bind("<Leave>", self._on_leave_widget)
        widget.bind("<Button-3>", right_click)

    def _bind_toplevel_background(self):
        """Toplevel 的路径会出现在所有子控件的 bindtags 里,所以这里只处理直接落在窗口留白上的鼠标事件,
        子控件的事件仍然交给它们自己的绑定处理,避免右键菜单等被触发两次。"""
        d = self.dashboard
        d.configure(cursor="hand2")

        def wrap(handler):
            def _handler(event):
                if event.widget is not d:
                    return None
                return handler(event)
            return _handler

        d.bind("<ButtonPress-1>", wrap(self._start_drag))
        d.bind("<B1-Motion>", wrap(self._on_drag))
        d.bind("<ButtonRelease-1>", wrap(self._end_drag))
        d.bind("<Motion>", wrap(self._on_hover))
        d.bind("<Leave>", wrap(self._on_leave_widget))
        d.bind("<Button-3>", wrap(self._show_widget_menu))

    def _start_drag(self, event):
        self.dashboard.update_idletasks()
        x = self.dashboard.winfo_x()
        y = self.dashboard.winfo_y()
        w = self.dashboard.winfo_width()
        h = self.dashboard.winfo_height()
        lx = event.x_root - self.dashboard.winfo_rootx()
        ly = event.y_root - self.dashboard.winfo_rooty()
        self._resize_edges = self._edge_from_point(lx, ly, w, h)
        self._drag_start = (event.x_root, event.y_root, x, y, w, h)

    def _on_drag(self, event):
        if not self._drag_start:
            return
        sx, sy, x, y, w, h = self._drag_start
        dx = event.x_root - sx
        dy = event.y_root - sy
        if not self._resize_edges:
            self.dashboard.geometry(f"+{x + dx}+{y + dy}")
            self._position_controls()
            return
        min_w = max(20, self.dashboard.winfo_reqwidth())
        min_h = max(16, self.dashboard.winfo_reqheight())
        nx, ny, nw, nh = x, y, w, h
        if "right" in self._resize_edges:
            nw = max(min_w, w + dx)
        if "left" in self._resize_edges:
            nw = max(min_w, w - dx)
            nx = x + (w - nw)
        if "bottom" in self._resize_edges:
            nh = max(min_h, h + dy)
        if "top" in self._resize_edges:
            nh = max(min_h, h - dy)
            ny = y + (h - nh)
        self._widget_width = nw
        self._widget_height = nh
        self.dashboard.geometry(f"{nw}x{nh}+{nx}+{ny}")
        self._position_controls()

    def _end_drag(self, event):
        self._resize_edges = set()
        self._drag_start = None
        self._position_controls()
        self._save_dashboard_position()

    def _save_dashboard_position(self):
        pos = self.config.get("dashboard")
        if not isinstance(pos, dict):
            pos = {}
            self.config["dashboard"] = pos
        pos["x"] = self.dashboard.winfo_x()
        pos["y"] = self.dashboard.winfo_y()
        pos["font_scale"] = self._widget_font_scale
        if self._widget_width and self._widget_height:
            pos["width"] = int(self._widget_width)
            pos["height"] = int(self._widget_height)
        else:
            pos.pop("width", None)
            pos.pop("height", None)
        pos.pop("topmost", None)
        save_config(self.config)

    def _change_font_scale(self, delta, event=None):
        self._widget_font_scale = round(
            max(
                WIDGET_FONT_SCALE_MIN,
                min(WIDGET_FONT_SCALE_MAX, self._widget_font_scale + delta),
            ),
            2,
        )
        self.render_dashboard()
        self._save_dashboard_position()
        return "break"

    def _place_dashboard(self):
        """按保存的位置/尺寸摆放仪表盘;没有保存过就默认放在屏幕右上角,并保证不超出屏幕。"""
        self.dashboard.update_idletasks()
        w = self.dashboard.winfo_reqwidth()
        h = self.dashboard.winfo_reqheight()
        if self._widget_width and self._widget_height:
            w = max(int(self._widget_width), w)
            h = max(int(self._widget_height), h)
            self._widget_width, self._widget_height = w, h
        sw = self.dashboard.winfo_screenwidth()
        sh = self.dashboard.winfo_screenheight()
        saved = self.config.get("dashboard")
        if not isinstance(saved, dict):
            saved = {}
        x, y = saved.get("x"), saved.get("y")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            x, y = sw - w - 40, 48
        x = max(0, min(int(x), max(0, sw - w)))
        y = max(0, min(int(y), max(0, sh - h)))
        if self._widget_width and self._widget_height:
            self.dashboard.geometry(f"{w}x{h}+{x}+{y}")
        else:
            self.dashboard.geometry(f"+{x}+{y}")
        self._position_controls()

    def show_dashboard(self):
        self._hidden_by_user = False
        self.dashboard.deiconify()
        self._controls_visible = False
        self.controls.withdraw()
        self._apply_desktop_widget_style()
        self._position_controls()
        self._show_desktop = self._check_show_desktop()
        hwnd = self._dashboard_hwnd()
        if hwnd:
            self._apply_widget_z_order(hwnd)

    def hide_dashboard(self):
        self._hidden_by_user = True
        self._controls_visible = False
        self.dashboard.withdraw()
        self.controls.withdraw()

    def _row_value(self, fi):
        if fi._last_ok is True:
            return fi._last_text
        if fi._last_ok is False:
            return "!"
        return "…"

    def _row_text(self, label, fi):
        return f"{label}: {self._row_value(fi)}"

    def _build_widget_groups(self):
        """把 "融富府-大 / 融富府-小 / 融富府-待 / 融富府-精大 / 融富府-精小" 这类文件夹
        合成一个小部件:标题 "融富府",下面按 大/小/待/精大/精小 排成一列显示。"""
        groups = {}
        order = []
        for fi in self.folder_icons:
            title, label = split_folder_row_name(fi.name)
            if label is None:
                label = infer_row_label_from_url(fi.url)
            if label is None:
                key = ("single", fi.config_id)
                row_label = fi.name or title
                group_title = title or fi.name
            else:
                key = (title, fi.target_base)
                row_label = label
                group_title = title
            if key not in groups:
                groups[key] = {"title": group_title, "rows": []}
                order.append(key)
            groups[key]["rows"].append((row_label, fi))
        result = []
        for key in order:
            group = groups[key]
            group["rows"].sort(key=lambda pair: WIDGET_ROW_ORDER.get(pair[0], 99))
            result.append(group)
        return result

    def _chronometer_text(self, folders):
        latest = max((fi._last_success_at or 0 for fi in folders), default=0)
        elapsed = max(0, int(time.time() - latest)) if latest > 0 else 0
        hours, rem = divmod(elapsed, 3600)
        minutes, seconds = divmod(rem, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"

    def _update_chronometers(self):
        for label, folders in list(getattr(self, "_chronometer_labels", [])):
            try:
                if label.winfo_exists():
                    text = self._chronometer_text(folders)
                    if label.cget("text") != text:
                        label.configure(text=text)
            except Exception:
                pass
        self.root.after(1000, self._update_chronometers)

    def render_dashboard(self):
        for child in self.cards_frame.winfo_children():
            child.destroy()
        self._chronometer_labels = []
        groups = self._build_widget_groups()
        # 内容居中:拖动边缘把窗口拉大后,文字仍然居中显示
        container = tk.Frame(self.cards_frame, bg=WIDGET_BG)
        container.pack(expand=True)
        self._bind_widget_interaction(container, self._show_widget_menu)
        if not groups:
            label = tk.Label(
                container,
                text="右键新建",
                bg=WIDGET_BG,
                fg=WIDGET_MUTED_COLOR,
                font=(WIDGET_FONT, self._widget_font_px(9)),
            )
            label.pack()
            self._bind_widget_interaction(label, self._show_widget_menu)
            return
        title_size = self._widget_font_px(9)
        row_size = self._widget_font_px(9)
        timer_size = self._widget_font_px(8)
        for index, group in enumerate(groups):
            if index > 0:
                separator = tk.Frame(container, bg=WIDGET_BORDER, height=1)
                separator.pack(fill="x", pady=2)
                self._bind_widget_interaction(separator, self._show_widget_menu)
            section = tk.Frame(container, bg=WIDGET_BG)
            section.pack(fill="x")
            self._bind_widget_interaction(section, self._show_widget_menu)

            title_lbl = tk.Label(
                section,
                text=group["title"],
                bg=WIDGET_BG,
                fg=WIDGET_TITLE_COLOR,
                font=(WIDGET_FONT, title_size, "bold"),
                anchor="center",
            )
            title_lbl.pack(fill="x")
            self._bind_widget_interaction(title_lbl, self._show_widget_menu)

            # 大/小/待/精大/精小(以及自定义行)全部排成一列,整列居中;
            # 列内左对齐,这样"精大:"和"精小:"开头的"精"字上下对齐。
            rows_frame = tk.Frame(section, bg=WIDGET_BG)
            rows_frame.pack(fill="x")
            self._bind_widget_interaction(rows_frame, self._show_widget_menu)

            column = tk.Frame(rows_frame, bg=WIDGET_BG)
            self._bind_widget_interaction(column, self._show_widget_menu)
            for label, fi in group["rows"]:
                # 每行拆成两个 Label:"大:"/"小:"/"待:"/"精大:"/"精小:" 用蓝色,
                # 后面的数值用红色;自定义单文件夹行同样按这个样式显示。
                row_lbl = tk.Frame(column, bg=WIDGET_BG)
                name_lbl = tk.Label(
                    row_lbl,
                    text=f"{label}:",
                    bg=WIDGET_BG,
                    fg=WIDGET_ROW_BLUE,
                    font=(WIDGET_FONT, row_size, "bold"),
                )
                name_lbl.pack(side="left")
                value_lbl = tk.Label(
                    row_lbl,
                    text=self._row_value(fi),
                    bg=WIDGET_BG,
                    fg=WIDGET_ROW_RED,
                    font=(WIDGET_FONT, row_size, "bold"),
                )
                value_lbl.pack(side="left", padx=(2, 0))
                for part in (row_lbl, name_lbl, value_lbl):
                    self._bind_widget_interaction(
                        part, lambda e, f=fi: self._show_card_menu(e, f)
                    )
                row_lbl.pack(anchor="w")
            column.pack(anchor="center")
            folders = [fi for _label, fi in group["rows"]]
            chrono_lbl = tk.Label(
                section,
                text=self._chronometer_text(folders),
                bg=WIDGET_BG,
                fg=WIDGET_TIMER_COLOR,
                font=(WIDGET_FONT, timer_size, "bold"),
                anchor="center",
            )
            chrono_lbl.pack(fill="x", pady=(1, 0))
            self._bind_widget_interaction(chrono_lbl, self._show_widget_menu)
            self._chronometer_labels.append((chrono_lbl, folders))
        self._apply_saved_size()
        self._position_controls()

    def _apply_saved_size(self):
        """用户拖动边缘设过固定尺寸时,字体变大后保证窗口不会小于内容所需尺寸。"""
        if not self._widget_width or not self._widget_height:
            return
        try:
            self.dashboard.update_idletasks()
            w = max(int(self._widget_width), self.dashboard.winfo_reqwidth())
            h = max(int(self._widget_height), self.dashboard.winfo_reqheight())
            self._widget_width, self._widget_height = w, h
            x, y = self.dashboard.winfo_x(), self.dashboard.winfo_y()
            self.dashboard.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass

    def _show_widget_menu(self, event):
        self._show_context_menu(event, [
            ("刷新(S)", "s", self._on_refresh_all_clicked),
            ("重启(R)", "r", self._on_restart_clicked),
            None,
            ("隐藏到托盘(H)", "h", self.hide_dashboard),
            ("退出(X)", "x", self._on_quit_clicked),
        ])

    def _show_card_menu(self, event, fi):
        self._show_context_menu(event, [
            ("刷新(S)", "s", self._on_refresh_all_clicked),
            ("重启(R)", "r", self._on_restart_clicked),
            ("退出(X)", "x", self._on_quit_clicked),
        ])

    def _close_context_menu(self):
        popup = getattr(self, "_context_menu", None)
        self._context_menu = None
        if popup is not None:
            try:
                self.root.unbind_all("<KeyPress>")
            except Exception:
                pass
            try:
                popup.grab_release()
            except Exception:
                pass
            try:
                popup.destroy()
            except Exception:
                pass

    def _show_context_menu(self, event, items):
        """自绘右键菜单:不用 tk_popup —— 小部件窗口带 WS_EX_NOACTIVATE,
        系统原生/Tk 弹出菜单拿不到键盘焦点,所以之前的 (S)/(R)/(H)/(X) 快捷键按了没反应。
        这里改成普通 Toplevel 并主动抢焦点,自己处理字母快捷键和 Esc/点外部关闭。"""
        self._close_context_menu()
        popup = tk.Toplevel(self.root)
        self._context_menu = popup
        popup.withdraw()
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=WIDGET_BORDER)

        menu_frame = tk.Frame(popup, bg="#F5F5F5")
        menu_frame.pack(padx=1, pady=1)
        entries = []  # (快捷键字母, 回调)
        action_items = [item for item in items if item is not None]

        def invoke(command):
            self._close_context_menu()
            command()

        for item in items:
            if item is None:
                sep = tk.Frame(menu_frame, bg=WIDGET_BORDER, height=1)
                sep.pack(fill="x", padx=4, pady=3)
                continue
            label, shortcut, command = item
            entries.append((shortcut, command))
            row = tk.Label(
                menu_frame,
                text=label,
                bg="#F5F5F5",
                fg="#222222",
                anchor="w",
                padx=14,
                pady=4,
                font=(WIDGET_FONT, 9),
                cursor="hand2",
            )
            row.pack(fill="x")
            row.bind("<Enter>", lambda e, w=row: w.configure(bg="#E5F3FF"))
            row.bind("<Leave>", lambda e, w=row: w.configure(bg="#F5F5F5"))
            row.bind("<Button-1>", lambda e, c=command: (invoke(c), "break")[1])

        popup.update_idletasks()
        w = popup.winfo_reqwidth()
        h = popup.winfo_reqheight()
        x, y = event.x_root, event.y_root
        sw, sh = popup.winfo_screenwidth(), popup.winfo_screenheight()
        x = max(0, min(x, max(0, sw - w)))
        y = max(0, min(y, max(0, sh - h)))
        popup.geometry(f"{w}x{h}+{x}+{y}")
        popup.deiconify()
        popup.lift()

        def on_key(e):
            keysym = e.keysym.lower()
            if keysym == "escape":
                self._close_context_menu()
                return "break"
            for shortcut, command in entries:
                if keysym == shortcut:
                    invoke(command)
                    return "break"
            return None

        # 注意:不能把 callbacks 绑在 Menu 上,绑到 popup 本身并全局兜底,
        # 保证焦点落在弹窗或它子控件时都能收到按键。
        popup.bind("<KeyPress>", on_key)
        self.root.bind_all("<KeyPress>", on_key)

        def on_click_outside(e):
            if not (x <= e.x_root < x + w and y <= e.y_root < y + h):
                self._close_context_menu()

        popup.bind("<ButtonPress>", on_click_outside)

        def on_focus_out(e, p=popup):
            if e.widget is p:
                p.after(80, lambda: self._close_if_popup_unfocused(p))

        popup.bind("<FocusOut>", on_focus_out)
        popup.focus_force()
        try:
            popup.grab_set()
        except Exception:
            pass

    def _close_if_popup_unfocused(self, popup):
        if getattr(self, "_context_menu", None) is not popup:
            return
        try:
            focused = popup.focus_get()
        except Exception:
            focused = None
        if focused is None:
            self._close_context_menu()

    # ---- 新建 / 编辑对话框 ----

    def _on_new_icon_clicked(self, icon=None, item=None):
        # 可能来自 pystray 后台线程,统一排队回主线程再弹窗。
        self._post_ui(
            lambda: self._show_icon_dialog(
                "新建文件夹",
                "",
                EXAMPLE_URL,
                None,
                lambda name, url, color: self.add_folder_icon(
                    name, url, persist=True, color=color
                ),
            )
        )

    def request_edit(self, fi):
        self._post_ui(
            lambda: self._show_icon_dialog(
                "编辑文件夹",
                fi.name,
                fi.url,
                fi.color,
                lambda name, url, color: self.edit_folder_icon(fi, name, url, color),
            )
        )

    def _show_icon_dialog(self, title, initial_name, initial_url, initial_color, on_submit):
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.resizable(False, False)
        dialog.attributes("-topmost", True)

        name_var = tk.StringVar(value=initial_name)
        url_var = tk.StringVar(value=initial_url)

        rows = [
            ("名称(仪表盘显示):", name_var),
            ("URL(文件夹的 API 地址):", url_var),
        ]
        name_entry = None
        url_entry = None
        for i, (label_text, var) in enumerate(rows):
            tk.Label(dialog, text=label_text, anchor="w").grid(
                row=i, column=0, sticky="w", padx=10, pady=(10 if i == 0 else 4, 4)
            )
            entry = tk.Entry(dialog, textvariable=var, width=42)
            entry.grid(row=i, column=1, padx=(0, 10), pady=(10 if i == 0 else 4, 4))
            if var is name_var:
                name_entry = entry
            elif var is url_var:
                url_entry = entry

        # URL 框预填了内容(新建时是示例地址,编辑时是当前地址),默认全选中,方便直接输入覆盖。
        if url_entry is not None:
            url_entry.icursor("end")
            url_entry.select_range(0, "end")

        # 背景颜色:"自动"保持原来的规则(待办橙/华隆红/其它蓝),其余三个颜色手动指定。
        color_var = tk.StringVar(value=initial_color or "auto")
        color_row = len(rows)
        tk.Label(dialog, text="背景颜色:", anchor="w").grid(
            row=color_row, column=0, sticky="w", padx=10, pady=4
        )
        color_frame = tk.Frame(dialog)
        color_frame.grid(row=color_row, column=1, sticky="w", padx=(0, 10), pady=4)
        for key, label, _rgb in ICON_COLOR_CHOICES:
            tk.Radiobutton(
                color_frame, text=label, value=key, variable=color_var
            ).pack(side="left", padx=(0, 8))
        tk.Radiobutton(
            color_frame, text="自动", value="auto", variable=color_var
        ).pack(side="left")
        tk.Label(
            dialog,
            text="自动:待办橙色、华隆红色、其它蓝色;手动选择后覆盖自动规则。",
            anchor="w", fg="#666666",
        ).grid(row=color_row + 1, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 4))

        button_row = len(rows) + 2
        btn_frame = tk.Frame(dialog)
        btn_frame.grid(row=button_row, column=0, columnspan=2, pady=12)

        def submit():
            name = name_var.get().strip()
            url = url_var.get().strip()
            if not name or not url:
                messagebox.showerror("错误", "名称和 URL 不能为空", parent=dialog)
                return
            color = color_var.get()
            on_submit(name, url, None if color == "auto" else color)
            dialog.destroy()

        def cancel():
            dialog.destroy()

        tk.Button(btn_frame, text="确定", width=10, command=submit).pack(side="left", padx=6)
        tk.Button(btn_frame, text="取消", width=10, command=cancel).pack(side="left", padx=6)

        dialog.grab_set()

        # 从托盘菜单弹出的窗口默认不是系统前台窗口,-topmost 只保证置顶、不保证拿到键盘焦点,
        # 所以要主动抢焦点;稍微延迟一下再抢,避免窗口还没被系统真正建好/换到前台就抢焦点失败。
        # 抢到焦点后再把光标落在第一个该填的框上,这样打开就能直接打字,Tab 键会按创建顺序
        # 在"名称 -> URL -> 确定 -> 取消"之间跳转。
        def _activate():
            dialog.lift()
            dialog.focus_force()
            first_entry = url_entry if initial_name else name_entry
            if first_entry is not None:
                first_entry.focus_set()

        dialog.after(50, _activate)

    # ---- 图标管理 ----

    def add_folder_icon(self, name, url, persist, config_id=None, color=None):
        if config_id is None:
            config_id = str(uuid.uuid4())
        fi = FolderIcon(self, config_id, name, url, color)
        self.folder_icons.append(fi)
        fi.start()
        if persist:
            self.config["icons"].append(fi.to_config())
            save_config(self.config)
        self.render_dashboard()
        return fi

    def edit_folder_icon(self, fi, name, url, color=None):
        fi.name = name
        fi.url = url
        fi.color = color if color in ICON_COLOR_RGB else None
        fi.browse_url = None
        fi._last_ok = None
        for c in self.config["icons"]:
            if c.get("id") == fi.config_id:
                c["name"] = name
                c["url"] = url
                if fi.color:
                    c["color"] = fi.color
                else:
                    c.pop("color", None)
                break
        else:
            self.config["icons"].append(fi.to_config())
        save_config(self.config)
        self.render_dashboard()
        fi._on_refresh()

    def remove_folder_icon(self, fi):
        if fi in self.folder_icons:
            self.folder_icons.remove(fi)
        fi.stop()
        self.config["icons"] = [c for c in self.config["icons"] if c.get("id") != fi.config_id]
        save_config(self.config)
        self.render_dashboard()

    # ---- HTTP API 服务器(局域网 -> Tailscale 反向代理) ----

    def toggle_proxy_for(self, fi):
        target = fi.target_base
        if target in self.proxies:
            self._post_ui(lambda: self._show_proxy_edit_dialog(target))
            return
        existing = next(
            (e for e in self.config["proxies"] if e.get("target") == target), None
        )
        if existing and existing.get("port"):
            self._start_proxy_and_notify(target, existing["port"])
        else:
            default_port = urlsplit(target).port or 8000
            self._post_ui(lambda: self._show_proxy_dialog(target, default_port))

    def _show_proxy_edit_dialog(self, target):
        # 代理可能在弹窗排队等待主线程期间被别处(比如另一个指向同一主机的图标)关掉了。
        proxy = self.proxies.get(target)
        if proxy is None:
            return
        current_port = proxy.port
        lan_ip = get_lan_ip()

        dialog = tk.Toplevel(self.root)
        dialog.title("HTTP API服务器设置")
        dialog.resizable(False, False)
        dialog.attributes("-topmost", True)

        tk.Label(
            dialog, text=f"转发到:\n{target}", anchor="w", justify="left"
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 4))
        tk.Label(
            dialog,
            text=f"手机可访问(局域网内):\nhttp://{lan_ip}:{current_port}/",
            anchor="w", justify="left", fg="#1a73e8",
        ).grid(row=1, column=0, columnspan=2, sticky="w", padx=10, pady=4)

        port_var = tk.StringVar(value=str(current_port))
        tk.Label(dialog, text="本机监听端口:", anchor="w").grid(
            row=2, column=0, sticky="w", padx=10, pady=4
        )
        entry = tk.Entry(dialog, textvariable=port_var, width=10)
        entry.grid(row=2, column=1, sticky="w", padx=(0, 10), pady=4)
        entry.icursor("end")
        entry.select_range(0, "end")

        btn_frame = tk.Frame(dialog)
        btn_frame.grid(row=3, column=0, columnspan=2, pady=12)

        def save():
            text = port_var.get().strip()
            if not text.isdigit() or not (1 <= int(text) <= 65535):
                messagebox.showerror("错误", "请输入 1-65535 之间的端口号", parent=dialog)
                return
            new_port = int(text)
            if new_port == current_port:
                dialog.destroy()
                return
            self.stop_proxy(target)
            try:
                self.start_proxy(target, new_port, persist=True)
            except OSError as exc:
                # 换端口失败,把原来的端口重新起回来,避免用户彻底失去这个代理。
                try:
                    self.start_proxy(target, current_port, persist=True)
                except OSError:
                    pass
                messagebox.showerror("错误", f"无法监听端口 {new_port}:\n{exc}", parent=dialog)
                return
            dialog.destroy()
            self._notify_proxy_started(target, new_port)

        def stop_and_close():
            self.stop_proxy(target)
            dialog.destroy()

        def cancel():
            dialog.destroy()

        tk.Button(btn_frame, text="保存", width=10, command=save).pack(side="left", padx=6)
        tk.Button(btn_frame, text="停止代理", width=10, command=stop_and_close).pack(
            side="left", padx=6
        )
        tk.Button(btn_frame, text="取消", width=10, command=cancel).pack(side="left", padx=6)

        dialog.grab_set()
        dialog.focus_set()

    def _show_proxy_dialog(self, target, default_port):
        dialog = tk.Toplevel(self.root)
        dialog.title("建立HTTP API服务器")
        dialog.resizable(False, False)
        dialog.attributes("-topmost", True)

        tk.Label(
            dialog, text=f"转发到:\n{target}", anchor="w", justify="left"
        ).grid(row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 4))

        port_var = tk.StringVar(value=str(default_port))
        tk.Label(dialog, text="本机监听端口(局域网内手机访问用):", anchor="w").grid(
            row=1, column=0, sticky="w", padx=10, pady=4
        )
        entry = tk.Entry(dialog, textvariable=port_var, width=10)
        entry.grid(row=1, column=1, sticky="w", padx=(0, 10), pady=4)
        entry.icursor("end")
        entry.select_range(0, "end")

        btn_frame = tk.Frame(dialog)
        btn_frame.grid(row=2, column=0, columnspan=2, pady=12)

        def submit():
            text = port_var.get().strip()
            if not text.isdigit() or not (1 <= int(text) <= 65535):
                messagebox.showerror("错误", "请输入 1-65535 之间的端口号", parent=dialog)
                return
            port = int(text)
            try:
                self.start_proxy(target, port, persist=True)
            except OSError as exc:
                messagebox.showerror("错误", f"无法监听端口 {port}:\n{exc}", parent=dialog)
                return
            dialog.destroy()
            self._notify_proxy_started(target, port)

        def cancel():
            dialog.destroy()

        tk.Button(btn_frame, text="确定", width=10, command=submit).pack(side="left", padx=6)
        tk.Button(btn_frame, text="取消", width=10, command=cancel).pack(side="left", padx=6)

        dialog.grab_set()
        dialog.focus_set()

    def _start_proxy_and_notify(self, target, port):
        try:
            self.start_proxy(target, port, persist=True)
        except OSError as exc:
            self._post_ui(
                lambda: messagebox.showerror("错误", f"无法监听端口 {port}:\n{exc}")
            )
            return
        self._notify_proxy_started(target, port)

    def _notify_proxy_started(self, target, port):
        lan_ip = get_lan_ip()
        message = (
            f"手机和这台电脑在同一局域网时,可以直接访问:\n"
            f"http://{lan_ip}:{port}/\n\n"
            f"该地址会转发到:\n{target}"
        )
        self._post_ui(lambda: messagebox.showinfo("HTTP API 服务器已启动", message))

    def start_proxy(self, target, port, persist):
        proxy = LocalProxyServer(target, port)  # 端口被占用会在这里抛 OSError
        proxy.start()
        self.proxies[target] = proxy
        if persist:
            for e in self.config["proxies"]:
                if e.get("target") == target:
                    e["port"] = port
                    e["enabled"] = True
                    break
            else:
                self.config["proxies"].append(
                    {"target": target, "port": port, "enabled": True}
                )
            save_config(self.config)

    def stop_proxy(self, target):
        proxy = self.proxies.pop(target, None)
        if proxy:
            proxy.stop()
        for e in self.config["proxies"]:
            if e.get("target") == target:
                e["enabled"] = False
                break
        save_config(self.config)

    def _shutdown_proxies(self):
        for proxy in list(self.proxies.values()):
            proxy.stop()
        self.proxies.clear()

    # ---- 生命周期 ----

    def _on_refresh_all_clicked(self, icon=None, item=None):
        for fi in list(self.folder_icons):
            fi._on_refresh()

    def _on_restart_clicked(self, icon=None, item=None):
        self._launch_new_instance()
        self._on_quit_clicked(icon, item)

    def _launch_new_instance(self):
        # 开发模式下 sys.executable 是 python.exe,脚本路径在 sys.argv 里,要一起带上;
        # 打包成 exe(pyinstaller --onefile)后 sys.executable 就是那个 exe 本身,argv[0] 与它重复,要去掉。
        if getattr(sys, "frozen", False):
            cmd = [sys.executable] + sys.argv[1:]
        else:
            cmd = [sys.executable] + sys.argv
        subprocess.Popen(cmd, cwd=str(Path(__file__).resolve().parent))

    def _on_quit_clicked(self, icon=None, item=None):
        # 可能来自托盘菜单(后台线程)或仪表盘按钮(主线程),统一回主线程收尾退出。
        self._post_ui(self._finish_quit)

    def _finish_quit(self):
        for fi in list(self.folder_icons):
            fi.stop()
        self._shutdown_proxies()
        if _user32 is not None:
            try:
                if self._helper_hwnd:
                    _user32.DestroyWindow(self._helper_hwnd)
            except Exception:
                pass
        try:
            self.main_icon.visible = False
            self.main_icon.stop()
        except Exception:
            pass
        self.root.quit()

    def run(self):
        debug_log(f"=== tray_app 启动,配置里有 {len(self.config['icons'])} 个文件夹 ===")
        needs_save = ensure_picked_folders(self.config)
        for i, item in enumerate(self.config["icons"]):
            if "id" not in item:
                item["id"] = str(uuid.uuid4())
                needs_save = True
            if i > 0:
                time.sleep(ICON_STARTUP_STAGGER_SECONDS)
            debug_log(f"准备添加文件夹 name={item.get('name')} url={item.get('url')}")
            self.add_folder_icon(
                item.get("name", "未命名"),
                item.get("url", ""),
                persist=False,
                config_id=item["id"],
                color=item.get("color"),
            )
        debug_log("所有文件夹已添加完毕(各自的轮询线程已经在后台起来了)")
        if needs_save:
            save_config(self.config)
        self._autostart_proxies()
        debug_log("_autostart_proxies() 完成,准备显示仪表盘并起托盘控制图标")
        self.render_dashboard()
        self._place_dashboard()
        self.show_dashboard()
        self.root.after(100, self._watch_desktop_state)
        self.root.after(1000, self._update_chronometers)
        threading.Thread(target=self.main_icon.run, daemon=True).start()
        self.root.mainloop()

    def _autostart_proxies(self):
        # 重启(先起新进程再关旧进程)时旧进程可能还没释放端口,稍微重试几次再放弃。
        for entry in self.config["proxies"]:
            if not entry.get("enabled") or not entry.get("target") or not entry.get("port"):
                continue
            target, port = entry["target"], entry["port"]
            for attempt in range(5):
                try:
                    self.start_proxy(target, port, persist=False)
                    break
                except OSError:
                    time.sleep(0.3)


if __name__ == "__main__":
    TrayApp().run()
