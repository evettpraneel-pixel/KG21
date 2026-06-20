#!/usr/bin/env python3
"""
web_scraper.py — 网页内容抓取引擎

读取 INBOX 原料卡底部的 URL，抓取正文内容，填入卡片 body。
纯数据抓取，零 AI 参与。
微信文章自动走 Playwright 无头浏览器绕过反爬。

用法：
    python _tools/web_scraper.py <card_id>          # 抓取指定卡片
    python _tools/web_scraper.py --all               # 批量抓取所有待加工卡片

依赖：requests, beautifulsoup4
可选：playwright（微信文章抓取需要，安装见 README）
"""

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from content_cleaner import clean_content

# Playwright 可选导入（微信文章需要）
_has_playwright = False
try:
    from playwright.sync_api import sync_playwright
    _has_playwright = True
except ImportError:
    pass


# ============================================================
# 绝对路径
# ============================================================
ROOT = Path(r"E:\10 second-brain")
INBOX = ROOT / "00_INBOX" / "_UNSORTED"
INDEX_PATH = ROOT / "_registry" / "index.json"

# ============================================================
# Headers（模拟浏览器，防 403）
# ============================================================
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}


# ============================================================
# 内容提取
# ============================================================

def fetch_url(url: str, timeout: int = 15) -> str | None:
    """抓取单个 URL 的 HTML。微信域名自动走 Playwright（除非 SCRAPER_NO_PLAYWRIGHT=1）。"""
    domain = urlparse(url).netloc.lower()
    if "mp.weixin.qq.com" in domain and _has_playwright and not os.environ.get("SCRAPER_NO_PLAYWRIGHT"):
        return _fetch_wechat_playwright(url, timeout)
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
        resp.raise_for_status()
        if resp.encoding and resp.encoding.lower() != "utf-8":
            resp.encoding = resp.apparent_encoding or "utf-8"
        return resp.text
    except Exception as e:
        print(f"  ⚠️  抓取失败: {url[:60]}... → {e}")
        return None


def _fetch_wechat_playwright(url: str, timeout: int = 15) -> str | None:
    """用 Playwright 无头 Chromium 抓取微信文章（绕过反爬）。"""
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
                viewport={"width": 1280, "height": 800},
                locale="zh-CN"
            )
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)
            # 等 body 加载 + 额外等 3 秒让 JS 渲染
            page.wait_for_selector("body", timeout=5000)
            page.wait_for_timeout(3000)
            # 尝试滚动触发懒加载
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1000)
            html = page.content()
            browser.close()
            return html
    except Exception as e:
        print(f"  ⚠️  Playwright 抓取失败: {e}")
        return None


def extract_wechat(html: str) -> str:
    """提取微信公众号文章正文。包含隐藏元素中的内容。"""
    soup = BeautifulSoup(html, "html.parser")
    content = soup.select_one("#js_content, .rich_media_content")
    if content:
        # 不移除隐藏元素，保留全部文本
        # 只移除明显的 UI 装饰
        for tag in content.select(".reward_area, .like_comment_wrp, .qr_code_pc_outer, "
                                   "#js_pc_qr_code, .rich_media_area_extra, script, style"):
            tag.decompose()
        text = content.get_text(separator="\n", strip=True)
        text = clean_content(text)
        # 过滤掉纯 UI 噪音行
        lines = [l for l in text.split("\n") if l.strip()
                 and not l.strip().startswith(("微信扫一扫", "赞赏", "喜欢作者", "其它金额",
                         "最低赞赏", "确定", "返回", "关闭", "更多", "名称已清空",
                         "赞", "分享", "在看", "写留言", "当前环境异常",
                         "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "."))]
        return "\n".join(lines)
    return ""


def extract_generic(html: str) -> str:
    """通用正文提取：移除脚本/样式/导航/页脚，取最长文本块。"""
    soup = BeautifulSoup(html, "html.parser")

    # 移除干扰标签
    for tag in soup(["script", "style", "nav", "footer", "header", "aside",
                     "noscript", "iframe", "form"]):
        tag.decompose()

    # 尝试常见内容容器
    for sel in ["article", "main", '[role="main"]', ".content", ".post", ".article",
                ".entry", "#content", "#article", ".markdown-body"]:
        content = soup.select_one(sel)
        if content:
            return clean_content(content.get_text(separator="\n", strip=True))

    # 最后 fallback：body 文本
    body = soup.find("body")
    if body:
        return clean_content(body.get_text(separator="\n", strip=True))

    return ""


def extract_content(url: str, html: str) -> str:
    """根据 URL 域名选择提取策略。"""
    domain = urlparse(url).netloc.lower()

    if "mp.weixin.qq.com" in domain:
        text = extract_wechat(html)
        if text:
            return text

    # 通用提取
    text = extract_generic(html)
    if not text:
        return ""

    # 截断过长内容（保留前 8000 字符，够大模型蒸馏用）
    if len(text) > 8000:
        text = text[:8000] + "\n\n... (内容过长，已截断)"

    return text


# ============================================================
# 卡片读写
# ============================================================

def extract_urls_from_card(text: str) -> list[str]:
    """从卡片底部提取 URL。"""
    # 匹配 Markdown 链接格式: [xxx](url)
    urls = re.findall(r"\[.+?\]\((https?://[^\s\)]+)\)", text)
    # 也匹配裸 URL
    urls += re.findall(r"(?<!\()https?://[^\s<>\"\']+", text)
    # 去重
    seen = set()
    unique = []
    for u in urls:
        u = u.rstrip(").,;")
        if u not in seen:
            seen.add(u)
            unique.append(u)
    return unique


def find_card_path(card_id: str) -> Path | None:
    """从 index.json 或 INBOX 定位卡片文件。"""
    if INDEX_PATH.exists():
        idx = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        entry = idx.get(card_id)
        if entry:
            p = Path(entry.get("abs_path", ""))
            if p.exists():
                return p

    # INBOX 直接查找
    p = ROOT / (card_id + ".md")
    if p.exists():
        return p

    # 尝试纯文件名
    for f in INBOX.glob("*.md"):
        rid = f"00_INBOX/_UNSORTED/{f.stem}"
        if rid == card_id:
            return f

    return None


def scrape_card(card_id: str) -> dict:
    """抓取指定卡片的所有 URL，将内容填入卡片。"""
    card_path = find_card_path(card_id)
    if not card_path:
        return {"ok": False, "error": f"card not found: {card_id}"}

    text = card_path.read_text(encoding="utf-8")
    urls = extract_urls_from_card(text)

    if not urls:
        return {"ok": False, "error": "卡片中没有 URL"}

    results = []
    all_content = []

    for url in urls[:3]:  # 最多抓 3 个链接
        print(f"  🌐 抓取: {url[:80]}...")
        html = fetch_url(url)
        if html:
            content = extract_content(url, html)
            if content:
                all_content.append(f"## 来源: {url}\n\n{content}")
                results.append({"url": url, "status": "ok", "length": len(content)})
            else:
                results.append({"url": url, "status": "empty"})
        else:
            results.append({"url": url, "status": "failed"})
        time.sleep(0.5)  # 礼貌间隔

    if not all_content:
        return {"ok": False, "error": "所有 URL 抓取失败", "details": results}

    # 构建新正文
    scraped_body = "\n\n---\n\n".join(all_content)

    # 替换卡片中的占位区域
    new_text = text
    placeholder = "### 📝 Core Architecture & Deep Substance Extractions\n\n(等待第四阶段大模型异步爬取与真加工)"
    replacement = f"### 📝 原文抓取内容\n\n{scraped_body}"

    if placeholder in new_text:
        new_text = new_text.replace(placeholder, replacement)
    else:
        # 在 frontmatter 后追加
        parts = new_text.split("---\n", 2)
        if len(parts) >= 3:
            new_text = parts[0] + "---\n" + parts[1] + "---\n\n" + replacement + "\n\n" + parts[2]
        else:
            new_text += f"\n\n{replacement}"

    # 追加抓取时间戳
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    new_text = new_text.rstrip() + f"\n\n> 🤖 网页内容抓取于 {ts}\n"

    card_path.write_text(new_text, encoding="utf-8")

    return {
        "ok": True,
        "card_id": card_id,
        "urls_processed": len(results),
        "urls_succeeded": sum(1 for r in results if r["status"] == "ok"),
        "total_length": sum(len(c) for c in all_content),
        "details": results,
    }


def scrape_all_inbox() -> dict:
    """批量抓取 INBOX 中所有待加工卡片。"""
    results = []
    if not INBOX.exists():
        return {"ok": True, "total": 0, "results": []}

    for f in sorted(INBOX.glob("*.md")):
        card_id = f"00_INBOX/_UNSORTED/{f.stem}"
        text = f.read_text(encoding="utf-8")

        # 跳过已抓取过的
        if "原文抓取内容" in text:
            continue

        urls = extract_urls_from_card(text)
        if not urls:
            continue

        print(f"\n📥 加工: {f.name}")
        result = scrape_card(card_id)
        results.append(result)

    return {"ok": True, "total": len(results), "results": results}


# ============================================================
# 主入口
# ============================================================
def main():
    if len(sys.argv) < 2:
        print("用法: python web_scraper.py <card_id>")
        print("      python web_scraper.py --all")
        sys.exit(1)

    arg = sys.argv[1]
    if arg == "--all":
        result = scrape_all_inbox()
    else:
        result = scrape_card(arg)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
