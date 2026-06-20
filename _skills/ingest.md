# Ingest — 摄入分诊 SOP

## 触发条件
INBOX 中有新的原始材料（飞书消息、截图、笔记等），需要进行分诊。

## 分诊三步走

### Step 1：读材料
- 读取 INBOX/_UNSORTED/ 中的新文件
- 理解其核心内容

### Step 2：查重
- 检查 `_meta/ingested.json`，确认是否已处理过相同内容
- 检查 `_registry/tags.json` 的 items，确认是否已有同主题/同链接的知识
- 如果重复 → 跳过，在 `ingested.json` 记原因，指向已有条目

### Step 3：三选一分类

| 判断 | 操作 |
|------|------|
| 有价值，可加工为知识 | 留在 INBOX，等待 build-wiki 加工 |
| 零散素材（图片/截图/参考） | 移至 `30_RESOURCES/scout/` |
| 噪声/无价值 | 跳过，在 `ingested.json` 记原因 |

## 输出
- 更新 `_meta/ingested.json`（记录本次摄入结果）
- 追加 `_meta/CHANGELOG.md` 一行

## ⚠️ 注意事项
- 遵守「单一指向原则」：不切分材料
- 停留在 reviewing 状态，等老板批判
- 标签只能从 `_registry/tags.json` 的 facets 中选取
