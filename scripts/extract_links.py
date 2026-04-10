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
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)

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
