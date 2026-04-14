# scripts/extract_links.py
# 用法: python extract_links.py <url>
# 输出: JSON 格式的链接列表
# 登录态：自动从本机 Chrome 读取对应域名的 Cookie，无需任何 setup。

import sys
import json
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright


CHROME_PROFILES = [
    "Profile 1", "Default", "Profile 2", "Profile 3", "Profile 4", "Profile 5"
]
CHROME_BASE = Path.home() / "Library/Application Support/Google/Chrome"
PLATFORM_HINTS_PATH = Path(__file__).parent.parent / "prompts" / "platform_hints.json"


def get_platform_hints(url: str) -> dict:
    """读取 platform_hints.json，匹配当前 URL 的平台配置。"""
    try:
        hints = json.loads(PLATFORM_HINTS_PATH.read_text())
        from urllib.parse import urlparse
        hostname = urlparse(url).netloc
        if hostname in hints:
            return hints[hostname]
        for key, h in hints.items():
            if key.startswith(".") and hostname.endswith(key):
                return h
        return {}
    except Exception:
        return {}

INIT_SCRIPT = """
    Object.defineProperty(document, 'visibilityState', { get: () => 'visible', configurable: true });
    Object.defineProperty(document, 'hidden', { get: () => false, configurable: true });
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined, configurable: true });
    document.addEventListener('DOMContentLoaded', () => {
        document.dispatchEvent(new Event('visibilitychange'));
    });
"""

BROWSER_ARGS = [
    "--no-sandbox",
    "--disable-blink-features=AutomationControlled",
    "--disable-dev-shm-usage",
    "--no-first-run",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
]


def get_chrome_cookies(url: str) -> list[dict]:
    """从本机 Chrome 读取目标 URL 对应的 Cookie，同时查询父域。"""
    try:
        from pycookiecheat import chrome_cookies
        from urllib.parse import urlparse

        parsed = urlparse(url)
        hostname = parsed.netloc
        scheme = parsed.scheme
        parts = hostname.split(".")
        query_urls = [url]
        for i in range(1, len(parts) - 1):
            parent = ".".join(parts[i:])
            query_urls.append(f"{scheme}://{parent}/")

        best_raw, best_profile = {}, ""
        for profile in CHROME_PROFILES:
            cookie_file = CHROME_BASE / profile / "Cookies"
            if not cookie_file.exists():
                continue
            try:
                combined = {}
                for q_url in query_urls:
                    try:
                        raw = chrome_cookies(q_url, cookie_file=str(cookie_file))
                        combined.update(raw)
                    except Exception:
                        pass
                if len(combined) > len(best_raw):
                    best_raw, best_profile = combined, profile
            except Exception:
                continue

        if not best_raw:
            return []

        parts = hostname.split(".")
        inject_domain = hostname if len(parts) <= 2 else "." + ".".join(parts[-2:])
        return [
            {"name": k, "value": str(v), "domain": inject_domain, "path": "/"}
            for k, v in best_raw.items()
        ]
    except Exception:
        return []


async def extract_links(url: str) -> list[dict]:
    cookies = get_chrome_cookies(url)
    hints = get_platform_hints(url)
    spa_timeout = hints.get("wait_ms", 15000)
    content_selector = hints.get("content_selector", "")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=BROWSER_ARGS)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        )
        await context.add_init_script(INIT_SCRIPT)
        if cookies:
            await context.add_cookies(cookies)

        page = await context.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.bring_to_front()

        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass

        # 智能等待：优先用平台特定 selector，降级到通用文字检测
        if content_selector:
            try:
                await page.wait_for_selector(content_selector, timeout=spa_timeout, state="visible")
            except Exception:
                await page.wait_for_timeout(3000)
        else:
            try:
                await page.wait_for_function(
                    "() => document.body.innerText.trim().length > 30",
                    timeout=spa_timeout
                )
            except Exception:
                await page.wait_for_timeout(3000)

        # 等待 iframe 加载（SPA 控制台）
        for frame in page.frames[1:]:
            try:
                await frame.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                pass

        # 收集主框架 + 所有 iframe 中的链接
        links = await page.evaluate("""
            () => {
                const base = window.location.origin;
                const collectLinks = (doc) => {
                    return Array.from(doc.querySelectorAll('a[href]'))
                        .map(a => ({
                            text: a.innerText.trim().slice(0, 50),
                            href: a.href
                        }))
                        .filter(l => l.href.startsWith(base) && l.text.length > 0);
                };
                let all = collectLinks(document);
                document.querySelectorAll('iframe').forEach(iframe => {
                    try { all = all.concat(collectLinks(iframe.contentDocument)); } catch(e) {}
                });
                const seen = new Set();
                return all.filter(l => {
                    if (seen.has(l.href)) return false;
                    seen.add(l.href);
                    return true;
                }).slice(0, 80);
            }
        """)

        await context.close()
        await browser.close()
        return links


if __name__ == "__main__":
    url = sys.argv[1]
    links = asyncio.run(extract_links(url))
    print(json.dumps(links, ensure_ascii=False, indent=2))
