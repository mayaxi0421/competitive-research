#!/usr/bin/env python3
"""
nav_crawler.py
通过点击侧边栏导航，自动收集控制台所有可导航页面的 URL。
输出格式与 extract_links.py 完全兼容，可直接替换进 SKILL 流程。

用法:
    python nav_crawler.py <url>
    python nav_crawler.py <url> --nav-selector "[class*='sider']"

算法:
  1. 打开页面，等待 SPA 渲染
  2. 定位侧边栏导航容器（平台配置 > 启发式探测）
  3. 展开所有折叠的分组（aria-expanded、class 特征）
  4. 收集所有 <a href> 链接
  5. 点击无 href 的菜单项，捕获 URL 变化
  6. 去重后输出
"""

import sys
import json
import asyncio
import argparse
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright

# ── 常量 ──────────────────────────────────────────────────────────────────────

CHROME_PROFILES = [
    "Profile 1", "Default", "Profile 2", "Profile 3", "Profile 4", "Profile 5"
]
CHROME_BASE = Path.home() / "Library/Application Support/Google/Chrome"
PLATFORM_HINTS_PATH = Path(__file__).parent.parent / "prompts" / "platform_hints.json"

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

# 侧边栏容器启发式探测顺序（项目数最多的优先）
NAV_CONTAINER_HEURISTICS = [
    "nav",
    "aside",
    "[role='navigation']",
    "[class*='sider']:not([class*='sider-children']):not([class*='sider-trigger'])",
    "[class*='sidebar']:not([class*='sidebar-content']):not([class*='sidebar-body'])",
    "[class*='left-menu']",
    "[class*='side-menu']",
    "[class*='nav-menu']",
    "[class*='layout-sider']",
    "[class*='layout-left']",
]


# ── Cookie ──────────────────────────────────────────────────────────────────────

def get_chrome_cookies(url: str) -> list[dict]:
    try:
        from pycookiecheat import chrome_cookies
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
            print("⚠️  Chrome 中未找到该域名的 Cookie，将以未登录状态访问", flush=True)
            return []

        parts = hostname.split(".")
        inject_domain = hostname if len(parts) <= 2 else "." + ".".join(parts[-2:])
        cookies = [
            {"name": k, "value": str(v), "domain": inject_domain, "path": "/"}
            for k, v in best_raw.items()
        ]
        print(f"🔑 从 Chrome {best_profile} 读取到 {len(cookies)} 个 cookie", flush=True)
        return cookies
    except ImportError:
        print("⚠️  pycookiecheat 未安装，跳过 Cookie 注入", flush=True)
        return []
    except Exception as e:
        print(f"⚠️  读取 Cookie 失败: {e}", flush=True)
        return []


def get_platform_hints(url: str) -> dict:
    try:
        hints = json.loads(PLATFORM_HINTS_PATH.read_text())
        hostname = urlparse(url).netloc
        if hostname in hints:
            h = hints[hostname]
            print(f"🎯 平台配置命中（精确）: {hostname}", flush=True)
            return h
        for key, h in hints.items():
            if key.startswith(".") and hostname.endswith(key):
                print(f"🎯 平台配置命中（通配）: {hostname} → {key}", flush=True)
                return h
        return {}
    except Exception:
        return {}


# ── Session 检测 ────────────────────────────────────────────────────────────────

async def check_session(page, url: str) -> bool:
    """检查 session 是否有效。被重定向到 login 页则返回 False。"""
    current = page.url
    parsed_target = urlparse(url)
    parsed_current = urlparse(current)

    if "login" in current.lower() and "login" not in url.lower():
        print(f"❌ Session 检测失败：被跳转到登录页 {current}", flush=True)
        print("   请在 Chrome 中重新登录目标网站，再重跑命令", flush=True)
        return False

    if parsed_current.netloc and parsed_current.netloc != parsed_target.netloc:
        print(f"❌ Session 检测失败：跨域跳转到 {current}", flush=True)
        return False

    print("✅ Session 有效", flush=True)
    return True


# ── 导航容器定位 ────────────────────────────────────────────────────────────────

async def find_nav_container(page, nav_selector: str):
    """定位侧边栏导航容器。优先用 nav_selector，降级到启发式探测。"""
    if nav_selector:
        try:
            el = await page.query_selector(nav_selector)
            if el and await el.is_visible():
                count = len(await el.query_selector_all("a, li, [role='menuitem']"))
                print(f"   ✓ 使用平台配置 selector，容器内 {count} 个元素", flush=True)
                return el
        except Exception:
            pass
        print(f"   ⚠ 平台 nav_selector 未命中，降级到启发式探测", flush=True)

    # 启发式探测：取包含最多导航元素的容器
    best, best_count = None, 0
    for sel in NAV_CONTAINER_HEURISTICS:
        try:
            candidates = await page.query_selector_all(sel)
            for el in candidates:
                if not await el.is_visible():
                    continue
                count = len(await el.query_selector_all("a, li, [role='menuitem']"))
                if count > best_count:
                    best_count = count
                    best = el
        except Exception:
            pass

    if best and best_count >= 3:
        print(f"   ✓ 启发式探测找到导航容器（{best_count} 个子元素）", flush=True)
        return best

    # 最后降级：在 iframe 中查找
    for frame in page.frames[1:]:
        try:
            for sel in NAV_CONTAINER_HEURISTICS:
                el = await frame.query_selector(sel)
                if el and await el.is_visible():
                    count = len(await el.query_selector_all("a, li, [role='menuitem']"))
                    if count > best_count:
                        best_count = count
                        best = el
        except Exception:
            pass

    if best:
        print(f"   ✓ 在 iframe 中找到导航容器（{best_count} 个子元素）", flush=True)
        return best

    print("   ⚠ 未找到导航容器", flush=True)
    return None


# ── 展开折叠分组 ────────────────────────────────────────────────────────────────

async def expand_all_groups(page, nav_container) -> int:
    """展开所有折叠的菜单分组。返回展开的分组数量。"""
    if not nav_container:
        return 0

    total_expanded = 0
    max_rounds = 4  # 最多展开 4 层嵌套

    for round_n in range(max_rounds):
        expanded_this_round = 0

        # 方式 1：aria-expanded="false"（语义化最准确）
        collapsed = await nav_container.query_selector_all('[aria-expanded="false"]')

        # 方式 2：class 包含折叠特征
        if not collapsed:
            collapsed = await nav_container.query_selector_all(
                '[class*="collapsed"], '
                '[class*="-fold"]:not([class*="unfold"]):not([class*="no-fold"])'
            )

        for item in collapsed:
            try:
                if await item.is_visible():
                    await item.click()
                    await page.wait_for_timeout(250)
                    expanded_this_round += 1
            except Exception:
                pass

        total_expanded += expanded_this_round

        if expanded_this_round == 0:
            break  # 没有新的可展开项，结束

        await page.wait_for_timeout(400)

    if total_expanded:
        print(f"   展开了 {total_expanded} 个折叠分组", flush=True)
    return total_expanded


# ── 收集导航链接 ────────────────────────────────────────────────────────────────

async def collect_href_links(page, nav_container) -> list[dict]:
    """收集导航容器中所有 <a href> 链接。"""
    if not nav_container:
        return []

    origin = urlparse(page.url).scheme + "://" + urlparse(page.url).netloc
    seen = set()
    links = []

    a_tags = await nav_container.query_selector_all("a[href]")
    for a in a_tags:
        try:
            if not await a.is_visible():
                continue

            href = await a.get_attribute("href") or ""
            text = (await a.inner_text()).strip().replace("\n", " ")[:60]

            if not text or href in ("#", "javascript:void(0)", ""):
                continue

            # 解析完整 URL
            if href.startswith("http"):
                full_url = href
            elif href.startswith("/"):
                full_url = origin + href
            elif href.startswith("#"):
                full_url = page.url.split("#")[0] + href
            else:
                continue

            # 只保留同域链接
            if urlparse(full_url).netloc != urlparse(page.url).netloc:
                continue

            if full_url not in seen:
                seen.add(full_url)
                links.append({"text": text, "href": full_url})
        except Exception:
            pass

    return links


async def collect_by_clicking(page, nav_container) -> list[dict]:
    """点击没有 href 的菜单项，通过 URL 变化来收集页面。"""
    if not nav_container:
        return []

    collected = []
    visited = {page.url}

    # 找没有子 <a> 的叶子菜单项
    candidates = await nav_container.query_selector_all(
        "li:not(:has(ul)):not(:has(ol)), "
        "[role='menuitem']:not(:has([role='menuitem'])), "
        "[class*='menu-item']:not(:has([class*='menu-item'])), "
        "[class*='nav-item']:not(:has([class*='nav-item']))"
    )

    for item in candidates:
        try:
            if not await item.is_visible():
                continue

            # 跳过已经有 href 的（上一步已收集）
            has_a = await item.query_selector("a[href]")
            if has_a:
                continue

            text = (await item.inner_text()).strip().replace("\n", " ")[:60]
            if not text or len(text) < 1:
                continue

            old_url = page.url
            await item.click()
            await page.wait_for_timeout(600)
            new_url = page.url

            if new_url != old_url and new_url not in visited:
                visited.add(new_url)
                collected.append({"text": text, "href": new_url})
                print(f"   ✓ [click] {text} → {new_url[:80]}", flush=True)
        except Exception:
            pass

    return collected


# ── 主流程 ──────────────────────────────────────────────────────────────────────

async def crawl_nav(url: str, nav_selector_override: str = "") -> list[dict]:
    """
    完整的导航爬取流程。
    返回 [{text, href}] 列表，格式与 extract_links.py 兼容。
    """
    cookies = get_chrome_cookies(url)
    hints = get_platform_hints(url)
    nav_selector = nav_selector_override or hints.get("nav_selector", "")
    spa_timeout = hints.get("wait_ms", 20000)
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
        print(f"🌐 打开: {url}", flush=True)
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await page.bring_to_front()

        try:
            await page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass

        # 等待内容渲染
        if content_selector:
            try:
                await page.wait_for_selector(content_selector, timeout=spa_timeout, state="visible")
                print("   ✓ 内容已渲染（platform selector）", flush=True)
            except Exception:
                await page.wait_for_timeout(3000)
        else:
            try:
                await page.wait_for_function(
                    """() => {
                        const text = document.body.innerText || '';
                        if (text.trim().length < 50) return false;
                        const root = document.getElementById('root') || document.getElementById('app');
                        if (root && root.children.length === 0) return false;
                        return true;
                    }""",
                    timeout=spa_timeout,
                )
                print("   ✓ 内容已渲染（通用检测）", flush=True)
            except Exception:
                await page.wait_for_timeout(3000)

        # iframe 等待
        for frame in page.frames[1:]:
            try:
                await frame.wait_for_load_state("domcontentloaded", timeout=5000)
            except Exception:
                pass

        # Session 检查
        session_ok = await check_session(page, url)
        if not session_ok:
            await context.close()
            await browser.close()
            return []

        # 定位导航容器
        print("🔍 定位导航容器...", flush=True)
        nav = await find_nav_container(page, nav_selector)

        if not nav:
            print("⚠️  未找到导航容器，回退到 extract_links 模式", flush=True)
            # 降级：收集页面上所有同域链接
            links = await page.evaluate("""
                () => {
                    const base = window.location.origin;
                    return Array.from(document.querySelectorAll('a[href]'))
                        .map(a => ({ text: a.innerText.trim().slice(0, 50), href: a.href }))
                        .filter(l => l.href.startsWith(base) && l.text.length > 0);
                }
            """)
            await context.close()
            await browser.close()
            return links

        # 展开所有折叠分组
        print("📂 展开折叠分组...", flush=True)
        await expand_all_groups(page, nav)

        # 收集 href 链接
        print("🔗 收集导航链接...", flush=True)
        href_links = await collect_href_links(page, nav)
        print(f"   href 型: {len(href_links)} 个", flush=True)

        # 点击型（无 href 的菜单项）
        if len(href_links) < 3:
            print("🖱️  尝试点击型收集...", flush=True)
            click_links = await collect_by_clicking(page, nav)
            print(f"   click 型: {len(click_links)} 个", flush=True)
        else:
            click_links = []

        # 合并去重
        seen = set()
        result = []
        for item in href_links + click_links:
            if item["href"] not in seen:
                seen.add(item["href"])
                result.append(item)

        print(f"\n✅ 共发现 {len(result)} 个导航页面", flush=True)

        await context.close()
        await browser.close()
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="控制台导航爬取工具")
    parser.add_argument("url", help="目标控制台 URL")
    parser.add_argument("--nav-selector", default="", help="侧边栏容器 CSS 选择器（可选，优先于 platform_hints）")
    args = parser.parse_args()

    pages = asyncio.run(crawl_nav(args.url, args.nav_selector))
    print(json.dumps(pages, ensure_ascii=False, indent=2))
