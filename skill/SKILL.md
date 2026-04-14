---
name: competitive-research
description: 竞品调研工具：输入网站URL，自动截图并生成飞书竞品分析文档。支持单竞品多页详情（可多列并排）和多竞品横向对比两种布局。当用户说"帮我调研竞品"、"分析这个网站"、"做竞品报告"、"竞品对比"时触发。
---

# 竞品调研 Skill

## 工具路径
- 脚本目录：`~/competitive-research/scripts/`
- Prompt 目录：`~/competitive-research/prompts/`
- 截图输出：`~/competitive-research/output/`
- 登录态 Profile：`~/.competitive-research/browser-profile/`（自动生成）

---

## 两种文档模式

### 模式 A — detail（单竞品详情）
```bash
python ~/competitive-research/scripts/create_research_doc.py \
  --title "竞品调研 - <产品名> - <日期>" \
  --pages '<pages_json>' \
  --pages-per-row 2 \
  --screenshots-dir ~/competitive-research/output
```

### 模式 B — comparison（多竞品横向对比）
```bash
python ~/competitive-research/scripts/create_research_doc.py \
  --mode comparison \
  --title "竞品对比 - <品类> - <日期>" \
  --competitors '<competitors_json>' \
  --screenshots-dir ~/competitive-research/output
```

---

## 完整执行流程

### Step 1：确定调研方向

读取 `~/competitive-research/prompts/research_angles.json`，向用户展示方向菜单：

```
本次调研方向是？

1. 全站综合调研      全面了解产品的设计语言、功能体系和整体体验
2. 视觉品牌风格      深入分析视觉设计语言、色彩字体图形和品牌调性
3. 登录注册与引导    分析注册、登录、首次使用的完整体验路径
4. 定价与商业化      研究定价策略、套餐设计和付费转化路径
5. 核心产品功能      深入了解核心使用界面、功能组织和操作效率
6. 自定义方向        描述你的调研重点，AI 推导匹配维度
```

用户回复后：
- 选 1-5：从 JSON 中加载对应的 `page_priority`、`page_count`、`exclude`、`dimensions`、`analysis_focus`
- 选 6 或自由描述：
  1. 理解用户意图，推导出 3-4 个匹配的分析维度（格式同 JSON 中的 dimensions 结构）
  2. 推导出适合的页面优先类型
  3. 将推导结果展示给用户确认，再继续

**以下变量贯穿后续所有步骤，需要在 Step 2 和 Step 4 中替换：**

| 变量 | 来源 |
|------|------|
| `{{direction_name}}` | 方向名称 |
| `{{direction_focus}}` | analysis_focus 字段 |
| `{{page_priority}}` | page_priority 列表（逗号分隔） |
| `{{page_count}}` | page_count 字段 |
| `{{exclude}}` | exclude 列表（逗号分隔） |
| `{{dimensions_block}}` | 将 dimensions 数组转为 `## 名称\n说明` 格式拼接 |

**dimensions_block 构造方式：**
```
## {dimension.name}
{dimension.guide}

## {dimension.name}
{dimension.guide}
...
```

---

### Step 0：判断是否需要登录

询问用户或检查 Bitable 竞品库中的"需要登录"字段。

- **已有 Profile**（`~/.competitive-research/browser-profile/` 非空）：直接进 Step 2
- **需要登录且无 Profile**：先执行登录建档

```bash
python ~/competitive-research/scripts/screenshot.py <登录页URL> /dev/null --setup
```

打开可见浏览器窗口 → 告知用户："请在浏览器中登录 <产品名>，完成后回到这里按 Enter" → Session 保存完毕

---

### Step 2：提取并筛选页面

对每个竞品 URL 执行：
```bash
python ~/competitive-research/scripts/extract_links.py <URL>
```

读取 `~/competitive-research/prompts/filter_links.txt`，替换以下占位符后让 Claude 筛选：

| 占位符 | 替换内容 |
|--------|---------|
| `{{url}}` | 目标 URL |
| `{{links_json}}` | extract_links 输出 |
| `{{direction_name}}` | Step 1 确定的方向名称 |
| `{{direction_focus}}` | Step 1 确定的 analysis_focus |
| `{{page_priority}}` | Step 1 确定的优先页面类型 |
| `{{page_count}}` | Step 1 确定的页面数量范围 |
| `{{exclude}}` | Step 1 确定的排除类型 |

---

### Step 3：逐页截图

```bash
python ~/competitive-research/scripts/screenshot.py <page_url> \
  ~/competitive-research/output/<product>_<page_name>.png
```

- 有 Profile 时自动带登录态，命令不变
- page_name 用简短英文（home / pricing / login / dashboard）
- 截图规格：1440px 宽 × 2x DPI 全页

---

### Step 4：AI 分析

读取 `~/competitive-research/prompts/analyze_design.txt`，替换以下占位符，用 Read 工具读取所有截图，进行视觉分析：

| 占位符 | 替换内容 |
|--------|---------|
| `{{product_name}}` | 产品名称 |
| `{{url}}` | 产品主 URL |
| `{{count}}` | 截图总数 |
| `{{direction_name}}` | Step 1 确定的方向名称 |
| `{{direction_focus}}` | Step 1 确定的 analysis_focus |
| `{{dimensions_block}}` | Step 1 构造的维度文本块 |

**多竞品模式**：为每个竞品生成一份完整分析字符串，维度标题使用 `## 维度名称` 格式（comparison 模式用正则提取各维度）。

---

### Step 5：生成飞书文档

**何时选 detail vs comparison：**
- 1 个竞品，多个页面 → detail，`--pages-per-row 2`
- 2–5 个竞品 → comparison

detail 模式 pages_json 格式：
```json
[{"name":"页面名","url":"完整URL","screenshot":"文件名.png","analysis":"## 维度1\n..."}]
```

comparison 模式 competitors_json 格式：
```json
[{"name":"产品名","url":"https://...","pages":[{"name":"Home","screenshot":"prod_home.png"}],"analysis":"## 维度1\n...\n## 维度2\n..."}]
```

---

### 异常处理
- 截图失败：跳过，继续
- 上传/绑定失败：自动重试 2 次
- Session 失效（截图出现登录页）：提示用户重新执行 `--setup` 建档
- 完成后输出文档链接：`https://www.feishu.cn/docx/<doc_id>`

---

## 登录态管理

| 场景 | 操作 |
|------|------|
| 首次调研需要登录的站点 | `python screenshot.py <url> /dev/null --setup` |
| Session 失效 | 同上，重新建档 |
| 多个站点都需要登录 | 在同一 Profile 里依次登录，互不干扰 |
| 清除所有登录态 | `rm -rf ~/.competitive-research/browser-profile/` |
