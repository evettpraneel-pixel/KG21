#!/usr/bin/env python3
"""
pipeline_board.py — 三库 Pipeline 管理面板 v2 (Ins Cream)

零依赖 Python 3 标准库。端口 8000。内联 HTML/CSS/JS。

Phase 4 完成项：
  - Ins Cream 视觉复刻（新调色板 + 软阴影 + SVG 类型徽章）
  - domain 中英双显（读 domains_kv.txt）
  - 第三列 skill 拦截（knowledge/resource 直通 shipped，skill 停留 approved）
  - 物理搬家 + oplog 记账 + 6 秒撤回
  - ⚡ 按钮占位（Phase 5 对接 AI 加工引擎）
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

import requests as req
from bs4 import BeautifulSoup


# ============================================================
# 绝对路径
# ============================================================
ROOT = Path(r"E:\10 second-brain")
REGISTRY = ROOT / "_registry"
META = ROOT / "_meta"
INBOX = ROOT / "00_INBOX" / "_UNSORTED"

import sys as _sys
_sys.path.insert(0, str(ROOT / "_tools"))
from content_cleaner import clean_content
# ============================================================
# domain 中英对照
# ============================================================
def load_domain_kv() -> dict:
    kv = {}
    f = REGISTRY / "domains_kv.txt"
    if f.exists():
        for line in f.read_text(encoding="utf-8").strip().split("\n"):
            m = re.match(r"^([\w\-]+)\s*:\s*(.+)$", line.strip())
            if m:
                kv[m.group(1)] = m.group(2)
    return kv

DOMAIN_KV = load_domain_kv()

# ============================================================
# Frontmatter 解析
# ============================================================
def parse_fm(text: str) -> tuple[dict, str]:
    """返回 (frontmatter_dict, body)"""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, text
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text
    fm = {}
    for line in lines[1:end]:
        m = re.match(r"^\s*(\w[\w\-]*)\s*:\s*(.*?)\s*$", line)
        if m:
            v = m.group(2).strip()
            if len(v) >= 2 and ((v[0]=='"' and v[-1]=='"') or (v[0]=="'" and v[-1]=="'")):
                v = v[1:-1]
            fm[m.group(1)] = v
    return fm, "\n".join(lines[end+1:])

def get_title_summary(text: str) -> tuple[str, str]:
    fm, body = parse_fm(text)
    title, summary = "", ""
    in_code = False
    for line in body.split("\n"):
        if line.strip().startswith("```"):
            in_code = not in_code; continue
        if in_code: continue
        if not title:
            m = re.match(r"^#\s+(.+)", line)
            if m: title = m.group(1).strip()
        if not summary:
            m = re.match(r"^>\s*(.+)", line)
            if m: summary = m.group(1).strip()
        if title and summary: break
    if not title: title = fm.get("title", "")
    if not summary: summary = fm.get("summary", "")
    return title, summary

def read_fm_value(filepath: Path, key: str) -> str:
    if not filepath.exists(): return ""
    text = filepath.read_text(encoding="utf-8")
    fm, _ = parse_fm(text)
    return fm.get(key, "")

def write_fm_status(filepath: Path, updates: dict):
    """替换或新增 frontmatter 字段。"""
    text = filepath.read_text(encoding="utf-8")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        # 无 frontmatter，前置插入
        header = "---\n"
        for k, v in updates.items():
            header += f"{k}: {v}\n"
        header += "---\n"
        filepath.write_text(header + text, encoding="utf-8")
        return

    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i; break
    if end is None:
        filepath.write_text(text, encoding="utf-8"); return

    # 更新已有字段
    updated_keys = set()
    for i in range(1, end):
        m = re.match(r"^\s*(\w[\w\-]*)\s*:", lines[i])
        if m and m.group(1) in updates:
            lines[i] = f"{m.group(1)}: {updates[m.group(1)]}"
            updated_keys.add(m.group(1))

    # 追加新字段到 frontmatter 末尾
    for k, v in updates.items():
        if k not in updated_keys:
            lines.insert(end, f"{k}: {v}")
            end += 1

    filepath.write_text("\n".join(lines), encoding="utf-8")

# ============================================================
# 操作日志
# ============================================================
def oplog_append(kind: str, item_id: str, path: str, old_path: str, 
                 from_status: str, to_status: str):
    f = REGISTRY / "oplog.json"
    if f.exists():
        data = json.loads(f.read_text(encoding="utf-8"))
    else:
        data = {"_max_entries": 200, "entries": []}
    data["entries"].insert(0, {
        "kind": kind,
        "id": item_id,
        "path": path,
        "old_path": old_path,
        "from": from_status,
        "to": to_status,
        "by": "pipeline_board",
        "ts": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "reverted": False
    })
    data["entries"] = data["entries"][:data["_max_entries"]]
    f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def oplog_get_latest() -> dict | None:
    f = REGISTRY / "oplog.json"
    if not f.exists(): return None
    data = json.loads(f.read_text(encoding="utf-8"))
    for e in data.get("entries", []):
        if not e.get("reverted", False):
            return e
    return None

def oplog_mark_reverted(ts: str):
    f = REGISTRY / "oplog.json"
    if not f.exists(): return
    data = json.loads(f.read_text(encoding="utf-8"))
    for e in data.get("entries", []):
        if e.get("ts") == ts:
            e["reverted"] = True
    f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

# ============================================================
# 索引重建
# ============================================================
def run_reindex():
    script = ROOT / "_tools" / "kb_reindex.py"
    if script.exists():
        subprocess.run([sys.executable, str(script)], capture_output=True, 
                       timeout=30, cwd=str(ROOT))

# ============================================================
# 数据聚合
# ============================================================
def get_items() -> dict:
    items = []
    idx = REGISTRY / "index.json"
    if idx.exists():
        index_data = json.loads(idx.read_text(encoding="utf-8"))
        for rid, entry in index_data.items():
            fm = entry.get("frontmatter", {})
            domain_en = fm.get("domain", "")
            domain_cn = DOMAIN_KV.get(domain_en, "")
            items.append({
                "id": rid,
                "path": rid + ".md",
                "abs_path": entry.get("abs_path", ""),
                "title": fm.get("title", rid.rsplit("/",1)[-1]),
                "type": fm.get("type", "knowledge"),
                "status": fm.get("status", "scouted"),
                "source": fm.get("source", ""),
                "domain": domain_en,
                "domain_cn": domain_cn,
                "summary": fm.get("summary", ""),
                "actionable_tip": fm.get("actionable_tip", ""),
                "suggestion": fm.get("suggestion", ""),
                "suggestion_action": fm.get("suggestion_action", ""),
                "rejected_reason": fm.get("rejected_reason", ""),
                "mtime": entry.get("mtime", 0),
                "kind": _determine_kind(rid, fm)
            })

    # 补充 INBOX 原料（未被 kb_reindex 索引的）
    inbox = ROOT / "00_INBOX" / "_UNSORTED"
    indexed_ids = {it["id"] for it in items}
    if inbox.exists():
        for f in sorted(inbox.glob("*.md")):
            rid = f"00_INBOX/_UNSORTED/{f.stem}"
            if rid in indexed_ids: continue
            text = f.read_text(encoding="utf-8")
            fm, _ = parse_fm(text)
            title, _ = get_title_summary(text)
            domain_en = fm.get("domain", "")
            items.append({
                "id": rid,
                "path": rid + ".md",
                "abs_path": str(f.resolve()),
                "title": title or f.stem,
                "type": fm.get("type", "knowledge"),
                "status": "scouted",
                "source": fm.get("source", ""),
                "domain": domain_en,
                "domain_cn": DOMAIN_KV.get(domain_en, ""),
                "summary": fm.get("summary", "待AI抓取分析..."),
                "actionable_tip": "",
                "suggestion": "",
                "suggestion_action": "",
                "rejected_reason": "",
                "mtime": os.path.getmtime(str(f)),
                "kind": "raw"
            })

    # KPI
    kpi = {"inbox_count": 0, "reviewing_count": 0, "total": len(items),
           "by_type": {"knowledge":0,"skill":0,"resource":0,"raw":0},
           "by_status": {"scouted":0,"reviewing":0,"approved":0,"shipped":0,"rejected":0}}
    for it in items:
        if it["kind"] == "raw": kpi["inbox_count"] += 1
        if it["status"] == "reviewing": kpi["reviewing_count"] += 1
        kpi["by_type"][it.get("type","knowledge")] += 1
        kpi["by_status"][it.get("status","scouted")] += 1

    return {"items": items, "kpi": kpi}

def _determine_kind(rid: str, fm: dict) -> str:
    if rid.startswith("00_INBOX"): return "raw"
    t = fm.get("type", "knowledge")
    if t == "skill": return "skill"
    if t == "resource": return "resource"
    return "knowledge"

# ============================================================
# API Handler
# ============================================================
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _json(self, data, code=200):
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode())

    def _html(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(HTML.encode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        p = urlparse(self.path)
        if p.path in ("/", "/index.html"):
            self._html()
        elif p.path == "/api/items":
            self._json(get_items())
        elif p.path == "/api/domains":
            self._json(DOMAIN_KV)
        elif p.path == "/api/flywheel":
            fw = REGISTRY / "flywheel.json"
            self._json(json.loads(fw.read_text(encoding="utf-8")) if fw.exists() else {})
        elif p.path == "/api/oplog":
            f = REGISTRY / "oplog.json"
            data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
            self._json(data.get("entries", [])[:30])
        elif p.path == "/api/file":
            q = parse_qs(p.query)
            fp = unquote(q.get("path", [""])[0])
            target = ROOT / fp
            if not str(target.resolve()).startswith(str(ROOT.resolve())) or not target.exists():
                self._json({"error": "invalid path"}, 403); return
            # 图片直接返回二进制
            if target.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"):
                data = target.read_bytes()
                self.send_response(200)
                ct = {"jpg":"image/jpeg","jpeg":"image/jpeg","png":"image/png",
                      "gif":"image/gif","webp":"image/webp","bmp":"image/bmp"}
                self.send_header("Content-Type", ct.get(target.suffix.lower(), "image/jpeg"))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(data)
                return
            self._json({"content": target.read_text(encoding="utf-8")})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        cl = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(cl).decode() if cl else "{}"
        try:
            data = json.loads(body)
        except:
            data = {}
        p = urlparse(self.path)

        if p.path == "/api/status":
            self._handle_status(data)
        elif p.path == "/api/undo":
            self._handle_undo()
        elif p.path == "/api/feedback":
            self._handle_feedback(data)
        elif p.path == "/api/scrape":
            self._handle_scrape(data)
        elif p.path == "/api/reprocess":
            self._handle_reprocess(data)
        else:
            self._json({"error": "not found"}, 404)

    def _handle_status(self, data: dict):
        item_id = data.get("id", "")
        new_status = data.get("status", "")
        note = data.get("note", "")
        do_move = data.get("move", False)

        # 用 index.json 定位文件
        idx = REGISTRY / "index.json"
        if not idx.exists():
            self._json({"error": "index not found"}, 500); return
        index_data = json.loads(idx.read_text(encoding="utf-8"))
        entry = index_data.get(item_id)
        if not entry:
            # 尝试 INBOX 路径
            fp = ROOT / (item_id + ".md")
            if not fp.exists():
                self._json({"error": f"item not found: {item_id}"}, 404); return
            from_status = "scouted"
        else:
            fp = Path(entry["abs_path"])
            from_status = entry.get("frontmatter", {}).get("status", "scouted")

        if new_status == "deleted":
            if fp.exists():
                fp.unlink()
            self._json({"ok": True, "deleted": item_id})
            return

        if new_status == "rejected" and not note:
            self._json({"error": "rejected requires note"}, 400); return

        old_path = str(fp.resolve())

        # 物理搬家：skill 卡片落地到 20_SKILLS
        moved = False
        new_path = old_path
        if do_move and not str(fp.resolve()).startswith(str((ROOT / "20_SKILLS").resolve())):
            dest_dir = ROOT / "20_SKILLS"
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / fp.name
            shutil.move(str(fp), str(dest))
            fp = dest
            new_path = str(fp.resolve())
            moved = True

        # 更新 frontmatter
        updates = {"status": new_status}
        if do_move:
            updates["type"] = "skill"
        if new_status == "rejected":
            updates["rejected-reason"] = note
        write_fm_status(fp, updates)

        # 记账
        oplog_append("move" if moved else "status", item_id,
                     str(fp.resolve().relative_to(ROOT.resolve())),
                     old_path, from_status, new_status)

        run_reindex()
        self._json({"ok": True, "from": from_status, "to": new_status, "moved": moved})

    def _handle_undo(self):
        entry = oplog_get_latest()
        if not entry:
            self._json({"ok": False, "error": "nothing to undo"}, 400); return

        # 恢复文件位置
        old_path = entry.get("old_path", "")
        cur_path = entry.get("path", "")
        if old_path and old_path != cur_path and Path(cur_path).exists():
            dest = Path(old_path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(cur_path, old_path)

        # 恢复状态
        target = Path(old_path) if old_path and Path(old_path).exists() else Path(cur_path)
        if target.exists():
            write_fm_status(target, {"status": entry["from"]})

        oplog_mark_reverted(entry["ts"])
        run_reindex()
        self._json({"ok": True, "from": entry["to"], "to": entry["from"]})

    def _handle_feedback(self, data: dict):
        fb_path = REGISTRY / "feedback.json"
        fb = json.loads(fb_path.read_text(encoding="utf-8")) if fb_path.exists() else []
        fb.append({
            "ts": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "item_id": data.get("id", ""),
            "feedback": data.get("feedback", "")
        })
        fb_path.write_text(json.dumps(fb, ensure_ascii=False, indent=2), encoding="utf-8")
        self._json({"ok": True})

    def _handle_scrape(self, data: dict):
        """触发网页抓取（内联，不走子进程）。"""
        card_id = data.get("id", "")
        if not card_id:
            self._json({"error": "missing id"}, 400)
            return
        
        # 定位卡片文件
        card_path = ROOT / (card_id + ".md")
        if not card_path.exists():
            self._json({"error": f"card not found: {card_id}"}, 404)
            return
        
        text = card_path.read_text(encoding="utf-8")
        urls = re.findall(r"\[.+?\]\((https?://[^\s\)]+)\)", text)
        if not urls:
            urls = re.findall(r"https?://[^\s<>\"\']+", text)
        
        if not urls:
            self._json({"ok": False, "error": "卡片中没有 URL，请发图片到飞书群用 OCR 通道"})
            return
        
        url = urls[0]
        domain = urlparse(url).netloc.lower()
        
        # 微信文章无法直接抓取，提示用 OCR 通道
        if "mp.weixin.qq.com" in domain:
            self._json({"ok": False, "error": "微信文章请截图发到飞书群，走 OCR→蒸馏通道"})
            return

        # JS 渲染站点：走 Playwright
        js_sites = ["xiaohongshu.com", "xhslink.com", "douyin.com", "v.douyin.com",
                     "zhihu.com", "bilibili.com", "weibo.com"]
        is_js = any(s in domain for s in js_sites)
        
        if is_js:
            self._scrape_with_playwright(url, card_path)
        else:
            self._scrape_with_requests(url, card_path, text)

    def _scrape_with_playwright(self, url: str, card_path: Path):
        """用 Playwright 抓取 JS 渲染页面。"""
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                page.goto(url, timeout=15000, wait_until="networkidle")
                page.wait_for_timeout(2000)  # 等动态内容加载
                content = page.inner_text("body")
                browser.close()
            
            content = clean_content(content, "web")
            content = content[:3000] if len(content) > 3000 else content
            
            text = card_path.read_text(encoding="utf-8")
            placeholder = "### 📝 Core Architecture & Deep Substance Extractions"
            replacement = f"### 📝 页面抓取 ({datetime.now().strftime('%H:%M')})\\n\\n{content}"
            text = text.replace(placeholder, replacement) if placeholder in text else text + f"\\n\\n{replacement}"
            text += f"\\n\\n> 🤖 Playwright 抓取于 {datetime.now().strftime('%Y-%m-%d %H:%M')}\\n"
            card_path.write_text(text, encoding="utf-8")
            self._json({"ok": True, "url": url, "length": len(content)})
        except Exception as e:
            self._json({"ok": False, "error": f"Playwright 抓取失败: {str(e)[:100]}"})

    def _scrape_with_requests(self, url: str, card_path: Path, text: str):
        try:
            r = req.get(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }, timeout=10)
            r.raise_for_status()
            soup = BeautifulSoup(r.text, "html.parser")
            for tag in soup(["script", "style", "nav", "footer"]):
                tag.decompose()
            body = soup.find("body")
            content = body.get_text(separator="\n", strip=True) if body else r.text
            content = clean_content(content, "web")
            if len(content) > 8000:
                content = content[:8000] + "\n\n..."
            
            # 写入卡片
            placeholder = "### 📝 Core Architecture & Deep Substance Extractions\n\n(等待第四阶段大模型异步爬取与真加工)"
            replacement = f"### 📝 原文抓取内容\n\n## 来源: {url}\n\n{content}"
            new_text = text.replace(placeholder, replacement)
            if new_text == text:
                new_text += f"\n\n{replacement}"
            new_text += f"\n\n> 🤖 网页内容抓取于 {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
            card_path.write_text(new_text, encoding="utf-8")
            
            self._json({"ok": True, "url": url, "length": len(content)})
        except Exception as e:
            self._json({"ok": False, "error": f"抓取失败: {str(e)[:100]}"})

    def _handle_reprocess(self, data: dict):
        """重新加工卡片：scouted 原料重新抓取/OCR，reviewing 卡根据反馈重新蒸馏"""
        card_id = data.get("id", "")
        notes = data.get("notes", "")
        
        # 定位卡片文件
        card_path = ROOT / (card_id + ".md")
        if not card_path.exists():
            self._json({"error": f"card not found: {card_id}"}, 404); return
        
        text = card_path.read_text(encoding="utf-8")
        
        # 先清除之前所有自动加工产生的标记块（OCR / 抓取）
        text = re.sub(r'\n?> 🤖.*?OCR.*?\n', '', text)
        text = re.sub(r'\n?> 🤖.*?抓取.*?\n', '', text)
        text = re.sub(r'### 📝 自动 OCR.*?\n\n', '', text, flags=re.DOTALL)
        text = re.sub(r'### 📝 OCR 重新提取.*?\n\n', '', text, flags=re.DOTALL)
        text = re.sub(r'### 📝 原文抓取内容.*?(?=\n---|\n> 🤖|\Z)', '', text, flags=re.DOTALL)
        
        # 提取 URL
        urls = re.findall(r"https?://[^\s)\]]+", text)
        mmbiz_urls = [u for u in urls if "mmbiz.qpic.cn" in u]
        
        if mmbiz_urls:
            # 有微信图片 → 尝试 OCR
            try:
                os.environ["TESSDATA_PREFIX"] = str(ROOT / "_tools" / "tessdata")
                from PIL import Image
                import pytesseract, io
                pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
                
                ocr_results = []
                for i, img_url in enumerate(mmbiz_urls[:5]):
                    r = req.get(img_url, timeout=15)
                    img = Image.open(io.BytesIO(r.content))
                    ocr_text = pytesseract.image_to_string(img, lang="chi_sim+eng").strip()
                    if ocr_text:
                        ocr_results.append(f"### OCR 图{i+1}\n{ocr_text}")
                
                if ocr_results:
                    ocr_block = "\n\n---\n\n".join(ocr_results)
                    placeholder = "### 📝 Core Architecture & Deep Substance Extractions"
                    replacement = f"### 📝 OCR 重新提取 ({datetime.now().strftime('%H:%M')})\n\n{ocr_block}"
                    if placeholder in text:
                        text = text.replace(placeholder, replacement)
                    else:
                        text += f"\n\n{replacement}"
                    text += f"\n\n> 🤖 OCR 重新加工于 {datetime.now().strftime('%Y-%m-%d %H:%M')}{' · 备注: '+notes if notes else ''}\n"
                    card_path.write_text(text, encoding="utf-8")
                    self._json({"ok": True, "action": "ocr", "images": len(ocr_results)})
                else:
                    self._json({"ok": False, "error": "OCR 未识别到文字"})
            except Exception as e:
                self._json({"ok": False, "error": f"OCR 失败: {str(e)[:100]}"})
        else:
            # 没有图片 URL → 尝试网页抓取
            web_urls = [u for u in urls if u.startswith("http") and "mmbiz" not in u]
            if web_urls:
                # 调用 _handle_scrape 的逻辑
                data["id"] = card_id  # reuse scrape handler
                self._handle_scrape(data)
            else:
                self._json({"ok": False, "error": "卡片中没有可识别的 URL 或图片链接"})


# ============================================================
# HTML（Ins Cream 风格，全内联）
# ============================================================
HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>个人知识库</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#fcfbfa;color:#3a322a;min-height:100vh}
:root{
--c-knowledge:#607b6e;--c-skill:#767093;--c-resource:#b86d61;--c-raw:#6b6457;
--bg-knowledge:#e8edea;--bg-skill:#eceaf2;--bg-resource:#f6e8e5;--bg-raw:#f1efe8;
--s-scouted:#8a8a85;--s-reviewing:#cca06a;--s-approved:#5a8f23;--s-shipped:#0f6e56;--s-rejected:#b3392f;
--bg-scouted:#f0efec;--bg-reviewing:#fdf6ec;--bg-approved:#eaf3e2;--bg-shipped:#e2f0ec;--bg-rejected:#fbe9e9;
--orange:#e8743b;
}

/* Top bar */
.topbar{position:sticky;top:0;z-index:100;background:rgba(252,251,250,.95);backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);padding:14px 24px 10px;border-bottom:1px solid rgba(0,0,0,.04)}
.tr1{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:10px}
.tr1 h1{font-size:20px;font-weight:700;color:#3a322a}
.pill{display:inline-flex;align-items:center;gap:4px;padding:4px 12px;border-radius:20px;font-size:13px;font-weight:600}
.pill.inbox{background:#fdf6ea;color:#8a7d68}
.pill.reviewing{background:#fff;border:1.5px solid var(--orange);color:var(--orange)}
.pill.counts{background:#f0efec;color:#6b6457;font-size:12px}
.tr2{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.chip{padding:4px 14px;border-radius:16px;font-size:12px;font-weight:600;border:1px solid #e8e4dc;background:#fff;color:#6b6457;cursor:pointer;display:inline-flex;align-items:center;gap:6px;transition:all .15s}
.chip .dot{width:8px;height:8px;border-radius:50%}
.chip.active{background:var(--orange);color:#fff;border-color:var(--orange)}
.chip.active .dot{background:#fff}
.spacer{flex:1}
.btn-outline{padding:6px 14px;border-radius:14px;font-size:13px;border:1px solid #e0dcd4;background:#fff;color:#6b6457;cursor:pointer}
.btn-outline:hover{background:#f5f3ef}
.btn-primary{padding:7px 18px;border-radius:16px;font-size:13px;font-weight:700;background:var(--orange);color:#fff;border:none;cursor:pointer;transition:all .15s}
.btn-primary:hover{opacity:.9}

/* Kanban */
.kanban-grid{display:grid;grid-template-columns:repeat(5,minmax(180px,1fr));gap:14px;padding:16px 24px 80px;height:calc(100vh - 130px)}
@media(max-width:1100px){.kanban-grid{grid-template-columns:repeat(2,1fr)}}
.kanban-col{display:flex;flex-direction:column;gap:8px;overflow-y:auto}
.col-header{display:flex;align-items:center;gap:8px;padding:8px 0;font-size:13px;font-weight:700;color:#6b6457;position:sticky;top:0;background:#fcfbfa;z-index:5}
.col-dot{width:9px;height:9px;border-radius:50%}
.col-empty{border:1.5px dashed #e0dcd4;border-radius:13px;padding:24px 12px;text-align:center;color:#b0a89a;font-size:13px}

/* Cards */
.card{background:#fff;border:1px solid transparent;border-radius:13px;padding:11px 13px;cursor:pointer;position:relative;transition:all .18s;overflow:hidden}
.card:hover{transform:translateY(-2px);box-shadow:0 4px 24px rgba(0,0,0,.03)}
.card::after{content:'';position:absolute;bottom:0;left:0;right:0;height:3px}
.card.rejected{opacity:.55}
.card.dragging{opacity:.5;transform:scale(.96)}
.col-over{border:2px dashed var(--orange)!important;border-radius:13px}
.card-badge-row{display:flex;align-items:center;gap:6px;margin-bottom:6px}
.type-badge{display:inline-flex;align-items:center;gap:4px;height:26px;padding:0 8px;border-radius:8px;font-size:11px;font-weight:700}
.type-badge svg{width:14px;height:14px}
.tb-knowledge{background:var(--bg-knowledge);color:var(--c-knowledge)}
.tb-skill{background:var(--bg-skill);color:var(--c-skill)}
.tb-resource{background:var(--bg-resource);color:var(--c-resource)}
.tb-raw{background:var(--bg-raw);color:var(--c-raw)}
.card-age{font-size:11px;color:#b0a89a;margin-left:auto}
.card-age.warn{background:#fdeaea;color:#b3392f;padding:1px 7px;border-radius:10px}
.card-title{font-size:13px;font-weight:700;color:#3a322a;line-height:1.4;margin-bottom:4px}
.domain-chip{display:inline-block;padding:1px 7px;border-radius:8px;background:#f6f0e6;color:#8a7d68;font-size:11px;margin:2px 2px 0 0}
.card-suggestion{margin-top:6px;padding:5px 8px;border-radius:8px;background:#fdf4e3;color:#a4641f;font-size:11px;line-height:1.4}
.card-reject-reason{margin-top:6px;padding:5px 8px;border-radius:8px;background:#fdeaea;font-size:11px}

.expand-btn{display:block;width:100%;padding:8px;border:1.5px dashed #e0dcd4;border-radius:10px;background:transparent;color:#b0a89a;font-size:12px;cursor:pointer;margin-top:4px}
.expand-btn:hover{background:#fcfbfa}

/* Drawer */
.d-overlay{position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,.2);z-index:200;opacity:0;pointer-events:none;transition:opacity .22s}
.d-overlay.open{opacity:1;pointer-events:auto}
.drawer{position:fixed;top:0;right:-520px;width:520px;height:100vh;background:#fcfbfa;z-index:210;overflow-y:auto;transition:right .22s;box-shadow:-4px 0 24px rgba(0,0,0,.06);display:flex;flex-direction:column}
.drawer.open{right:0}
.d-header{padding:16px 20px;border-bottom:1px solid rgba(0,0,0,.04);display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.d-close{margin-left:auto;width:32px;height:32px;border-radius:50%;border:1px solid #ddd;background:#fff;cursor:pointer;font-size:16px;display:flex;align-items:center;justify-content:center}
.d-body{padding:16px 20px;flex:1;overflow-y:auto}
.d-footer{padding:12px 20px;border-top:1px solid rgba(0,0,0,.04);display:flex;gap:8px;position:sticky;bottom:0;background:#fcfbfa}
.d-suggestion{background:#fff8f0;padding:12px 14px;border-radius:10px;margin-bottom:14px;font-size:13px;color:#a4641f;position:sticky;top:0;z-index:5}
.status-pill{display:inline-block;padding:2px 10px;border-radius:12px;font-size:12px;font-weight:600}
.facet-chips{margin:8px 0;display:flex;flex-wrap:wrap;gap:4px}
.facet-chip{padding:2px 8px;border-radius:8px;font-size:11px;font-weight:600;background:#f0efec;color:#6b6457}
.btn-act{flex:1;padding:10px 0;border-radius:12px;font-size:14px;font-weight:700;border:none;cursor:pointer;transition:all .15s}
.btn-approve{background:#e7f3e3;color:#3c6b1c}
.btn-modify{background:#fdf4e3;color:#a4641f}
.btn-reject{background:#fdeaea;color:#a33030}
.btn-land{background:var(--orange);color:#fff}
.btn-act:hover{opacity:.85;transform:translateY(-1px)}
.drawer-md h1{font-size:17px;margin:6px 0}
.drawer-md h2{font-size:14px;margin:4px 0}
.drawer-md blockquote{border-left:3px solid var(--orange);padding-left:12px;color:#8a7d68;margin:6px 0}
.drawer-md code{background:#f0efec;padding:1px 5px;border-radius:4px;font-size:12px}
.drawer-md a{color:var(--orange)}
.drawer-md p{margin:3px 0;line-height:1.6}

/* Toast */
.toast{position:fixed;bottom:24px;left:50%;transform:translateX(-50%);background:#2e2a22;color:#faf7f2;padding:10px 20px;border-radius:13px;font-size:13px;z-index:300;cursor:pointer;animation:toastIn .2s}
@keyframes toastIn{from{opacity:0;transform:translateX(-50%) translateY(10px)}to{opacity:1;transform:translateX(-50%) translateY(0)}}

/* Modal */
.modal-overlay{position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,.35);z-index:250;display:flex;align-items:center;justify-content:center}
.modal-box{background:#fff;border-radius:16px;padding:24px;max-width:440px;width:90%;box-shadow:0 8px 40px rgba(0,0,0,.1)}
.modal-box h3{font-size:16px;margin-bottom:8px}
.modal-box textarea{width:100%;padding:8px 12px;border:1px solid #ddd;border-radius:10px;font-size:13px;margin-bottom:12px;min-height:80px;resize:vertical;font-family:inherit}
.modal-btns{display:flex;gap:8px;justify-content:flex-end}
.modal-btns button{padding:8px 18px;border-radius:12px;font-size:13px;font-weight:600;border:1px solid #ddd;cursor:pointer}

/* History */
.hist-overlay{position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,.2);z-index:200;opacity:0;pointer-events:none;transition:opacity .22s}
.hist-overlay.open{opacity:1;pointer-events:auto}
.hist-panel{position:fixed;top:0;right:-400px;width:400px;height:100vh;background:#fcfbfa;z-index:210;overflow-y:auto;transition:right .22s;box-shadow:-4px 0 24px rgba(0,0,0,.06)}
.hist-panel.open{right:0}
.hist-entry{padding:10px 16px;border-bottom:1px solid rgba(0,0,0,.04);font-size:13px;display:flex;align-items:center;gap:10px}
.hist-entry.reverted{opacity:.4}
.hist-undo{margin-left:auto;font-size:11px;color:var(--orange);cursor:pointer;font-weight:600}
</style>
</head>
<body>
<div class="topbar">
  <div class="tr1">
    <h1>个人知识库</h1>
    <span class="pill inbox" id="kp-inbox">0 已收待加工</span>
    <span class="pill reviewing" id="kp-review">0 待批</span>
  </div>
  <div class="tr2" style="justify-content:center">
    <button class="chip active" onclick="setFilter('all')"><span class="dot" style="background:#6b6457"></span>全部</button>
    <button class="chip" onclick="setFilter('knowledge')"><span class="dot" style="background:var(--c-knowledge)"></span>知识</button>
    <button class="chip" onclick="setFilter('skill')"><span class="dot" style="background:var(--c-skill)"></span>技能</button>
    <button class="chip" onclick="setFilter('resource')"><span class="dot" style="background:var(--c-resource)"></span>素材</button>
    <span class="spacer"></span>
    <button class="btn-outline" onclick="openHistory()">历史/撤回</button>
    <button class="btn-primary" onclick="phase5Soon()">⚡ 批今天的(<span id="bp-count">0</span>)</button>
  </div>
</div>
<div class="kanban-grid" id="kanban"></div>

<div id="flywheel-bar" style="margin:0 24px;padding:8px 16px;background:#fff;border-radius:13px;border:1px solid #ece5d8;display:none;overflow:hidden">
  <div style="font-size:12px;font-weight:700;color:#6b6457;margin-bottom:6px">🔄 飞轮进度</div>
  <div id="flywheel-rows"></div>
</div>

<div class="d-overlay" id="dover" onclick="closeDrawer()"></div>
<div class="drawer" id="drawer"><div id="dcontent"></div></div>

<div class="hist-overlay" id="hover"></div>
<div class="hist-panel" id="hpanel"></div>
<div id="toasts"></div>

<script>
// ============ ICONS (SVG, no emoji) ============
const ICONS={
  knowledge:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 016.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 014 19.5v-15A2.5 2.5 0 016.5 2z"/></svg>',
  skill:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14.7 6.3a1 1 0 000 1.4l1.6 1.6a1 1 0 001.4 0l3.77-3.77a6 6 0 01-7.94 7.94l-6.91 6.91a2.12 2.12 0 01-3-3l6.91-6.91a6 6 0 017.94-7.94l-3.76 3.76z"/></svg>',
  resource:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>',
  raw:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11L2 12v6a2 2 0 002 2h16a2 2 0 002-2v-6l-3.45-6.89A2 2 0 0016.76 4H7.24a2 2 0 00-1.79 1.11z"/></svg>'}
const TYPE_NAMES={knowledge:'Knowledge',skill:'Skill',resource:'Resource',raw:'Raw'}
const TCOLORS={knowledge:'#607b6e',skill:'#767093',resource:'#b86d61',raw:'#6b6457'}
const SCOLORS={scouted:'#8a8a85',reviewing:'#cca06a',approved:'#5a8f23',shipped:'#0f6e56',rejected:'#b3392f'}
const SBG={scouted:'#f0efec',reviewing:'#fdf6ec',approved:'#eaf3e2',shipped:'#e2f0ec',rejected:'#fbe9e9'}
const SLABEL={scouted:'刚发现',reviewing:'等你批',approved:'已批待执行',shipped:'已入库',rejected:'已淘汰'}
let items=[],kpi={},filter='all',lastToast=null;
async function load(){const r=await fetch('/api/items');const d=await r.json();items=d.items;kpi=d.kpi;updateKPI();render();
  // 自动清理超过 24 小时的 rejected 卡
  const now=Date.now();const day=86400000;
  items.filter(i=>i.status==='rejected'&&i.mtime&&(now-i.mtime*1000)>day).forEach(i=>fetch('/api/status',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:i.id,status:'deleted',note:'24小时自动清理'})}));
  if(items.some(i=>i.status==='rejected'&&i.mtime&&(now-i.mtime*1000)>day))setTimeout(()=>load(),500);
}
function updateKPI(){document.getElementById('kp-inbox').textContent=kpi.inbox_count+' 已收待加工';document.getElementById('kp-review').textContent=kpi.reviewing_count+' 待批';const t=kpi.by_type||{};document.getElementById('bp-count').textContent=kpi.reviewing_count;
  const chips=document.querySelectorAll('.chip');
  if(chips[1])chips[1].childNodes[chips[1].childNodes.length-1].textContent='知识 ('+(t.knowledge||0)+')';
  if(chips[2])chips[2].childNodes[chips[2].childNodes.length-1].textContent='技能 ('+(t.skill||0)+')';
  if(chips[3])chips[3].childNodes[chips[3].childNodes.length-1].textContent='素材 ('+(t.resource||0)+')';
  loadFlywheel();
}
async function loadFlywheel(){
  try{const r=await fetch('/api/flywheel');const fw=await r.json();
  const bar=document.getElementById('flywheel-bar');
  const rows=document.getElementById('flywheel-rows');
  const counts=fw.all_counts||{};
  const entries=Object.entries(counts).sort((a,b)=>b[1]-a[1]);
  if(!entries.length){bar.style.display='none';return}
  bar.style.display='block';
  rows.innerHTML=entries.map(([d,c])=>{
    const level=Math.floor(c/fw.threshold);
    const next=(level+1)*fw.threshold;
    const pct=Math.min(100,Math.round(c/next*100));
    const tag=level>=1?`<span style='color:#e8743b;font-weight:700'>v${level}</span>`:`<span style='color:#b0a89a'>${c}/${next}</span>`;
    return `<div style='display:flex;align-items:center;gap:8px;margin:3px 0;font-size:12px'>
      <span style='width:100px;color:#6b6457'>${d}</span>
      <span style='flex:1;height:8px;background:#f0efec;border-radius:4px;overflow:hidden'>
        <span style='display:block;height:100%;width:${pct}%;background:${level>=1?'#e8743b':'#607b6e'};border-radius:4px'></span>
      </span>
      <span>${tag}</span></div>`;
  }).join('');}catch(e){}
}
function filtered(){return filter==='all'?items:items.filter(i=>i.type===filter||i.kind===filter)}
function grad(type){const c=TCOLORS[type]||'#6b6457';return'linear-gradient(90deg,'+c+'b3,'+c+'00 78%)'}
function esc(s){return(String(s||'')).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')}
function domainLabel(item){if(!item.domain)return'';return item.domain_cn?item.domain+' ('+item.domain_cn+')':item.domain}

function render(){
  const g=document.getElementById('kanban'),filt=filtered();
  g.innerHTML='';
  ['scouted','reviewing','approved','shipped','rejected'].forEach(s=>{
    const col=document.createElement('div');col.className='kanban-col';col.setAttribute('data-status',s);
    col.ondragover=e=>{e.preventDefault();col.classList.add('col-over')};
    col.ondragleave=()=>col.classList.remove('col-over');
    col.ondrop=e=>{e.preventDefault();col.classList.remove('col-over');handleDrop(e.dataTransfer.getData('text/id'),s)};
    const si=filt.filter(i=>i.status===s);
    const isLong=(s==='shipped'||s==='rejected')&&si.length>5;
    const disp=isLong?si.slice(0,5):si;
    col.innerHTML='<div class="col-header"><span class="col-dot" style="background:'+SCOLORS[s]+'"></span>'+SLABEL[s]+' <span style="color:#b0a89a;font-size:11px">'+si.length+'</span></div>';
    if(!disp.length){const e=document.createElement('div');e.className='col-empty';e.textContent=s==='reviewing'?'没有待批的':'';col.appendChild(e)}
    disp.forEach(i=>col.appendChild(mkcard(i)));
    if(isLong){const b=document.createElement('button');b.className='expand-btn';b.textContent='展开全部 '+si.length+' 条';b.onclick=e=>{e.stopPropagation();col.querySelectorAll('.card,.col-empty').forEach(el=>el.remove());si.forEach(i=>col.appendChild(mkcard(i)));b.remove()};col.appendChild(b)}
    g.appendChild(col);
  })
}

function mkcard(item){
  const c=document.createElement('div');c.className='card'+(item.status==='rejected'?' rejected':'');
  c.onclick=()=>openDrawer(item);
  if(item.status!=='scouted'&&item.kind!=='raw'){c.draggable=true;c.ondragstart=e=>{e.dataTransfer.setData('text/id',item.id);c.classList.add('dragging')};c.ondragend=()=>c.classList.remove('dragging')}
  const t=item.type||'knowledge',ageDays=item.mtime?Math.floor((Date.now()-item.mtime*1000)/86400000):0;
  const ageStr=ageDays===0?'今天':ageDays+' 天',ageCls=(item.status==='reviewing'&&ageDays>7)?' card-age warn':' card-age';
  let h='<div class="card-badge-row"><span class="type-badge tb-'+t+'">'+ICONS[t]+TYPE_NAMES[t]+'</span><span class="'+ageCls+'">'+(item.status==='reviewing'&&ageDays>7?'卡 ':'')+ageStr+'</span></div>';
  h+='<div class="card-title">'+esc(item.title||'未命名')+'</div>';
  if(item.domain){h+='<div style="margin-top:3px"><span class="domain-chip">'+esc(domainLabel(item))+'</span></div>'}
  if(item.status==='reviewing'&&item.suggestion)h+='<div class="card-suggestion">'+esc(item.suggestion.substring(0,70))+'</div>';
  if(item.status==='rejected'&&item.rejected_reason)h+='<div class="card-reject-reason">&times; '+esc(item.rejected_reason.substring(0,50))+'</div>';
  c.innerHTML=h;c.style.boxShadow='inset 0 -3px 0 '+TCOLORS[t]+'18';
  return c
}

async function handleDrop(id,newStatus){
  const item=items.find(i=>i.id===id);if(!item||item.kind==='raw')return;
  if(item.status===newStatus)return;
  // scouted 不可拖到其他状态（只读）
  if(item.status==='scouted')return;
  // skill 卡片拖到 shipped → 强制拦截，先走 approved
  if(item.type==='skill'&&newStatus==='shipped'&&item.status!=='approved'){
    showToast('技能卡片需先经过「已批待执行」再落地归档');return;
  }
  const needLand=(item.type==='skill'&&item.status==='approved'&&newStatus==='shipped');
  // knowledge/resource 从 reviewing 直接到 shipped
  if(item.status==='reviewing'&&newStatus==='shipped'&&item.type!=='skill'){
    newStatus='shipped';
  }
  if(newStatus==='rejected'){const r=await promptDlg('淘汰原因（必填）');if(!r)return;await doStatus(item,newStatus,r,false)}
  else await doStatus(item,newStatus,'',needLand)
}

async function doStatus(item,newStatus,note,move){
  const r=await fetch('/api/status',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:item.id,status:newStatus,note,move})});
  const d=await r.json();if(d.ok){item.status=newStatus;if(note)item.rejected_reason=note;await load();showToast('已改为 '+SLABEL[newStatus],true)}else showToast('操作失败')
}

async function doUndo(){
  const r=await fetch('/api/undo',{method:'POST'});const d=await r.json();
  if(d.ok){await load();showToast('已撤回: '+d.from+' → '+d.to)}else showToast('没有可撤回的操作')
}

function openDrawer(item){
  document.getElementById('dover').classList.add('open');document.getElementById('drawer').classList.add('open');
  const dc=document.getElementById('dcontent'),t=item.type||'knowledge';
  let h='<div class="d-header"><span class="status-pill" style="background:'+SBG[item.status]+';color:'+SCOLORS[item.status]+'">'+SLABEL[item.status]+'</span><strong>'+esc(item.title||'未命名')+'</strong><button class="d-close" onclick="closeDrawer()">&times;</button></div>';
  h+='<div class="d-body">';
  h+='<div class="facet-chips"><span class="facet-chip">'+TYPE_NAMES[t]+'</span>';
  if(item.domain)h+='<span class="facet-chip">'+esc(domainLabel(item))+'</span>';
  if(item.source)h+='<span class="facet-chip">来源: '+esc(item.source)+'</span>';
  h+='</div>';
  if(item.suggestion)h+='<div class="d-suggestion">AI 建议: '+esc(item.suggestion)+' <b>['+(item.suggestion_action||'')+']</b></div>';
  if(item.rejected_reason)h+='<div class="d-suggestion" style="background:#fdeaea;color:#b3392f">&times; '+esc(item.rejected_reason)+'</div>';
  h+='<div class="drawer-md" id="dmd">加载中...</div></div>';
  // Footer: 按列区分
  if(item.status==='reviewing'){
    h+='<div class="d-footer"><button class="btn-act btn-approve" onclick="reviewAction(\''+item.id+'\',\'approve\')">通过</button><button class="btn-act btn-modify" onclick="reviewAction(\''+item.id+'\',\'modify\')">要修改</button><button class="btn-act btn-reject" onclick="reviewAction(\''+item.id+'\',\'reject\')">不通过</button></div>'
  }else if(item.status==='approved'&&t==='skill'){
    h+='<div class="d-footer"><button class="btn-act btn-land" onclick="landSkill(\''+item.id+'\')">落地归档</button></div>'
  }else if(item.status==='scouted'||item.kind==='raw'){
    if(item.source==='WeChat'){
      h+='<div class="d-footer"><button class="btn-act btn-reject" onclick="rejectWechat(\''+item.id+'\')">📷 截图已发飞书群</button></div>'
    }else{
      h+='<div class="d-footer" style="gap:8px"><button class="btn-act btn-land" onclick="scrapeCard(\''+item.id+'\')">⚡ 去加工</button><button class="btn-act" style="background:#f0efec;color:#6b6457;font-size:13px" onclick="reprocessCard(\''+item.id+'\')">🔄 重新加工</button><button class="btn-act" style="background:#fdeaea;color:#b3392f;font-size:12px" onclick="deleteCard(\''+item.id+'\')">🗑️ 删除</button></div>'
    }
  }else if(item.status==='rejected'){
    h+='<div class="d-footer" style="justify-content:center"><button class="btn-act" style="background:#f0efec;color:#6b6457" onclick="doStatus(items.find(i=>i.id===\''+item.id+'\'),\'reviewing\',\'\',false)">重新审核</button></div>'
  }
  dc.innerHTML=h;
  fetch('/api/file?path='+encodeURIComponent(item.id+'.md')).then(r=>r.json()).then(d=>{
    const el=document.getElementById('dmd');if(el&&d.content)el.innerHTML=md2html(d.content)
  })
}

function closeDrawer(){document.getElementById('dover').classList.remove('open');document.getElementById('drawer').classList.remove('open')}

async function reviewAction(id,action){
  const item=items.find(i=>i.id===id);if(!item)return;
  if(action==='approve'){
    if(item.type==='skill')await doStatus(item,'approved','',false);
    else await doStatus(item,'shipped','',false);
  }else if(action==='modify'){
    const fb=await promptDlg('修改意见');if(!fb)return;
    await fetch('/api/feedback',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:item.id,feedback:fb})});
    showToast('意见已保存，正在重新加工...');
    // 自动触发重新加工
    setTimeout(async()=>{
      const r=await fetch('/api/reprocess',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:item.id,notes:fb})});
      const d=await r.json();
      if(d.ok){await load();showToast('✅ 已根据修改意见重新加工')}
      else showToast('⚠️ 自动加工未完成，请手动触发「重新加工」')
    },500);
    closeDrawer()
  }else if(action==='reject'){
    const r=await promptDlg('淘汰原因（必填）');if(!r)return;
    await doStatus(item,'rejected',r,false);closeDrawer()
  }
}

async function landSkill(id){
  const item=items.find(i=>i.id===id);if(!item)return;
  const ok=await confirmDlg('确认落地','将技能卡片归档到 20_SKILLS/ 并标记为已入库。');
  if(!ok)return;
  await doStatus(item,'shipped','',true);closeDrawer()
}

async function scrapeCard(id){
  showToast('⚡ 正在抓取网页内容...');
  const r=await fetch('/api/scrape',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id})});
  const d=await r.json();
  if(d.ok){showToast('✅ 抓取完成！'+d.urls_succeeded+'/'+d.urls_processed+' 个链接成功 · 共 '+d.total_length+' 字符');closeDrawer();await load()}
  else showToast('❌ 抓取失败: '+(d.error||'未知错误'))
}

async function rejectWechat(id){
  const item=items.find(i=>i.id===id);if(!item)return;
  await doStatus(item,'rejected','微信文章请截图发到飞书群',false);
  closeDrawer();showToast('📷 已归档，请截图发到飞书群走 OCR 通道');
}

async function deleteCard(id){
  if(!confirm('确认删除这张卡片？'))return;
  await fetch('/api/status',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:id,status:'deleted',note:'手动删除'})});
  showToast('已删除');closeDrawer();await load();
}

async function reprocessCard(id){
  showToast('🔄 正在重新加工...');
  const r=await fetch('/api/reprocess',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id})});
  const d=await r.json();
  if(d.ok){showToast('✅ 重新加工完成！'+d.images+' 张图已 OCR');await load();closeDrawer()}
  else showToast('❌ 加工失败: '+(d.error||'未知'))
}

function md2html(t){
  t=t.replace(/^---[\s\S]*?---\n*/,'');t=esc(t);
  t=t.replace(/^### (.+)$/gm,'<h3>$1</h3>');t=t.replace(/^## (.+)$/gm,'<h2>$1</h2>');t=t.replace(/^# (.+)$/gm,'<h1>$1</h1>');
  t=t.replace(/^&gt; (.+)$/gm,'<blockquote>$1</blockquote>');t=t.replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>');
  t=t.replace(/`([^`]+)`/g,'<code>$1</code>');t=t.replace(/^- (.+)$/gm,'<li>$1</li>');
  t=t.replace(/(<li>.*<\/li>\n?)+/g,'<ul>$&</ul>');t=t.replace(/\[([^\]]+)\]\(([^)]+)\)/g,'<a href="$2" target="_blank">$1</a>');
  t=t.replace(/\n\n/g,'</p><p>');return'<p>'+t+'</p>'
}

function showToast(msg,undo){
  const c=document.getElementById('toasts'),t=document.createElement('div');t.className='toast';
  t.innerHTML=msg+(undo?' <span style="text-decoration:underline;cursor:pointer" onclick="doUndo()">撤回</span>':'');
  c.appendChild(t);setTimeout(()=>t.remove(),6000)
}

function setFilter(f){filter=f;document.querySelectorAll('.chip').forEach(c=>c.classList.remove('active'));const m={all:0,knowledge:1,skill:2,resource:3};document.querySelectorAll('.chip')[m[f]]?.classList.add('active');render()}

async function openHistory(){
  const r=await fetch('/api/oplog');const entries=await r.json();
  let h='<div style="padding:14px 16px;border-bottom:1px solid rgba(0,0,0,.04);display:flex;align-items:center"><strong>操作历史</strong><button style="margin-left:auto;width:32px;height:32px;border-radius:50%;border:1px solid #ddd;background:#fff;cursor:pointer" onclick="closeHistory()">&times;</button></div>';
  entries.forEach(e=>{h+='<div class="hist-entry'+(e.reverted?' reverted':'')+'"><span>'+esc((e.id||'').substring(0,30))+'</span><span style="color:#b0a89a;font-size:11px">'+e.from+'→'+e.to+'</span><span style="color:#b0a89a;font-size:11px;margin-left:auto">'+(e.ts||'').substring(11,19)+'</span>'+(e.reverted?'<span style="font-size:11px;color:#b0a89a">已撤回</span>':'<span class="hist-undo" onclick="undoEntry(\''+e.ts+'\')">撤回</span>')+'</div>'});
  document.getElementById('hpanel').innerHTML=h;document.getElementById('hover').classList.add('open');document.getElementById('hpanel').classList.add('open')
}
function closeHistory(){document.getElementById('hover').classList.remove('open');document.getElementById('hpanel').classList.remove('open')}
async function undoEntry(ts){const r=await fetch('/api/undo',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ts})});const d=await r.json();if(d.ok){await load();showToast('已撤回');closeHistory()}else showToast('撤回失败')}

function promptDlg(title){return new Promise(r=>{const o=document.createElement('div');o.className='modal-overlay';o.innerHTML='<div class="modal-box"><h3>'+title+'</h3><textarea id="pi"></textarea><div class="modal-btns"><button onclick="this.closest(\'.modal-overlay\').remove();window._pr=\'\'">取消</button><button style="background:var(--orange);color:#fff;border:none" onclick="var v=document.getElementById(\'pi\').value;this.closest(\'.modal-overlay\').remove();window._pr=v">确认</button></div></div>';document.body.appendChild(o);setTimeout(()=>document.getElementById('pi')?.focus(),50);const c=setInterval(()=>{if(!document.body.contains(o)){clearInterval(c);r(window._pr||'')}},100)})}
function confirmDlg(title,msg){return new Promise(r=>{const o=document.createElement('div');o.className='modal-overlay';o.innerHTML='<div class="modal-box"><h3>'+title+'</h3><p>'+msg+'</p><div class="modal-btns"><button onclick="this.closest(\'.modal-overlay\').remove();window._cr=false">取消</button><button style="background:var(--orange);color:#fff;border:none" onclick="this.closest(\'.modal-overlay\').remove();window._cr=true">确认</button></div></div>';document.body.appendChild(o);const c=setInterval(()=>{if(!document.body.contains(o)){clearInterval(c);r(window._cr||false)}},100)})}
function phase5Soon(){showToast('Phase 5 开放 AI 加工引擎，敬请期待')}

load();setInterval(load,30000);
</script>
</body></html>"""


# ============================================================
# Main
# ============================================================
def main():
    port = 8000
    print(f"个人知识库 (Ins Cream)")
    print(f"   http://localhost:{port}")
    print(f"   根目录: {ROOT}")
    print(f"   domain 映射: {len(DOMAIN_KV)} 条")
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        server.server_close()

if __name__ == "__main__":
    import traceback
    while True:
        try:
            main()
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"\n⚠️ 看板崩溃: {e}")
            traceback.print_exc()
            print("🔄 10 秒后自动重启...")
            import time
            time.sleep(10)
            print("🔄 正在重启...")
