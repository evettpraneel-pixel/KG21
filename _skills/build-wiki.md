# Build-Wiki — INBOX→知识文章加工 SOP

## 触发条件
INBOX 中有材料已通过 ingest 分诊，标记为「有价值待加工」。

## 加工流程

### Step 1：准备
- 读取 INBOX 中的原始材料
- 查阅 `_registry/tags.json` 获取受控词表

### Step 2：蒸馏
- 提取核心观点、方法论、可复用框架
- 用自己的话重写，不照搬原文
- 保持「一输入 = 一卡片」：不切分

### Step 3：打标（frontmatter）
在 `10_KNOWLEDGE/` 下创建新 .md 文件，写入 frontmatter：

```yaml
---
title: 文章标题
type: knowledge
form: article          # 从受控词表选
domain: live-selling    # 从受控词表选
source: feishu          # 从受控词表选
status: reviewing       # 铁律：一律停在 reviewing
suggestion: 建议将本文归入直播话术库，作为逼单环节的标准模板
suggestion-action: ship  # ship / reject / merge
created: 2025-06-18
---
```

### Step 4：登记
- 在 `10_KNOWLEDGE/INDEX.md` 对应 domain 下添加条目
- 条目格式：`- [title](path) — 一句话摘要 · status`

### Step 5：刷新索引
- 运行 `python _tools/kb_reindex.py`
- 验证 `_registry/tags.json` 的 items 已更新

### Step 6：记账
- 更新 `_meta/ingested.json`（标记已加工）
- 追加 `_meta/CHANGELOG.md` 一行

## suggestion-action 三档说明

| 值 | 含义 | 后续 |
|----|------|------|
| `ship` | 建议通过，直接入库 | 老板审批后 → shipped |
| `reject` | 建议淘汰 | 老板审批后 → rejected |
| `merge` | 建议合并到已有条目 | 须注明目标条目路径 |

## ⚠️ 注意事项
- 加工产物 status 必须 = `reviewing`
- 标签只能从 `_registry/tags.json` 的 facets 中选
- 绝不修改这些规则本身
