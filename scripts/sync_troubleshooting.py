#!/usr/bin/env python3
"""
sync_troubleshooting.py
将 ~/.claude/skills/competitive-research/TROUBLESHOOTING.md 同步到飞书文档。

用法：
    python ~/competitive-research/scripts/sync_troubleshooting.py

飞书文档地址存在 prompts/sync_config.json 中。
脚本调用 lark-cli docs +update --mode overwrite 全量替换文档内容。
"""

import json
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
REPO_DIR = SCRIPT_DIR.parent
CONFIG_PATH = REPO_DIR / "prompts" / "sync_config.json"
SOURCE_PATH = Path.home() / ".claude/skills/competitive-research/TROUBLESHOOTING.md"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        print(f"❌ 配置文件不存在: {CONFIG_PATH}", file=sys.stderr)
        sys.exit(1)
    return json.loads(CONFIG_PATH.read_text())


def read_source() -> str:
    if not SOURCE_PATH.exists():
        print(f"❌ 源文件不存在: {SOURCE_PATH}", file=sys.stderr)
        sys.exit(1)
    return SOURCE_PATH.read_text(encoding="utf-8")


def md_to_lark(md: str) -> str:
    """轻量转换：把 TROUBLESHOOTING.md 的标准 Markdown 转为飞书兼容格式。
    主要处理：去掉顶部的 YAML front matter 风格注释行。
    其他格式（表格、代码块、标题、列表）飞书原生兼容。
    """
    lines = md.splitlines()
    # 跳过开头的注释块（以 # 或 > 开头的说明行）直到第一个 ## 标题
    start = 0
    for i, line in enumerate(lines):
        if line.startswith("## "):
            start = i
            break

    # 取正文
    content = "\n".join(lines[start:])

    # 在顶部加一个说明 callout
    header = (
        '<callout emoji="🛠️" background-color="light-blue">\n\n'
        '**竞品调研工具技术问题库** — Claude 自动维护，记录已踩过的坑和可复用解法。\n\n'
        '遇到截图白屏、Cookie 失效、等待超时等问题先查这里。\n\n'
        '</callout>\n\n---\n\n'
    )

    return header + content


def sync(doc_id: str, content: str) -> bool:
    result = subprocess.run(
        ["lark-cli", "docs", "+update",
         "--doc", doc_id,
         "--mode", "overwrite",
         "--markdown", content],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"❌ lark-cli 调用失败:\n{result.stderr}", file=sys.stderr)
        return False

    try:
        data = json.loads(result.stdout)
        if data.get("ok"):
            print(f"✅ 同步成功: {data['data'].get('doc_url', doc_id)}")
            return True
        else:
            print(f"❌ 飞书 API 返回错误: {result.stdout}", file=sys.stderr)
            return False
    except json.JSONDecodeError:
        print(f"⚠️  无法解析响应，原始输出:\n{result.stdout}")
        return True  # lark-cli 有时输出非 JSON，但实际成功


def main():
    config = load_config()
    doc_id = config.get("troubleshooting_doc_id")
    if not doc_id:
        print("❌ sync_config.json 中缺少 troubleshooting_doc_id", file=sys.stderr)
        sys.exit(1)

    print(f"📖 读取源文件: {SOURCE_PATH}")
    raw = read_source()

    print(f"🔄 转换格式...")
    lark_md = md_to_lark(raw)

    print(f"📤 同步到飞书文档: {config.get('troubleshooting_doc_url', doc_id)}")
    ok = sync(doc_id, lark_md)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
