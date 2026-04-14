# competitive-research

> 输入竞品网址 → 自动截图 → AI 分析 → 生成飞书文档

给设计师 / 产品经理用的竞品调研自动化工具。支持单竞品多页详情和多竞品横向对比两种输出模式，调研方向可选（视觉风格 / 定价 / 核心功能 / 登录注册等）。

---

## 目录结构

```
competitive-research/
├── scripts/
│   ├── screenshot.py          # 核心截图脚本（自动注入 Chrome 登录态）
│   ├── nav_crawler.py         # 控制台/SPA 页面导航爬取
│   ├── extract_links.py       # 官网/文档页链接提取
│   ├── create_research_doc.py # 生成飞书文档（detail / comparison 两种模式）
│   └── sync_troubleshooting.py # 同步技术问题库到飞书文档
├── prompts/
│   ├── research_angles.json   # 调研方向配置（6种预设）
│   ├── platform_hints.json    # 各平台截图特殊处理提示
│   ├── filter_links.txt       # 页面筛选 Prompt 模板
│   └── analyze_design.txt     # AI 分析 Prompt 模板
├── output/                    # 截图输出目录（gitignore）
├── setup.sh                   # 一键安装依赖
└── requirements.txt
```

## 环境要求

- Python 3.9+
- Chrome 浏览器（用于自动读取登录态 Cookie）
- 飞书账号 + lark-cli（用于生成文档）

## 安装

```bash
git clone https://github.com/mayaxi0421/competitive-research.git
cd competitive-research
bash setup.sh
```

## 快速开始

### 单竞品详情

```bash
# 1. 提取页面链接
python scripts/nav_crawler.py https://your-target.com

# 2. 逐页截图
python scripts/screenshot.py https://your-target.com/page output/target_page.png

# 3. 生成飞书文档
python scripts/create_research_doc.py \
  --title "竞品调研 - 产品名 - 2026-04" \
  --pages '[{"name":"首页","url":"...","screenshot":"target_home.png","analysis":"..."}]' \
  --screenshots-dir output
```

### 多竞品横向对比

```bash
python scripts/create_research_doc.py \
  --mode comparison \
  --title "竞品对比 - AI 平台 - 2026-04" \
  --competitors '[{"name":"产品A","url":"...","pages":[...],"analysis":"..."}]' \
  --screenshots-dir output
```

## 截图能力

| 页面类型 | 效果 |
|---------|------|
| 公开页面（官网/登录/注册） | ✅ 稳定 |
| 登录态 SPA 控制台（Chrome session 有效） | ✅ 正常 |
| Chrome session 过期 | ❌ 需重新登录 |

**技术保障**：自动注入 `visibilityState=visible`，清除 headless 指纹，智能等待内容渲染，Skeleton 检测。

## 配置

`prompts/sync_config.json`（需自建，不含于仓库）：

```json
{
  "troubleshooting_doc_id": "你的飞书文档ID",
  "troubleshooting_doc_url": "https://www.feishu.cn/docx/..."
}
```

## 技术问题排查

常见问题（白屏、Cookie 失效、等待超时等）详见 `~/.claude/skills/competitive-research/TROUBLESHOOTING.md`，或查看同步后的飞书文档。

---

Made with Claude Code
