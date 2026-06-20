#!/usr/bin/env python3
"""
kb_reindex.py — 大脑核心重索引引擎

扫描 00_INBOX/_UNSORTED/、10_KNOWLEDGE/、20_SKILLS/ 下所有 .md 文件，
解析 YAML Frontmatter，校验受控词表，输出四个 JSON 大账本到 _registry/。

用法：
    python _tools/kb_reindex.py

依赖：Python 3 标准库（json, os, re），零外部依赖。
"""

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path


# ============================================================
# 绝对路径基准（铁律：不允许动态探测，死死锁定）
# ============================================================
ROOT = Path(r"E:\10 second-brain")
REGISTRY = ROOT / "_registry"
META = ROOT / "_meta"

# ============================================================
# 受控词表（Facets 白名单）
# ============================================================
VALID_TYPES = {"knowledge", "skill", "resource"}
VALID_STATUSES = {"scouted", "reviewing", "approved", "shipped", "rejected"}
VALID_SOURCES = {"WeChat", "Douyin", "Web", "Feishu", "GitHub", "Image", "Text", "Internal"}

# domain 白名单从 domains_kv.txt 动态加载，这里先声明
VALID_DOMAINS: set[str] = set()


def load_domain_kv() -> dict[str, str]:
    """读取 domains_kv.txt，返回 {英文key: 中文名} 对照字典，同时填充 VALID_DOMAINS。"""
    kv_path = REGISTRY / "domains_kv.txt"
    mapping: dict[str, str] = {}
    if not kv_path.exists():
        print(f"⚠️  警告：{kv_path} 不存在，domain 校验将放行所有值", file=sys.stderr)
        return mapping

    for line in kv_path.read_text(encoding="utf-8").strip().split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([\w\-]+)\s*:\s*(.+)$", line)
        if m:
            key = m.group(1).strip()
            val = m.group(2).strip()
            mapping[key] = val
            VALID_DOMAINS.add(key)

    return mapping


DOMAIN_KV: dict[str, str] = {}  # 运行时加载


# ============================================================
# Frontmatter 解析器（鲁棒正则，容错空格和手误）
# ============================================================

def parse_frontmatter(text: str) -> dict | None:
    """
    解析 YAML frontmatter（--- 包围区域）。
    容错：冒号前后可缺空格、值前后可有多余空格。
    返回 dict，如果文件无有效 frontmatter 返回 None。
    """
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return None

    # 找闭合的 ---
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return None

    fm: dict = {}
    for line in lines[1:end]:
        # 容错匹配：允许 key 前后有空格、冒号前后缺/多空格
        m = re.match(r"^\s*([A-Za-z_][\w\-]*)\s*:\s*(.*?)\s*$", line)
        if not m:
            continue  # 跳过无法解析的行（不崩溃）
        key = m.group(1)
        value = m.group(2).strip()
        # 去掉首尾引号
        if len(value) >= 2:
            if (value[0] == '"' and value[-1] == '"') or \
               (value[0] == "'" and value[-1] == "'"):
                value = value[1:-1]
        fm[key] = value

    return fm if fm else None


def extract_body_fields(text: str, fm: dict | None) -> tuple[str, str]:
    """提取正文首个一级标题（title）和首个引言行（summary）。"""
    title, summary = "", ""
    lines = text.split("\n")
    start = 0
    if fm is not None:
        for i, line in enumerate(lines):
            if i > 0 and line.strip() == "---":
                start = i + 1
                if start < len(lines) and lines[start].strip() == "---":
                    start += 1
                break

    in_code = False
    for i in range(start, len(lines)):
        line = lines[i]
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if not title:
            m = re.match(r"^#\s+(.+)", line)
            if m:
                title = m.group(1).strip()
        if not summary:
            m = re.match(r"^>\s*(.+)", line)
            if m:
                summary = m.group(1).strip()
        if title and summary:
            break

    if not title and fm:
        title = fm.get("title", "")
    if not summary and fm:
        summary = fm.get("summary", fm.get("suggestion", ""))

    return title, summary


# ============================================================
# 字段校验
# ============================================================

def validate_fm_fields(fm: dict, file_path: str) -> list[str]:
    """校验 frontmatter 字段值是否在受控词表内。返回错误列表。"""
    errors = []

    typ = fm.get("type", "")
    if typ and typ not in VALID_TYPES:
        errors.append(f"type='{typ}' 不在 {VALID_TYPES} 内")

    status = fm.get("status", "")
    if status and status not in VALID_STATUSES:
        errors.append(f"status='{status}' 不在 {VALID_STATUSES} 内")

    source = fm.get("source", "")
    if source and source not in VALID_SOURCES:
        errors.append(f"source='{source}' 不在 {VALID_SOURCES} 内")

    domain = fm.get("domain", "")
    if domain and VALID_DOMAINS and domain not in VALID_DOMAINS:
        errors.append(f"domain='{domain}' 不在 {sorted(VALID_DOMAINS)} 内")

    return errors


# ============================================================
# 核心扫描
# ============================================================

def compute_id(rel_path: str) -> str:
    """从相对路径计算唯一 ID：去 .md 扩展名，\ → /。"""
    if rel_path.endswith(".md"):
        rel_path = rel_path[:-3]
    return rel_path.replace("\\", "/")


def scan_directory(rel_dir: str) -> list[dict]:
    """扫描一个子目录下所有 .md 文件，返回已加工的条目列表。"""
    target = ROOT / rel_dir
    if not target.exists():
        return []

    items = []
    for md_file in sorted(target.rglob("*.md")):
        # 跳过索引文件
        if md_file.name == "INDEX.md":
            continue

        rel_path = str(md_file.resolve().relative_to(ROOT.resolve()))
        file_id = compute_id(rel_path)

        try:
            text = md_file.read_text(encoding="utf-8")
        except Exception as e:
            log_changelog(f"⚠️  无法读取 {rel_path}：{e}")
            continue

        fm = parse_frontmatter(text)

        # 无 frontmatter 的 INBOX 原料：给予最小字段，不拒绝
        if fm is None:
            if rel_dir.startswith("00_INBOX"):
                title, summary = extract_body_fields(text, None)
                items.append({
                    "id": file_id,
                    "abs_path": str(md_file.resolve()),
                    "mtime": os.path.getmtime(str(md_file)),
                    "frontmatter": {
                        "type": "knowledge",
                        "status": "scouted",
                        "source": "",
                        "domain": "",
                        "title": title or md_file.stem,
                        "summary": summary,
                        "note": "INBOX 原料，待加工打标"
                    }
                })
            else:
                log_changelog(f"⚠️  跳过：{rel_path} — 缺少 Frontmatter")
            continue

        # 校验字段
        errors = validate_fm_fields(fm, rel_path)
        if errors:
            log_changelog(f"🚫 拒绝：{rel_path} — {'; '.join(errors)}")
            continue

        # 提取标题摘要
        title, summary = extract_body_fields(text, fm)

        # 组装 frontmatter 完整字典
        entry_fm = {
            "type": fm.get("type", "knowledge"),
            "status": fm.get("status", "scouted"),
            "source": fm.get("source", ""),
            "domain": fm.get("domain", ""),
            "title": title or fm.get("title", md_file.stem),
            "summary": summary or fm.get("summary", ""),
            "form": fm.get("form", ""),
            "suggestion": fm.get("suggestion", ""),
            "suggestion_action": fm.get("suggestion-action", ""),
            "rejected_reason": fm.get("rejected-reason", ""),
            "actionable_tip": fm.get("actionable_tip", ""),
            "confidence": fm.get("confidence", ""),
            "created": fm.get("created", ""),
        }

        items.append({
            "id": file_id,
            "abs_path": str(md_file.resolve()),
            "mtime": os.path.getmtime(str(md_file)),
            "frontmatter": entry_fm,
        })

    return items


# ============================================================
# 日志记账
# ============================================================

def log_changelog(msg: str):
    """追加一行到 _meta/CHANGELOG.md。"""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    line = f"{ts} — {msg}\n"
    clog = META / "CHANGELOG.md"
    if clog.exists():
        content = clog.read_text(encoding="utf-8")
    else:
        content = "# CHANGELOG\n\n"
    clog.write_text(content + line, encoding="utf-8")


# ============================================================
# 持久化输出（四个大账本）
# ============================================================

def write_index_json(items: list[dict]):
    """index.json：以 id 为 key 的全量索引。"""
    index: dict = {}
    for item in items:
        index[item["id"]] = {
            "abs_path": item["abs_path"],
            "mtime": item["mtime"],
            "frontmatter": item["frontmatter"],
        }
    (REGISTRY / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")


def write_tags_json(items: list[dict]):
    """tags.json：按 domain 分组，每组存文件 id 集合。顶层保留 _facets 受控词表。"""
    tags: dict = {
        "_facets": {
            "type": sorted(VALID_TYPES),
            "status": sorted(VALID_STATUSES),
            "source": sorted(VALID_SOURCES),
            "domain": sorted(VALID_DOMAINS),
        }
    }
    for item in items:
        domain = item["frontmatter"].get("domain", "")
        if domain:
            tags.setdefault(domain, []).append(item["id"])

    (REGISTRY / "tags.json").write_text(
        json.dumps(tags, ensure_ascii=False, indent=2), encoding="utf-8")


def write_sources_json(items: list[dict]):
    """sources.json：按 source 分组，存计数和 id 表。"""
    sources: dict = {}
    for item in items:
        src = item["frontmatter"].get("source", "Unknown")
        if src not in sources:
            sources[src] = {"count": 0, "ids": []}
        sources[src]["count"] += 1
        sources[src]["ids"].append(item["id"])

    (REGISTRY / "sources.json").write_text(
        json.dumps(sources, ensure_ascii=False, indent=2), encoding="utf-8")


def write_oplog_json():
    """oplog.json：保持空结构，由后续控制流读写。"""
    oplog_path = REGISTRY / "oplog.json"
    if not oplog_path.exists():
        oplog_path.write_text(
            json.dumps({"_max_entries": 200, "entries": []},
                       ensure_ascii=False, indent=2),
            encoding="utf-8")


# ============================================================
# 主入口
# ============================================================

def main():
    global DOMAIN_KV

    # 1. 加载中英对照词表
    DOMAIN_KV = load_domain_kv()
    print(f"📖 已加载 {len(DOMAIN_KV)} 个 domain 中英映射")

    # 2. 扫描三个目录
    all_items = []
    for scan_dir in ["00_INBOX/_UNSORTED", "10_KNOWLEDGE", "20_SKILLS", "30_RESOURCES/scout"]:
        items = scan_directory(scan_dir)
        all_items.extend(items)
        print(f"🔍 {scan_dir}/ — {len(items)} 条")

    # 3. 输出四个大账本
    REGISTRY.mkdir(parents=True, exist_ok=True)
    META.mkdir(parents=True, exist_ok=True)

    write_index_json(all_items)
    write_tags_json(all_items)
    write_sources_json(all_items)
    write_oplog_json()

    print(f"✅ 大脑核心重索引引擎对齐完毕，已捕获数据资产共计 {len(all_items)} 条。")

    # 4. 飞轮检查：domain 卡片数达标 → 触发模板沉淀
    from collections import Counter
    domain_count = Counter()
    for item in all_items:
        fm = item["frontmatter"]
        if fm.get("status") == "shipped" and fm.get("domain"):
            domain_count[fm["domain"]] += 1

    THRESHOLD = 3
    ripe = {}
    all_ripe = {}
    for d, c in domain_count.items():
        level = c // THRESHOLD
        if level >= 1:
            ripe[d] = c
            all_ripe[d] = {"count": c, "level": level, "next": (level + 1) * THRESHOLD}
    
    # 显示进度
    for d, c in sorted(domain_count.items(), key=lambda x: -x[1]):
        level = c // THRESHOLD
        cn = DOMAIN_KV.get(d, d)
        bar = '█' * min(c, 10) + '░' * max(0, 10 - min(c, 10))
        tag = f" → v{level} 已触发" if level >= 1 else f" ({c}/{THRESHOLD} to v1)"
        print(f"  {d:20s} [{bar}] {c}{tag}")

    flywheel_path = REGISTRY / "flywheel.json"
    flywheel_path.write_text(json.dumps(
        {"threshold": THRESHOLD, "ripe": all_ripe, "all_counts": dict(domain_count)},
        ensure_ascii=False, indent=2), encoding="utf-8")

    if ripe:
        print(f"\n🔄 飞轮触发：{len(ripe)} 个 domain 可迭代——")
        for d, c in ripe.items():
            cn = DOMAIN_KV.get(d, d)
            level = c // THRESHOLD
            print(f"   {d} ({cn}) v{level} ← {c} 张 shipped，可蒸馏升级")

    # 5. 自动刷新 INDEX.md
    update_index_md(all_items, domain_count, THRESHOLD)

def update_index_md(all_items: list[dict], domain_count: dict, threshold: int):
    """自动更新 INDEX.md 的数据面板和卡片列表。"""
    idx_path = ROOT / "10_KNOWLEDGE" / "INDEX.md"
    if not idx_path.exists():
        return

    # 分类统计
    knowledge_cards = []
    ops_cards = []
    visual_cards = []
    product_cards = []
    reviewing_count = 0

    for item in all_items:
        fm = item["frontmatter"]
        t = fm.get("type", "")
        title = fm.get("title", "")[:50]
        domain = fm.get("domain", "")
        status = fm.get("status", "")
        rid = item["id"]
        rel_path = rid + ".md" if ".md" not in rid else rid
        abs_path = item.get("abs_path", rel_path)

        if status == "reviewing":
            reviewing_count += 1

        entry = f"| [{title}]({rel_path}) | {domain} | {'✅' if status=='shipped' else '🔍 待审'} |"

        if t == "skill" or "SOP" in title or "话术" in title or "黄金法则" in title:
            ops_cards.append(entry)
        elif t == "resource" or "配色" in title or "海报" in title or "排版" in title or "Style" in title or "撕纸" in title or "摄影" in title or "VI" in title:
            visual_cards.append(entry)
            if status == "shipped":
                continue
        else:
            knowledge_cards.append(entry)

    # 构建飞轮行
    fw_lines = []
    for d, c in sorted(domain_count.items(), key=lambda x: -x[1]):
        level = c // threshold
        cn = DOMAIN_KV.get(d, d)
        if level >= 1:
            fw_lines.append(f"| {cn} | v{level} · {c}/{threshold*(level+1)} → v{level+1} |")
        else:
            fw_lines.append(f"| {cn} | {c}/{threshold} → v1 |")

    if not fw_lines:
        fw_lines.append("| 暂无 shipped 卡片 | — |")

    # 生成新内容
    new_content = f"""# 📚 个人知识库 · 导航索引

> 按四个产出方向组织。此文件由 kb_reindex.py 自动维护。

---

## 🧠 知识类 — Agent 知识 + 个人方法论

| 标题 | Domain | 状态 |
|------|--------|------|
{chr(10).join(knowledge_cards) if knowledge_cards else '| ⌛ 暂无 | — | — |'}

> 知识类存放提炼后的方法论、思考总结、AI 应用笔记。

---

## ⚙️ 操作类 — SOP 工作流

| 标题 | Domain | 状态 |
|------|--------|------|
{chr(10).join(ops_cards) if ops_cards else '| ⌛ 暂无 | — | — |'}

> 操作类是可直接执行的工作流。

---

## 🎨 视觉类 — Style 方案 + 素材

| 标题 | Domain | 状态 |
|------|--------|------|
{chr(10).join(visual_cards) if visual_cards else '| ⌛ 暂无 | — | — |'}

> 视觉类包含配色、构图、排版、字体等设计规范。

---

## 📦 产品类 — 选品灵感 + 迭代记录

| 标题 | Domain | 状态 |
|------|--------|------|
{chr(10).join(product_cards) if product_cards else '| ⌛ 暂无 | — | — |'}

> 产品类存放选品笔记、爆品特征分析、竞品观察。

---

## 📊 数据面板

| 统计项 | 数值 |
|--------|------|
| 知识类 | {len(knowledge_cards)} |
| 操作类 | {len(ops_cards)} |
| 视觉类 | {len(visual_cards)} |
| 产品类 | {len(product_cards)} |
| **总计** | **{len(all_items)}** |
| 待审核 | {reviewing_count} |
| 飞轮状态 | |
{chr(10).join(fw_lines)}

---

*自动更新于 {datetime.now().strftime('%Y-%m-%d %H:%M')}*
"""
    idx_path.write_text(new_content, encoding="utf-8")
    print(f"📋 INDEX.md 已自动刷新")


def lint_mode(all_items: list[dict]):
    """质量审计模式。检测孤页/断链/过期/标签违规/缺confidence。"""
    import sys as _sys
    errors = []

    # 1. 扫描所有 wikilinks + 构建入链映射
    inbound = {}  # target_id -> [source_ids]
    all_wikilinks = set()
    for item in all_items:
        abs_path = item["abs_path"]
        src_id = item["id"]
        try:
            text = open(abs_path, encoding="utf-8").read()
        except Exception:
            continue
        # 提取所有 [[...]] wikilinks
        for m in re.finditer(r"\[\[([^\]]+)\]\]", text):
            target_raw = m.group(1).strip()
            # Try matching known card IDs
            matched = None
            for candidate in all_items:
                cid = candidate["id"]
                # Match by id, filename, or title
                if target_raw == cid or target_raw == cid + ".md" or cid.endswith(target_raw):
                    matched = cid
                    break
                # Match by title
                if candidate["frontmatter"].get("title", "") == target_raw:
                    matched = cid
                    break
            if matched:
                all_wikilinks.add(matched)
                inbound.setdefault(matched, []).append(src_id)
            else:
                errors.append(f"🔗 断链: {src_id} → [[{target_raw}]] (目标不存在)")

    # 2. 孤页检测
    for item in all_items:
        cid = item["id"]
        if cid not in inbound and cid in all_wikilinks:
            pass  # has outbound links, not an orphan
        elif cid not in inbound and cid not in all_wikilinks:
            errors.append(f"🕸️ 孤页: {cid} (无入链也无出链)")

    # 3. 缺 confidence 字段
    for item in all_items:
        fm = item["frontmatter"]
        if not fm.get("confidence"):
            errors.append(f"❓ 缺confidence: {item['id']} ({fm.get('title','?')})")

    # 4. 标签不在 taxonomy
    for item in all_items:
        fm = item["frontmatter"]
        domain = fm.get("domain", "")
        if domain and VALID_DOMAINS and domain not in VALID_DOMAINS:
            errors.append(f"🏷️ 非法domain: {item['id']} domain='{domain}' 不在 {sorted(VALID_DOMAINS)}")

    # 5. 过期检测 (updated > 90 days ago, simplified: mtime > 90 days)
    now = __import__("time").time()
    ninety_days = 90 * 86400
    for item in all_items:
        mtime = item.get("mtime", 0)
        if now - mtime > ninety_days:
            days = int((now - mtime) / 86400)
            errors.append(f"⏰ 过期: {item['id']} ({days}d未更新)")

    # Report
    print(f"\n🔍 Lint 审计完成 — {len(errors)} 个问题\n", file=_sys.stderr)
    if errors:
        for e in sorted(errors):
            print(f"  {e}", file=_sys.stderr)
    else:
        print("  ✅ 零问题", file=_sys.stderr)

    return errors


if __name__ == "__main__":
    if "--lint" in sys.argv:
        # Lint mode: scan and report only
        global_valid_domains = load_domain_kv()  # populates VALID_DOMAINS
        all_items = []
        for scan_dir in ["00_INBOX/_UNSORTED", "10_KNOWLEDGE", "20_SKILLS", "30_RESOURCES/scout"]:
            all_items.extend(scan_directory(scan_dir))
        lint_mode(all_items)
    else:
        main()
