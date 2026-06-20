#!/usr/bin/env python3
"""
feishu_gateway.py — 飞书本地直连网关

每 5 分钟主动轮询飞书指定群的未读消息，解析链接/图片/文本，
生成原始 Markdown 原料卡 → 落盘 00_INBOX/_UNSORTED/。
零 Token 消耗，纯捕获。

用法：
    python feishu_gateway.py
    浏览器 http://localhost:8001 查看状态
    POST http://localhost:8001/api/poll 手动触发轮询

依赖：Python 3 标准库（http.server, urllib, json, os, threading），零外部依赖。
"""

import json
import os
import random
import re
import sys
import threading
import time
import traceback
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import sys
sys.path.insert(0, str(Path(__file__).parent / "_tools"))
from auto_ocr import auto_ocr_card


# ============================================================
# 绝对路径基准
# ============================================================
ROOT = Path(r"E:\10 second-brain")
INBOX = ROOT / "00_INBOX" / "_UNSORTED"
META = ROOT / "_meta"
STATE_FILE = META / "feishu_state.json"

import os

# ============================================================
# 飞书凭证（从环境变量读取，防止密钥泄露）
# ============================================================
FEISHU_APP_ID = os.environ.get("FEISHU_APP_ID", "")
FEISHU_APP_SECRET = os.environ.get("FEISHU_APP_SECRET", "")
FEISHU_CHAT_ID = os.environ.get("FEISHU_CHAT_ID", "")

FEISHU_AUTH_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
FEISHU_MSG_LIST_URL = (
    f"https://open.feishu.cn/open-apis/im/v1/messages"
    f"?container_id_type=chat&container_id={FEISHU_CHAT_ID}"
    f"&sort_type=ByCreateTimeDesc&page_size=15"
)
FEISHU_MSG_CONTENT_URL = "https://open.feishu.cn/open-apis/im/v1/messages"


# ============================================================
# 认证
# ============================================================

_access_token: str = ""
_token_expires_at: float = 0.0


def get_access_token() -> str:
    """获取 tenant_access_token，带缓存。"""
    global _access_token, _token_expires_at
    if _access_token and time.time() < _token_expires_at - 60:
        return _access_token

    body = json.dumps({"app_id": FEISHU_APP_ID, "app_secret": FEISHU_APP_SECRET}).encode()
    req = Request(FEISHU_AUTH_URL, data=body,
                  headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
    except Exception as e:
        log(f"❌ 获取飞书 token 失败：{e}")
        return ""

    if data.get("code") != 0:
        log(f"❌ 飞书认证失败：{data}")
        return ""

    _access_token = data["tenant_access_token"]
    _token_expires_at = time.time() + data.get("expire", 7200)
    return _access_token


def feishu_get(url: str, params: dict = None) -> dict | None:
    """飞书 API GET 请求封装。"""
    token = get_access_token()
    if not token:
        return None
    if params:
        qs = "&".join(f"{k}={v}" for k, v in params.items())
        url = f"{url}?{qs}"
    req = Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
            if data.get("code") != 0:
                log(f"⚠️  API 返回非 0：{data.get('msg', data)}")
                return None
            return data.get("data", {})
    except URLError as e:
        log(f"⚠️  网络错误：{e}")
        return None
    except Exception as e:
        log(f"⚠️  请求异常：{e}")
        return None


# ============================================================
# 来源自动判定
# ============================================================

def detect_source(text: str, msg_type: str = "text") -> str:
    """根据消息内容和类型自动判定 source。"""
    t = text.lower()
    if msg_type in ("image", "media"):
        return "Image"
    if "mp.weixin.qq.com" in t:
        return "WeChat"
    if "douyin.com" in t or "v.douyin.com" in t:
        return "Douyin"
    if "github.com" in t:
        return "GitHub"
    if "feishu.cn" in t or "bytedance.net" in t or "larkoffice.com" in t:
        return "Feishu"
    if "1688.com" in t or "pinduoduo.com" in t or "yangkeduo.com" in t:
        return "Web"
    # 含链接的归 Web
    if re.search(r"https?://", t):
        return "Web"
    return "Text"


def extract_urls(text: str) -> list[str]:
    """从文本中提取所有 URL。"""
    return re.findall(r"https?://[^\s<>\"\']+", text)


# ============================================================
# 消息抓取与加工
# ============================================================

def load_state() -> dict:
    """加载轮询状态（上次处理的 message_id）。"""
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"processed_ids": [], "last_poll": ""}


def save_state(state: dict):
    """保存轮询状态。"""
    META.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch_messages(last_id: str = "") -> list[dict]:
    """拉取群消息列表，返回新消息（倒序，最新的在前）。"""
    url = FEISHU_MSG_LIST_URL
    if last_id:
        url += f"&page_token={last_id}"
    data = feishu_get(url)
    if not data:
        return []
    items = data.get("items", [])
    # 去重：只保留上次未见过的
    # Feishu API 的 messages 按时间倒序，我们用 page_token 控制已读
    return items


def get_message_content(message_id: str) -> str:
    """获取消息的完整内容。"""
    data = feishu_get(f"{FEISHU_MSG_CONTENT_URL}/{message_id}")
    if not data:
        return ""

    items = data.get("items", [])
    if not items:
        return ""

    msg = items[0]
    msg_type = msg.get("msg_type", "text")
    body_str = msg.get("body", {}).get("content", "{}")

    try:
        body = json.loads(body_str)
    except json.JSONDecodeError:
        return body_str

    if msg_type == "text":
        return body.get("text", "")
    elif msg_type == "post":
        # 富文本：提取 text 和链接
        parts = []
        content_blocks = body.get("content", [])
        if isinstance(content_blocks, list):
            for block in content_blocks:
                if isinstance(block, list):
                    for elem in block:
                        if isinstance(elem, dict):
                            if elem.get("tag") == "text":
                                parts.append(elem.get("text", ""))
                            elif elem.get("tag") == "a":
                                parts.append(elem.get("href", ""))
        return "\n".join(parts)
    elif msg_type in ("image", "file", "media"):
        return body.get("file_key", body.get("image_key", ""))
    return body_str


def build_markdown_card(text: str, source: str, urls: list[str], timestamp: str) -> str:
    """生成原始原料 Markdown 卡片。"""
    file_id = f"00_INBOX/_UNSORTED/capture_{timestamp}"
    # title 铁律：绝不暴露原始 URL，用语义化占位
    if re.match(r"^https?://", text.strip()):
        title_text = "🌐 飞书新捕获链接"
    elif text.strip().startswith("@"):
        title_text = "💬 飞书新捕获消息"
    elif text.strip():
        title_text = text[:60].replace("\n", " ").strip()
    else:
        title_text = "飞书新捕获消息"
    url_section = ""
    if urls:
        url_lines = "\n".join(
            f"[🌐 Click Here to Open Original Reference Link]({u})" for u in urls
        )
        url_section = f"\n---\n{url_lines}\n"

    md = f"""---
id: {file_id}
title: {title_text}
type: knowledge
status: scouted
source: {source}
domain:
summary: 待AI抓取分析...
actionable_tip: 待AI抓取分析...
---

### 📝 Core Architecture & Deep Substance Extractions

(等待第四阶段大模型异步爬取与真加工)
{url_section}
"""
    return md


def process_message(msg: dict, state: dict) -> int:
    """处理单条消息，生成原料卡。返回 1（已处理）或 0（跳过）。"""
    msg_id = msg.get("message_id", "")
    processed = state.get("processed_ids", [])
    if msg_id in processed:
        return 0

    # 兜底：通过时间戳检查文件是否已存在
    ts = datetime.fromtimestamp(
        int(msg.get("create_time", "0")) / 1000
    ).strftime("%Y%m%d_%H%M")
    existing = list(INBOX.glob(f"capture_{ts}_*.md"))
    if existing:
        # 文件已存在，补录 ID 到状态
        processed.append(msg_id)
        state["last_poll"] = datetime.now().isoformat()
        save_state(state)
        return 0

    msg_type = msg.get("msg_type", "text")
    body_str = msg.get("body", {}).get("content", "{}")

    try:
        body = json.loads(body_str)
    except json.JSONDecodeError:
        body = {}

    # 提取文本
    text = ""
    if msg_type == "text":
        text = body.get("text", "")
    elif msg_type == "post":
        parts = []
        content_blocks = body.get("content", [])
        if isinstance(content_blocks, list):
            for block in content_blocks:
                if isinstance(block, list):
                    for elem in block:
                        if isinstance(elem, dict):
                            if elem.get("tag") == "text":
                                parts.append(elem.get("text", ""))
                            elif elem.get("tag") == "a":
                                parts.append(elem.get("href", ""))
        text = " ".join(parts)
    else:
        text = json.dumps(body, ensure_ascii=False)

    if not text.strip():
        return 0

    source = detect_source(text, msg_type)
    urls = extract_urls(text)
    ts = datetime.fromtimestamp(
        int(msg.get("create_time", "0")) / 1000
    ).strftime("%Y%m%d_%H%M")
    rand_suffix = f"{random.randint(1000, 9999)}"
    timestamp_key = f"{ts}_{rand_suffix}"

    filename = f"capture_{timestamp_key}.md"
    filepath = INBOX / filename

    card = build_markdown_card(text, source, urls, timestamp_key)
    INBOX.mkdir(parents=True, exist_ok=True)
    filepath.write_text(card, encoding="utf-8")

    # 自动 OCR：检测到微信图片 URL 时自动抓取并写入
    if source in ("Web", "Image") and urls:
        try:
            auto_ocr_card(filepath, urls)
        except Exception as e:
            log(f"WARN: auto OCR failed: {e}")

    # 更新状态
    state.setdefault("processed_ids", []).append(msg_id)
    if len(state["processed_ids"]) > 500:
        state["processed_ids"] = state["processed_ids"][-200:]
    state["last_poll"] = datetime.now().isoformat()
    save_state(state)

    # 记账
    record_ingested(file_id=f"00_INBOX/_UNSORTED/capture_{timestamp_key}",
                    source=source, filename=filename)

    log(f"📥 捕获 → {filename}  [{source}]")
    return 1


def record_ingested(file_id: str, source: str, filename: str):
    """写入 _meta/ingested.json。"""
    ingested_path = META / "ingested.json"
    if ingested_path.exists():
        data = json.loads(ingested_path.read_text(encoding="utf-8"))
    else:
        data = {"ingested": [], "skipped": []}

    data["ingested"].append({
        "id": file_id,
        "filename": filename,
        "source": source,
        "ts": datetime.now().isoformat(),
    })
    ingested_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ============================================================
# 轮询主循环
# ============================================================

_poll_count = 0
_last_result = ""
_poll_lock = threading.Lock()


def do_poll() -> str:
    """执行一次轮询。返回结果字符串。"""
    global _poll_count, _last_result
    with _poll_lock:
        _poll_count += 1
        try:
            state = load_state()
            messages = fetch_messages()
            if not messages:
                _last_result = "无新消息"
                return _last_result

            captured = 0
            for msg in messages:
                captured += process_message(msg, state)

            if captured > 0:
                # 消息已入 INBOX，跑一次 reindex 刷新索引
                try:
                    import subprocess
                    subprocess.run(
                        [sys.executable, str(ROOT / "_tools" / "kb_reindex.py")],
                        capture_output=True, timeout=30,
                        cwd=str(ROOT)
                    )
                except Exception:
                    pass

            _last_result = f"捕获 {captured} 条，扫描 {len(messages)} 条"
        except Exception as e:
            _last_result = f"错误：{e}"
            traceback.print_exc()
        return _last_result


def poll_loop(interval: int = 300):
    """后台轮询循环，每 interval 秒拉一次。"""
    log(f"🚀 飞书网关已启动，每 {interval}s 轮询群 {FEISHU_CHAT_ID}")
    while True:
        do_poll()
        time.sleep(interval)


# ============================================================
# 日志
# ============================================================

def log(msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


# ============================================================
# HTTP 服务（8001 端口）
# ============================================================

STATUS_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>飞书网关状态</title>
<style>
body{font-family:-apple-system,"PingFang SC",sans-serif;background:#faf7f2;color:#3a322a;
padding:40px;max-width:600px;margin:0 auto}
h1{font-size:20px;margin-bottom:16px}
.card{background:#fff;border:1px solid #ece5d8;border-radius:13px;padding:16px 20px;margin:12px 0}
.label{font-size:12px;color:#b0a89a;text-transform:uppercase}
.value{font-size:15px;font-weight:600;margin-top:2px}
.green{color:#0f6e56}.orange{color:#e8743b}
.btn{display:inline-block;padding:10px 24px;background:#e8743b;color:#fff;border-radius:16px;
text-decoration:none;font-weight:700;font-size:14px;margin-top:16px}
.btn:hover{opacity:.9}
.log{font-size:12px;color:#b0a89a;margin-top:16px}
</style>
</head>
<body>
<h1>🔗 飞书网关 · 运行中</h1>
<div class="card">
<div class="label">群 ID</div><div class="value">{chat_id}</div>
</div>
<div class="card">
<div class="label">轮询次数</div><div class="value green">{poll_count}</div>
</div>
<div class="card">
<div class="label">最近结果</div><div class="value">{last_result}</div>
</div>
<a class="btn" href="/api/poll">⚡ 手动触发轮询</a>
<div class="log">每 5 分钟自动轮询 · 零 Token 消耗 · 纯本地闭环</div>
</body>
</html>"""


class GatewayHandler(BaseHTTPRequestHandler):

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path == "/" or self.path == "/status":
            html = STATUS_HTML.format(
                chat_id=FEISHU_CHAT_ID,
                poll_count=_poll_count,
                last_result=_last_result or "等待首次轮询..."
            )
            self._respond(200, html, "text/html")
        elif self.path == "/api/poll":
            result = do_poll()
            self._respond(200, json.dumps({"ok": True, "result": result}, ensure_ascii=False), "application/json")
        elif self.path == "/api/state":
            state = load_state()
            self._respond(200, json.dumps(state, ensure_ascii=False), "application/json")
        else:
            self._respond(404, "not found", "text/plain")

    def do_POST(self):
        if self.path == "/api/poll":
            result = do_poll()
            self._respond(200, json.dumps({"ok": True, "result": result}, ensure_ascii=False), "application/json")
        else:
            self._respond(404, "not found", "text/plain")

    def _respond(self, code: int, body: str, content_type: str):
        self.send_response(code)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))


# ============================================================
# 主入口
# ============================================================

def main():
    META.mkdir(parents=True, exist_ok=True)
    INBOX.mkdir(parents=True, exist_ok=True)

    # 启动后台轮询线程
    poller = threading.Thread(target=poll_loop, args=(300,), daemon=True)
    poller.start()

    # 启动 HTTP 服务
    port = 8001
    print(f"🔗 飞书网关 → http://localhost:{port}")
    print(f"   群 ID：{FEISHU_CHAT_ID}")
    print(f"   轮询间隔：5 分钟")
    print(f"   按 Ctrl+C 停止")

    server = HTTPServer(("0.0.0.0", port), GatewayHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n👋 网关已停止")
        server.server_close()


if __name__ == "__main__":
    import traceback
    while True:
        try:
            main()
        except KeyboardInterrupt:
            print("\n👋 网关已停止")
            break
        except Exception as e:
            print(f"\n⚠️ 网关崩溃: {e}")
            traceback.print_exc()
            print(f"🔄 10 秒后自动重启...")
            import time
            time.sleep(10)
            print(f"🔄 正在重启...")
