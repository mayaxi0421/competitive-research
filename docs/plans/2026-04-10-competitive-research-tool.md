# 竞品调研工具 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 构建一个 Claude Code Skill，输入竞品 URL，自动截图、AI 分析、生成飞书竞品分析文档。

**Architecture:** 以 Skill 文件作为 AI 工作流编排中心，AI 动态生成 Playwright 脚本完成截图，再调用 Claude Vision 分析图片，最终通过 lark-cli 写入飞书文档。整个流程分四步：环境准备 → 截图 → 分析 → 写文档。

**Tech Stack:** Python 3.11+、Playwright、Claude API（claude-sonnet，Vision）、lark-cli

---

## 文件结构

```
~/competitive-research/
├── skill/
│   └── SKILL.md              # Claude Code Skill 主文件（工作流编排）
├── scripts/
│   ├── screenshot.py         # 截图脚本（Playwright，支持全页+懒加载）
│   ├── extract_links.py      # 提取页面链接列表
│   └── upload_image.py       # 图片上传飞书云盘
├── prompts/
│   ├── filter_links.txt      # 筛选有价值链接的 Prompt 模板
│   └── analyze_design.txt    # 设计分析 Prompt 模板（功能/交互/UI）
├── output/                   # 截图输出目录（自动创建）
├── requirements.txt
└── setup.sh                  # 一键环境初始化
```

---

## Task 1：环境初始化

**Files:**
- Create: `~/competitive-research/requirements.txt`
- Create: `~/competitive-research/setup.sh`

- [ ] **Step 1: 创建项目目录**

```bash
mkdir -p ~/competitive-research/{scripts,prompts,output,docs/plans,skill}
cd ~/competitive-research
```

- [ ] **Step 2: 写 requirements.txt**

```
playwright==1.44.0
Pillow==10.3.0
requests==2.31.0
python-dotenv==1.0.0
```

- [ ] **Step 3: 写 setup.sh**

```bash
#!/bin/bash
set -e
echo "=== 安装 Python 依赖 ==="
pip install -r requirements.txt

echo "=== 安装 Playwright 浏览器 ==="
playwright install chromium

echo "=== 验证 lark-cli ==="
lark-cli --version || echo "⚠️  lark-cli 未安装，请先配置飞书 CLI"

echo "✅ 环境初始化完成"
```

- [ ] **Step 4: 执行初始化**

```bash
chmod +x setup.sh && ./setup.sh
```

预期输出：最后一行为 `✅ 环境初始化完成`

- [ ] **Step 5: Commit**

```bash
cd ~/competitive-research && git init && git add . && git commit -m "chore: init competitive research tool"
```

---

## Task 2：核心截图脚本

**Files:**
- Create: `~/competitive-research/scripts/screenshot.py`

- [ ] **Step 1: 写截图脚本**

```python
# scripts/screenshot.py
# 用法: python screenshot.py <url> <output_path>
# 支持全页截图 + 滚动触发懒加载

import sys
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

async def screenshot_full_page(url: str, output_path: str) -> str:
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        )
        page = await context.new_page()

        print(f"📸 打开: {url}")
        await page.goto(url, wait_until="networkidle", timeout=30000)

        # 滚动触发懒加载
        await page.evaluate("""
            async () => {
                await new Promise(resolve => {
                    let total = document.body.scrollHeight;
                    let current = 0;
                    const step = 300;
                    const timer = setInterval(() => {
                        window.scrollBy(0, step);
                        current += step;
                        if (current >= total) {
                            clearInterval(timer);
                            window.scrollTo(0, 0);
                            resolve();
                        }
                    }, 100);
                });
            }
        """)

        await page.wait_for_timeout(1000)

        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=output_path, full_page=True)
        print(f"✅ 截图保存: {output_path}")

        await browser.close()
        return output_path

if __name__ == "__main__":
    url = sys.argv[1]
    output = sys.argv[2] if len(sys.argv) > 2 else "output/screenshot.png"
    asyncio.run(screenshot_full_page(url, output))
```

- [ ] **Step 2: 测试截图脚本（用无需登录的公开网站）**

```bash
cd ~/competitive-research
python scripts/screenshot.py https://linear.app output/linear_home.png
```

预期输出：`✅ 截图保存: output/linear_home.png`，且图片为完整长截图

- [ ] **Step 3: Commit**

```bash
git add scripts/screenshot.py && git commit -m "feat: add full-page screenshot with lazy-load support"
```

---

## Task 3：链接提取脚本

**Files:**
- Create: `~/competitive-research/scripts/extract_links.py`

- [ ] **Step 1: 写链接提取脚本**

```python
# scripts/extract_links.py
# 用法: python extract_links.py <url>
# 输出: JSON 格式的链接列表

import sys
import json
import asyncio
from playwright.async_api import async_playwright

async def extract_links(url: str) -> list[dict]:
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(url, wait_until="networkidle", timeout=30000)

        links = await page.evaluate("""
            () => {
                const base = window.location.origin;
                return Array.from(document.querySelectorAll('a[href]'))
                    .map(a => ({
                        text: a.innerText.trim().slice(0, 50),
                        href: a.href
                    }))
                    .filter(l => l.href.startsWith(base) && l.text.length > 0)
                    .filter((l, i, arr) =>
                        arr.findIndex(x => x.href === l.href) === i
                    )
                    .slice(0, 40);
            }
        """)

        await browser.close()
        return links

if __name__ == "__main__":
    url = sys.argv[1]
    links = asyncio.run(extract_links(url))
    print(json.dumps(links, ensure_ascii=False, indent=2))
```

- [ ] **Step 2: 测试链接提取**

```bash
cd ~/competitive-research
python scripts/extract_links.py https://linear.app
```

预期输出：JSON 数组，包含若干 `{text, href}` 对象

- [ ] **Step 3: Commit**

```bash
git add scripts/extract_links.py && git commit -m "feat: extract page links for AI filtering"
```

---

## Task 4：Prompt 模板

**Files:**
- Create: `~/competitive-research/prompts/filter_links.txt`
- Create: `~/competitive-research/prompts/analyze_design.txt`

- [ ] **Step 1: 写链接筛选 Prompt**

文件内容（`prompts/filter_links.txt`）：

```
你是一名产品研究员，正在对竞品网站进行调研。

以下是从 {{url}} 提取的所有页面链接：
{{links_json}}

请从设计师和产品研究的角度，筛选出最有价值的 5-8 个页面。
优先选择：首页、核心功能页、产品展示页、定价页、登录/注册页。
排除：博客文章、帮助文档、法律条款、404页面。

以 JSON 数组返回，格式：
[{"text": "页面名称", "href": "完整URL", "reason": "选择原因"}]
只返回 JSON，不要其他内容。
```

- [ ] **Step 2: 写设计分析 Prompt**

文件内容（`prompts/analyze_design.txt`）：

```
你是一名资深 UI/UX 设计师，正在对竞品进行专业分析。

分析对象：{{product_name}}（{{url}}）
以下是该产品的截图（共 {{count}} 张）。

请从以下四个维度进行分析，每个维度 100-150 字：

## 功能分析
核心功能模块有哪些？产品的主要使用场景？功能深度如何？

## 交互分析
用户操作流程是否顺畅？有哪些值得借鉴的交互设计？是否存在明显的交互问题？

## 视觉/UI 分析
设计风格和调性？色彩、字体、间距的使用？组件设计是否规范统一？

## 设计亮点与不足
最值得学习的 2-3 个设计决策？最明显的 1-2 个设计缺陷或改进空间？

输出格式严格按照以上四个标题，使用 Markdown。
```

- [ ] **Step 3: Commit**

```bash
git add prompts/ && git commit -m "feat: add analysis prompt templates"
```

---

## Task 5：飞书图片上传脚本

**Files:**
- Create: `~/competitive-research/scripts/upload_image.py`

- [ ] **Step 1: 确认 lark-cli 上传命令**

```bash
lark-cli drive upload --help
```

记录实际的参数格式，下一步按实际格式写脚本。

- [ ] **Step 2: 写图片上传脚本**

```python
# scripts/upload_image.py
# 上传图片到飞书云盘，返回 file_token
# 用法: python upload_image.py <image_path>

import sys
import subprocess
import json

def upload_to_lark(image_path: str) -> str:
    result = subprocess.run(
        ["lark-cli", "drive", "upload", "--file", image_path, "--output", "json"],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"上传失败: {result.stderr}")
    data = json.loads(result.stdout)
    file_token = data.get("file_token") or data.get("token")
    print(f"✅ 上传成功，file_token: {file_token}")
    return file_token

if __name__ == "__main__":
    token = upload_to_lark(sys.argv[1])
    print(token)
```

- [ ] **Step 3: 用 Task 2 产出的截图测试上传**

```bash
cd ~/competitive-research
python scripts/upload_image.py output/linear_home.png
```

预期输出：`✅ 上传成功，file_token: xxxxx`

- [ ] **Step 4: Commit**

```bash
git add scripts/upload_image.py && git commit -m "feat: lark image upload helper"
```

---

## Task 6：Skill 文件

**Files:**
- Create: `~/competitive-research/skill/SKILL.md`
- Install: `~/.claude/skills/competitive-research/SKILL.md`

- [ ] **Step 1: 写 Skill 文件**

文件内容（`skill/SKILL.md`）：

```markdown
---
name: competitive-research
description: 竞品调研工具：输入网站URL，自动截图并生成飞书竞品分析文档。当用户说"帮我调研竞品"、"分析这个网站"、"做竞品报告"时触发。
---

# 竞品调研 Skill

## 工具路径
所有脚本在 `~/competitive-research/scripts/` 目录下。
Prompt 模板在 `~/competitive-research/prompts/` 目录下。
截图输出到 `~/competitive-research/output/` 目录。

## 执行流程

### Step 1：接收输入
询问用户：
- 竞品网站 URL（可多个，换行分隔）
- 产品名称（用于文档标题）
- 重点关注方向（可选，如"重点看移动端适配"）

### Step 2：提取并筛选页面
对每个 URL 执行：
\`\`\`bash
python ~/competitive-research/scripts/extract_links.py <URL>
\`\`\`
将输出的链接列表填入 `prompts/filter_links.txt` 模板（替换 {{url}} 和 {{links_json}}），
用 Claude 自身判断，筛选出 5-8 个核心页面（首页、功能页、定价页等）。

### Step 3：逐页截图
对筛选出的每个页面 URL 执行：
\`\`\`bash
python ~/competitive-research/scripts/screenshot.py <page_url> ~/competitive-research/output/<product>_<page_name>.png
\`\`\`
记录每张截图的本地路径和对应页面名称。

### Step 4：AI 分析
读取 `prompts/analyze_design.txt`，替换 {{product_name}}、{{url}}、{{count}}，
将所有截图（用 Read 工具读取图片文件）一并提交给自身进行 Vision 分析，
生成包含四个维度的 Markdown 报告：功能分析、交互分析、视觉/UI 分析、设计亮点与不足。

### Step 5：上传截图到飞书
对每张截图执行：
\`\`\`bash
python ~/competitive-research/scripts/upload_image.py <image_path>
\`\`\`
记录每张图片的 file_token。

### Step 6：创建飞书文档
使用 lark-doc skill 创建文档，标题：`竞品调研 - {{产品名}} - {{日期}}`

文档结构：
1. **基本信息**：URL、调研日期、调研者
2. **页面截图**：逐张嵌入（用 file_token），每张附页面名称
3. **功能分析**（来自 Step 4）
4. **交互分析**（来自 Step 4）
5. **视觉/UI 分析**（来自 Step 4）
6. **设计亮点与不足**（来自 Step 4）

### 异常处理
- 截图失败：记录错误，跳过该页面，继续下一个
- 上传失败：在文档中注明"截图见本地 output/<文件名>"
- 完成后告知用户飞书文档链接
```

- [ ] **Step 2: 安装 Skill 到 Claude**

```bash
mkdir -p ~/.claude/skills/competitive-research
cp ~/competitive-research/skill/SKILL.md ~/.claude/skills/competitive-research/SKILL.md
echo "✅ Skill 安装完成"
```

- [ ] **Step 3: Commit**

```bash
git add skill/ && git commit -m "feat: add competitive-research Claude skill"
```

---

## Task 7：端到端测试

- [ ] **Step 1: 选定测试目标**

使用 `https://linear.app`（无需登录、加载快、结构清晰）

- [ ] **Step 2: 在 Claude Code 中触发 Skill**

在对话中说：
```
帮我调研竞品 Linear，网址是 https://linear.app，产品名叫 Linear
```

- [ ] **Step 3: 逐阶段验证**

| 阶段 | 验证方式 | 预期结果 |
|------|------|------|
| 链接提取 | 查看控制台输出 | JSON 数组，10+ 条链接 |
| AI 筛选 | 查看 Claude 输出 | 5-8 个有意义的页面列表 |
| 截图 | `ls ~/competitive-research/output/` | 有多个 PNG 文件 |
| 截图质量 | 打开 PNG 文件 | 完整长截图，无空白区域 |
| 分析内容 | 查看 Claude 输出 | 四个维度各 100-150 字 |
| 飞书文档 | 打开文档链接 | 有截图嵌入 + 分析内容 |

- [ ] **Step 4: 记录问题**

将测试中遇到的问题记录到 `docs/issues.md`，决定是否进入 Phase 2（预写稳定代码替换动态生成）。
