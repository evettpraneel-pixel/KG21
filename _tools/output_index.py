#!/usr/bin/env python3
"""
output_index.py — 维护 40_OUTPUTS/INDEX.md
每次生成设计规范后运行，自动：
  - 扫描所有 .md 产出
  - 同名产品只保留最新版 → 旧版移 归档/
  - 更新 INDEX.md 预览表
"""
import os, re
from pathlib import Path
from datetime import datetime

ROOT = Path(r"E:\10 second-brain")
OUTPUTS = ROOT / "40_OUTPUTS"
ARCHIVE = OUTPUTS / "归档"
INDEX = OUTPUTS / "INDEX.md"

def parse_spec(filepath):
    """解析设计规范文件，提取关键字段"""
    text = filepath.read_text(encoding="utf-8")
    # 产品名
    m = re.search(r"#\s*(.+?)\s*[·•]\s*(.+?)\s*[·•]\s*设计规范", text)
    if m:
        product = m.group(1).strip()
        platform = m.group(2).strip()
    else:
        # fallback: try filename
        name = filepath.stem
        parts = name.replace("_抖音封面_", "|抖音|").replace("_设计规范", "").split("|")
        product = parts[0] if parts else name
        platform = parts[1] if len(parts) > 1 else "?"

    # 主色
    m = re.search(r"主色.*?#([A-Fa-f0-9]{6})", text)
    color = f"#{m.group(1)}" if m else "?"

    # 日期
    mtime = datetime.fromtimestamp(filepath.stat().st_mtime)
    date = mtime.strftime("%m-%d")

    # 版本号
    m = re.search(r"v(\d+)", filepath.stem)
    version = int(m.group(1)) if m else 1

    return {
        "path": filepath,
        "product": product,
        "platform": platform,
        "color": color,
        "date": date,
        "version": version
    }

def deduplicate(specs):
    """同名产品只留最新版，旧版移归档"""
    # 按产品分组，取最高版本
    latest = {}
    for s in specs:
        key = s["product"]
        if key not in latest or s["version"] > latest[key]["version"]:
            if key in latest:
                # 移旧版到归档
                old = latest[key]
                dest = ARCHIVE / f"{key}_v{old['version']}.md"
                old["path"].rename(dest)
            latest[key] = s

    return list(latest.values())

def rebuild_index(specs):
    """重建 INDEX.md"""
    # 扫描归档
    archived = []
    if ARCHIVE.exists():
        for f in sorted(ARCHIVE.glob("*.md")):
            m = re.search(r"(.+?)_v(\d+)", f.stem)
            if m:
                archived.append((m.group(1), m.group(2)))

    lines = [
        "# 产出看板",
        "",
        "> 自动维护 · 每个产品只保留最新版 · 旧版在 `归档/`",
        "",
        "| 产品 | 平台 | 主色 | 日期 | 版本 |",
        "|------|------|------|------|:--:|",
    ]

    for s in sorted(specs, key=lambda x: x["date"], reverse=True):
        color_block = f"██ {s['color']}" if s["color"] != "?" else "—"
        lines.append(f"| {s['product']} | {s['platform']} | {color_block} | {s['date']} | v{s['version']} 当前 |")

    # 归档行
    if archived:
        lines.append("")
        # group by product
        from collections import defaultdict
        groups = defaultdict(list)
        for prod, ver in archived:
            groups[prod].append(ver)
        for prod, vers in groups.items():
            links = " ".join(f"[v{v}](归档/{prod}_v{v}.md)" for v in sorted(vers, key=int))
            lines.append(f"| ~~{prod}~~ | — | — | — | {links} |")

    lines += [
        "",
        "---",
        "",
        "## 统计",
        "",
        f"| 指标 | 数量 |",
        f"|------|:--:|",
        f"| 活跃产品 | {len(specs)} |",
        f"| 归档旧版 | {len(archived)} |",
        f"| 涉及平台 | {len(set(s['platform'] for s in specs))} |",
    ]

    INDEX.write_text("\n".join(lines) + "\n", encoding="utf-8")

def main():
    specs = []
    for f in sorted(OUTPUTS.glob("*.md")):
        if f.name == "INDEX.md":
            continue
        specs.append(parse_spec(f))

    if not specs:
        print("📭 40_OUTPUTS/ 无产出")
        return

    specs = deduplicate(specs)
    rebuild_index(specs)

    # 列出当前
    print(f"📦 产出看板已刷新 — {len(specs)} 个活跃产品")
    for s in specs:
        print(f"   {s['product']:10s} | {s['platform']:4s} | {s['color']:7s} | v{s['version']}")

if __name__ == "__main__":
    main()
