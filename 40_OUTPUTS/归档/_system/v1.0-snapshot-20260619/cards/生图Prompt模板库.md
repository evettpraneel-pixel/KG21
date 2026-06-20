# AI 生图 Prompt 模板库

> 按平台/场景分类。**Gemini（香蕉2）原生格式**：语义负面 + 自然语言比例 + 无需 --ar/--no 语法

---

## Gemini vs Stable Diffusion 关键区别

| 语法 | Stable Diffusion/MJ | Gemini/Nano Banana |
|------|-------------------|-------------------|
| 宽高比 | `--ar 9:16` | 自然语言「portrait orientation vertical 9:16」 |
| 负面词 | `--no xxx, yyy` | **语义负面**：描述你想要的，不描述不想要的 |
| 图生图 | img2img 模式+权重滑块 | 图片+文字一起发给模型（原生多模态） |
| 参考图权重 | 0~1 滑块 | 不需要，Gemini 自动理解 |
| 质量词 | `8k, masterpiece` | 官方推荐：`high-resolution, studio-lit, commercial photography quality` |

---

## 通用质量增强词（所有 Prompt 默认追加）

```
commercial photography, 8k resolution, soft natural lighting,
shallow depth of field, sharp focus on product,
professional color grading, product photography --ar 9:16
```

## 通用负向词（所有 Prompt 默认追加）

```
--no text, watermark, logo, signature, low quality, blurry,
distorted, deformed, bad anatomy, extra fingers, messy composition,
cluttered background, dark, oversaturated, cartoon, illustration
```

---

## 一、食品类 Prompt 模板

### 撕纸艺术 + 食品

**正向骨架：**
```
[产品名], close-up food photography, showing crispy/crunchy texture,
[产品特征描述], warm color palette [主色] and [辅色],
torn kraft paper border with irregular organic edges as frame,
natural window side lighting from 45 degree angle,
appetizing, mouth-watering, premium snack photography,
shallow depth of field with bokeh background,
product centered, 60% of frame, top 25% clean space for text
```

**负向：**
```
--no plastic packaging, artificial colors, messy crumbs,
flat lighting, harsh shadows, text overlay, bland composition,
cold tones, sterile white background
```

### 原料结合 + 食品

**正向骨架：**
```
[产品名] surrounded by raw ingredients [原料名],
product at center, raw ingredients cascading around in circular pattern,
warm tone [主色], rustic wooden surface or marble,
side-backlighting, golden hour feel,
soft shadows, organic arrangement,
commercial food photography, editorial style
```

---

## 二、美妆类 Prompt 模板

### 极简高端

**正向骨架：**
```
[产品名], luxury beauty product photography,
minimalist composition, product centered on [背景材质] surface,
elegant [主色] background with soft gradient,
single key light from top-left, subtle reflection on surface,
clean, sophisticated, high-end cosmetic advertising style,
lots of negative space for text
```

**负向：**
```
--no cluttered, busy, multiple products, colorful,
messy background, harsh lighting, cheap looking, plastic feel
```

---

## 三、3C/科技类 Prompt 模板

### 冷调科技感

**正向骨架：**
```
[产品名], tech product photography,
[主色] dark background with subtle rim lighting on product edges,
cool tone, sleek, futuristic,
studio lighting with softbox, product floating or on dark reflective surface,
minimal, clean, professional,
sharp details on texture and edges
```

---

## 四、服饰类 Prompt 模板

### 极简留白

**正向骨架：**
```
[产品名], fashion product photography, flat lay or ghost mannequin,
[主色] muted background, soft diffused lighting,
focus on fabric texture and drape,
minimalist, editorial fashion style,
clean composition with breathing room for text
```

---

## 五、促销/活动类 Prompt 模板

### 色彩冲击

**正向骨架：**
```
[产品名], bold promotional product shot,
vibrant [主色] background with dynamic lighting,
product at dramatic angle, energetic composition,
pop art influence, eye-catching, high contrast,
strong visual impact for social media advertising
```

---

## 六、场景化 Prompt 模板

### 日用/家居

**正向骨架：**
```
[产品名] in natural home setting, [场景描述],
warm morning light through window, lived-in aesthetic,
authentic, relatable, lifestyle photography,
cozy atmosphere, not staged or sterile,
shallow depth of field, focus on product in use
```

---

## 快速参考：参数对照

| 参数 | 可选项 |
|------|--------|
| 画幅 | `--ar 1:1` (1688/拼多多) · `--ar 3:4` (小红书) · `--ar 9:16` (抖音/视频号) |
| 光线 | `natural window light` · `golden hour` · `studio softbox` · `dramatic rim light` · `side-backlighting` |
| 场景 | `rustic wooden table` · `marble surface` · `dark reflective surface` · `kraft paper` · `concrete` |
| 氛围 | `appetizing` · `luxurious` · `futuristic` · `cozy` · `editorial` · `bold` · `minimalist` |
| 景深 | `shallow depth of field` · `bokeh background` · `everything in sharp focus` |

---

## 品类→模板速配

| 品类 | 首选模板 | 备选 |
|------|---------|------|
| 食品 | 撕纸艺术 / 原料结合 | 场景化 |
| 美妆 | 极简高端 | 场景化 |
| 3C | 冷调科技感 | 极简高端 |
| 服饰 | 极简留白 | 场景化 |
| 母婴 | 场景化 | 极简留白 |
| 促销 | 色彩冲击 | — |
| 家居 | 场景化 | 极简留白 |
