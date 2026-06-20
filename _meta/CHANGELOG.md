# CHANGELOG — 操作流水账

> 每次操作完追加一行。格式：`YYYY-MM-DD HH:MM — 操作描述`

---

2025-06-18 — 🏗️ Second Brain 骨架初始化完成
2026-06-18 15:39 — 🚫 拒绝：10_KNOWLEDGE\bad-source-test.md — source='INVALID_SOURCE' 不在受控词表内
2026-06-18 16:25 — 🚫 拒绝：10_KNOWLEDGE\直播间逼单话术SOP.md — source='Internal' 不在受控词表内
2026-06-19 00:58 — 🚫 拒绝：20_SKILLS\Short-Video-封面设计SOP.md — source='internal' 不在受控词表内
2026-06-19 00:58 — 🚫 拒绝：30_RESOURCES\scout\STYLE-GUIDE.md — source='internal' 不在受控词表内
2026-06-19 22:28 — ⚠️  跳过：30_RESOURCES\scout\生图Prompt模板库.md — 缺少 Frontmatter
2026-06-19 — 📦 v1.0→v1.1 知识结构增强
  - 快照归档至 40_OUTPUTS/归档/_system/v1.0-snapshot-20260619/
  - 14 张卡 frontmatter 新增 confidence 字段 (high=5, medium=7, low=2)
  - 14 张卡尾部关联格式统一为 [[wikilinks]]
  - kb_reindex.py: entry_fm 新增 confidence 字段
  - kb_reindex.py: 新增 --lint 模式（断链/孤页/过期/标签/缺confidence）
