#!/bin/bash
set -e
echo "=== 安装 Python 依赖 ==="
pip install -r requirements.txt

echo "=== 安装 Playwright 浏览器 ==="
playwright install chromium

echo "=== 验证 lark-cli ==="
lark-cli --version || echo "⚠️  lark-cli 未安装，请先配置飞书 CLI"

echo "✅ 环境初始化完成"
