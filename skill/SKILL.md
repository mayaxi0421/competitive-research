---
name: competitive-research
description: 竞品调研工具：输入网站URL，自动截图并生成飞书竞品分析文档。当用户说"帮我调研竞品"、"分析这个网站"、"做竞品报告"时触发。
---

# 竞品调研 Skill

## 工具路径
- 脚本目录：`~/competitive-research/scripts/`
- Prompt 目录：`~/competitive-research/prompts/`
- 截图输出：`~/competitive-research/output/`

## 执行流程

### Step 1：接收输入
询问用户：
- 竞品网站 URL（可多个，换行分隔）
- 产品名称（用于文档标题）
- 重点关注方向（可选）

### Step 2：提取并筛选页面
对每个 URL 执行：
```bash
python ~/competitive-research/scripts/extract_links.py <URL>
```
读取 `~/competitive-research/prompts/filter_links.txt`，将 {{url}} 替换为目标 URL，{{links_json}} 替换为上面命令的输出，作为 Prompt 让自身（Claude）判断，筛选出 5-8 个核心页面。

### Step 3：逐页截图
对每个筛选出的页面 URL 执行：
```bash
python ~/competitive-research/scripts/screenshot.py <page_url> ~/competitive-research/output/<product>_<page_name>.png
```
记录每张截图的本地路径和页面名称。page_name 用简短英文命名（如 home、pricing、features）。

### Step 4：AI 分析
读取 `~/competitive-research/prompts/analyze_design.txt`，替换 {{product_name}}、{{url}}、{{count}}（截图总数），
用 Read 工具读取所有截图文件（PNG），结合 Prompt 用自身的视觉能力进行分析，
生成包含四个维度的 Markdown 报告：功能分析、交互分析、视觉/UI 分析、设计亮点与不足。

### Step 5：上传截图到飞书
对每张截图执行：
```bash
python ~/competitive-research/scripts/upload_image.py <image_path>
```
记录每张图片对应的 file_token 和页面名称。

### Step 6：创建飞书文档
使用 lark-doc skill 创建文档，标题格式：`竞品调研 - <产品名> - <今日日期>`

文档内容结构：
1. **基本信息**：URL、调研日期、调研人
2. **页面截图**：每张截图用 file_token 嵌入，附页面名称标注
3. **功能分析**（Step 4 产出）
4. **交互分析**（Step 4 产出）
5. **视觉/UI 分析**（Step 4 产出）
6. **设计亮点与不足**（Step 4 产出）

### 异常处理
- 截图超时或失败：跳过该页面，记录错误，继续执行
- 上传失败：在文档中注明"截图见本地 output/<文件名>"
- 完成后输出飞书文档链接
