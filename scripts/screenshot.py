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
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)  # 等待 JS 渲染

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
