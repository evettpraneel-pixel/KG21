#!/usr/bin/env python3
"""
visual_search.py — 自然语言搜参考图
用法: python _tools/visual_search.py "暖色调食品参考图"
两层搜索:
  L1: 中文关键词映射 (色系/风格/场景) → 快速初筛
  L2: GLM-4V-Flash 语义重排序 (可选, --ai)
"""
import json, os, re, sys
from pathlib import Path

ROOT = Path(r"E:\10 second-brain")
INDEX = ROOT / "30_RESOURCES" / "scout" / "视觉素材索引.md"
SCOUT = ROOT / "30_RESOURCES" / "scout"

# === 关键词映射表 ===
COLOR_MAP = {
    "暖": ["橙红","勃艮第红","橙色","红紫","红色","棕","暖"],
    "暖色调": ["橙红","勃艮第红","橙色","红紫","红色"],
    "冷": ["蒂芙尼蓝","普鲁士蓝","克莱因蓝","蓝","紫","绿"],
    "冷色调": ["蒂芙尼蓝","普鲁士蓝","克莱因蓝","蓝","紫"],
    "红": ["橙红","勃艮第红","红紫","红色"],
    "蓝": ["蒂芙尼蓝","普鲁士蓝","克莱因蓝"],
    "绿": ["绿","马尔斯绿","稳重绿"],
    "紫": ["紫","红紫"],
    "橙": ["橙红","橙色"],
    "棕": ["棕","复古棕"],
    "金": ["橙红","红紫","金色","高贵"],
}
STYLE_MAP = {
    "高端": ["高贵","奢华","高端","高级","奢侈品","豪华"],
    "科技": ["科技","现代","普鲁士蓝","克莱因蓝","宇宙"],
    "传统": ["传统","喜庆","国潮","民族","节日"],
    "现代": ["现代","极简","现代主义","科技"],
    "复古": ["复古","棕色","深沉"],
    "清新": ["素雅","清爽","浪漫","蒂芙尼蓝","梦幻"],
    "食品": ["橙红","热烈","橙色","宴","食欲","暖"],
    "美妆": ["素雅","浪漫","奢华","珠宝"],
    "家居": ["棕","复古","稳","温馨"],
    "时尚": ["时尚","现代","潮流"],
}
SCENE_MAP = {
    "包装": ["包装","设计","品牌"],
    "封面": ["包装","设计","品牌","宣传"],
    "节日": ["节日","庆典","喜庆","传统"],
    "珠宝": ["珠宝","高贵","奢华"],
}

def parse_index():
    """解析索引卡，提取每张图的描述"""
    if not INDEX.exists():
        return []
    text = INDEX.read_text(encoding="utf-8")
    items = []
    # 匹配表格行: | 01 | filename | 主色 | 风格 | 场景 |
    for line in text.split("\n"):
        m = re.match(r"\|\s*(\d+)\s*\|\s*(\S+\.(?:jpg|png))\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|", line)
        if m:
            items.append({
                "num": int(m.group(1)),
                "file": m.group(2).strip(),
                "color": m.group(3).strip(),
                "style": m.group(4).strip(),
                "scene": m.group(5).strip(),
                "path": str(SCOUT / "palette_colors" / m.group(2).strip()),
            })
    return items

def keyword_match(query, items):
    """L1: 关键词匹配打分"""
    scores = {}
    for kw_map in [COLOR_MAP, STYLE_MAP, SCENE_MAP]:
        for kw, targets in kw_map.items():
            if kw in query:
                for item in items:
                    desc = item["color"] + item["style"] + item["scene"]
                    for t in targets:
                        if t in desc:
                            scores[item["num"]] = scores.get(item["num"], 0) + 1
    # 也直接搜原始文本
    for item in items:
        desc = item["color"] + item["style"] + item["scene"]
        for word in query.replace("色调","").replace("风格","").replace("参考图","").split():
            if word in desc:
                scores[item["num"]] = scores.get(item["num"], 0) + 0.5
    return scores

def ai_rerank(query, candidates, top_n=5):
    """L2: GLM-4V 语义重排序"""
    try:
        import urllib.request
        key = os.environ.get("GLM_API_KEY", "")
        if not key:
            # fallback: read from .env
            env_p = ROOT.parent.parent / "hermes-agent" / "hermes-data" / ".env"
            if env_p.exists():
                for line in open(env_p, encoding="utf-8").readlines():
                    if line.startswith("GLM_API_KEY" + chr(61)):
                        if not line.startswith("# GLM_API_KEY"):
                            key = line.strip().split(chr(61))[1].strip()
                            break
        if not key:
            return candidates[:top_n]

        # 构建 prompt
        lines = []
        for i, c in enumerate(candidates[:10]):
            lines.append(f"{i+1}. {c['file']}: {c['color']} | {c['style']} | {c['scene']}")
        prompt = f"用户搜索：「{query}」\n候选图：\n" + "\n".join(lines) + "\n选出最匹配的{top_n}张，只输出编号（逗号分隔，如 3,7,1）"

        data = json.dumps({
            "model": "glm-4-flash",
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 30,
            "temperature": 0.1
        }).encode()

        req = urllib.request.Request(
            "https://open.bigmodel.cn/api/paas/v4/chat/completions",
            data=data,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        )
        r = urllib.request.urlopen(req, timeout=15)
        result = json.loads(r.read())["choices"][0]["message"]["content"].strip()
        nums = [int(x.strip()) for x in re.findall(r"\d+", result)[:top_n]]
        return [c for c in candidates if (candidates.index(c) + 1) in nums] or candidates[:top_n]
    except Exception as e:
        print(f"  ⚠️ AI重排序失败: {e}，使用关键词结果")
        return candidates[:top_n]

def search(query, use_ai=False):
    items = parse_index()
    if not items:
        print("索引卡为空")
        return

    scores = keyword_match(query, items)
    if not scores:
        print(f"❌ 没找到匹配「{query}」的参考图")
        print("   试试: 暖色调 / 冷色调 / 高端 / 科技 / 食品 / 美妆 / 包装")
        return

    # 按分数排序
    ranked = sorted(items, key=lambda x: scores.get(x["num"], 0), reverse=True)
    ranked = [r for r in ranked if scores.get(r["num"], 0) > 0]

    if use_ai and len(ranked) > 3:
        ranked = ai_rerank(query, ranked)

    # 输出
    print(f"\n🔍 「{query}」— {len(ranked)} 张匹配:\n")
    for i, item in enumerate(ranked[:8]):
        bar = "█" * int(scores.get(item["num"], 0.5) * 2)
        print(f"  {i+1}. {item['file']}")
        print(f"     {item['color']} | {item['style']} | {item['scene']}  [{bar}]")
        print(f"     {item['path']}\n")

    if len(ranked) > 8:
        print(f"  ... 还有 {len(ranked)-8} 张，加 --ai 精准排序")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python visual_search.py <搜索词> [--ai]")
        print("示例: python visual_search.py 暖色调")
        print("      python visual_search.py 冷色调科技感 --ai")
        sys.exit(1)

    query = " ".join(sys.argv[1:]).replace(" --ai", "").replace("--ai", "")
    use_ai = "--ai" in " ".join(sys.argv)
    search(query.strip(), use_ai)
