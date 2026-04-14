# scripts/screenshot.py
# 用法:
#   python screenshot.py <url> <output_path>
#
# 登录态：自动从本机 Chrome 读取对应域名的 Cookie，无需任何 setup。
# 前提：在 Chrome 里正常登录过目标网站即可。

import sys
import json
import asyncio
import argparse
from pathlib import Path
from playwright.async_api import async_playwright


CHROME_PROFILES = [
    "Profile 1", "Default", "Profile 2", "Profile 3", "Profile 4", "Profile 5"
]
CHROME_BASE = Path.home() / "Library/Application Support/Google/Chrome"
PLATFORM_HINTS_PATH = Path(__file__).parent.parent / "prompts" / "platform_hints.json"


def get_platform_hints(url: str) -> dict:
    """读取 platform_hints.json，匹配当前 URL 的平台配置。
    支持精确匹配（bailian.console.aliyun.com）和前缀通配（.console.aliyun.com）。
    """
    try:
        hints = json.loads(PLATFORM_HINTS_PATH.read_text())
        from urllib.parse import urlparse
        hostname = urlparse(url).netloc

        # 1. 精确匹配
        if hostname in hints:
            h = hints[hostname]
            print(f"🎯 平台配置命中（精确）: {hostname} — {h.get('note', '')}", flush=True)
            return h

        # 2. 前缀通配匹配（以 . 开头的 key，如 .console.aliyun.com）
        for key, h in hints.items():
            if key.startswith(".") and hostname.endswith(key):
                print(f"🎯 平台配置命中（通配）: {hostname} → {key} — {h.get('note', '')}", flush=True)
                return h

        return {}
    except Exception:
        return {}


def get_chrome_cookies(url: str) -> list[dict]:
    """从本机 Chrome 读取目标 URL 对应的 Cookie（macOS Keychain 自动解密）。
    同时查询目标 URL 和所有父域（如 .aliyun.com），确保跨子域的 auth cookie 都被注入。
    自动扫描所有 Profile，选择 cookie 最多的那个。
    """
    try:
        from pycookiecheat import chrome_cookies
        from urllib.parse import urlparse

        parsed = urlparse(url)
        hostname = parsed.netloc  # e.g. bailian.console.aliyun.com
        scheme = parsed.scheme

        # 构造要查询的 URL 列表：目标 URL + 所有父域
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
            print("⚠️  Chrome 中未找到该域名的 Cookie，将以未登录状态截图", flush=True)
            return []

        # 注入时用带点的父域（.aliyun.com 形式），使 cookie 对所有子域生效
        # 对于只有 1-2 级的域名（如 vercel.com）直接用 hostname
        parts = hostname.split(".")
        inject_domain = hostname if len(parts) <= 2 else "." + ".".join(parts[-2:])
        cookies = [
            {"name": k, "value": str(v), "domain": inject_domain, "path": "/"}
            for k, v in best_raw.items()
        ]
        print(f"🔑 从 Chrome {best_profile} 读取到 {len(cookies)} 个 cookie ({hostname})", flush=True)
        return cookies

    except ImportError:
        print("⚠️  pycookiecheat 未安装，跳过登录态注入", flush=True)
        return []
    except Exception as e:
        print(f"⚠️  读取 Chrome Cookie 失败: {e}", flush=True)
        return []


async def _wait_for_spa_content(page, timeout: int = 20000) -> bool:
    """等待 SPA 内容出现：主内容区有实质文字。"""
    try:
        await page.wait_for_function(
            """() => {
                // 1. 页面必须有足够文字（排除纯 loading 空态）
                const text = document.body.innerText || '';
                if (text.trim().length < 50) return false;

                // 2. 常见的 SPA 根节点要有子元素
                const root = document.getElementById('root')
                    || document.getElementById('app')
                    || document.getElementById('main')
                    || document.querySelector('[data-reactroot]');
                if (root && root.children.length === 0) return false;

                return true;
            }""",
            timeout=timeout,
        )
        return True
    except Exception:
        return False


async def _wait_for_skeletons_gone(page, extra_timeout: int = 8000):
    """检测 skeleton 元素，若存在则额外等待，给数据请求更多时间。"""
    skeleton_count = await page.evaluate("""
        () => document.querySelectorAll(
            '[class*="skeleton" i], [class*="shimmer" i], [class*="placeholder" i], ' +
            '[class*="loading" i][class*="item" i], [aria-busy="true"]'
        ).length
    """)
    if skeleton_count > 0:
        print(f"   检测到 {skeleton_count} 个 skeleton，等待数据加载...", flush=True)
        try:
            await page.wait_for_function(
                """() => document.querySelectorAll(
                    '[class*="skeleton" i], [class*="shimmer" i], [class*="placeholder" i], ' +
                    '[class*="loading" i][class*="item" i], [aria-busy="true"]'
                ).length === 0""",
                timeout=extra_timeout,
            )
            print("   ✓ skeleton 已消失", flush=True)
        except Exception:
            print(f"   ⚠ skeleton 未在 {extra_timeout}ms 内消失，继续截图", flush=True)


async def screenshot_full_page(url: str, output_path: str) -> str:
    """全页截图，自动从 Chrome 读取登录 Cookie。"""
    cookies = get_chrome_cookies(url)
    hints = get_platform_hints(url)
    spa_timeout = hints.get("wait_ms", 20000)
    content_selector = hints.get("content_selector", "")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-first-run",
                "--no-default-browser-check",
                # 关键：禁止后台节流，防止 SPA 认为页面不可见而跳过渲染
                "--disable-background-timer-throttling",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
            ],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            device_scale_factor=2,
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )

        # 在任何页面 JS 运行前注入：修复 visibilityState + 清除 webdriver 指纹
        await context.add_init_script("""
            // 让 SPA 认为页面处于前台激活状态
            Object.defineProperty(document, 'visibilityState', { get: () => 'visible', configurable: true });
            Object.defineProperty(document, 'hidden', { get: () => false, configurable: true });
            // 清除 webdriver 特征（部分平台用这个判断是否 bot）
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined, configurable: true });
            // 触发 visibilitychange 让已注册的监听器重新执行
            document.addEventListener('DOMContentLoaded', () => {
                document.dispatchEvent(new Event('visibilitychange'));
            });
        """)

        if cookies:
            await context.add_cookies(cookies)

        page = await context.new_page()
        print(f"📸 打开: {url}", flush=True)
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)

        # 告知浏览器这个 tab 是前台激活状态
        await page.bring_to_front()

        try:
            await page.wait_for_load_state("networkidle", timeout=8000)
        except Exception:
            pass

        # 检查是否被重定向到登录页
        current_url = page.url
        if "login" in current_url and "login" not in url:
            print(f"⚠️  被跳转到登录页: {current_url}", flush=True)
            print(f"   请确认 Chrome 中已登录该网站，Cookie 可能已过期", flush=True)

        # 等待 iframe 内容加载（SPA 控制台常见架构）
        frames = page.frames
        print(f"   frames 数量: {len(frames)}", flush=True)
        for i, frame in enumerate(frames[1:], 1):
            try:
                await frame.wait_for_load_state("domcontentloaded", timeout=5000)
                frame_url = frame.url
                print(f"   frame[{i}] 已加载: {frame_url[:80]}", flush=True)
            except Exception as e:
                print(f"   frame[{i}] 等待超时", flush=True)

        # 智能等待：等 DOM 出现实质内容
        print(f"   等待 SPA 内容渲染（最长 {spa_timeout}ms）...", flush=True)

        # 若平台配置了特定 selector，优先等待该 selector 出现
        if content_selector:
            try:
                await page.wait_for_selector(content_selector, timeout=spa_timeout, state="visible")
                print(f"   ✓ 平台特定 selector 已就绪: {content_selector[:60]}", flush=True)
                content_ready = True
            except Exception:
                print(f"   ⚠ 平台 selector 未出现，降级到通用检测", flush=True)
                content_ready = await _wait_for_spa_content(page, timeout=5000)
        else:
            content_ready = await _wait_for_spa_content(page, timeout=spa_timeout)

        if content_ready:
            print("   ✓ DOM 内容已就绪", flush=True)
            # 等待 skeleton 消失（数据加载完成）
            await _wait_for_skeletons_gone(page, extra_timeout=8000)
            # skeleton 消失后再等 networkidle 落定
            try:
                await page.wait_for_load_state("networkidle", timeout=3000)
            except Exception:
                pass
        else:
            print("   ⚠ 超时，内容可能未完全加载，继续截图", flush=True)
            await page.wait_for_timeout(2000)

        # 1. 禁用 CSS 动画（主框架 + 所有 iframe）
        disable_anim = """
            *, *::before, *::after {
                animation-duration: 0.001s !important;
                animation-delay: 0s !important;
                transition-duration: 0.001s !important;
                transition-delay: 0s !important;
            }
        """
        await page.add_style_tag(content=disable_anim)
        for frame in page.frames[1:]:
            try:
                await frame.add_style_tag(content=disable_anim)
            except Exception:
                pass

        # 1.5 展开 SPA 内部可滚动容器（height:100vh overflow:auto/scroll → height:auto）
        expand_js = """
            () => {
                const expandDoc = (doc, win) => {
                    let maxH = 0;
                    doc.querySelectorAll('*').forEach(el => {
                        const s = win.getComputedStyle(el);
                        const overflow = s.overflow + s.overflowY;
                        const isScrollable = overflow.includes('auto') || overflow.includes('scroll');
                        const h = el.scrollHeight;
                        if (isScrollable && h > win.innerHeight * 0.5) {
                            el.style.setProperty('height', h + 'px', 'important');
                            el.style.setProperty('max-height', 'none', 'important');
                            el.style.setProperty('overflow', 'visible', 'important');
                            if (h > maxH) maxH = h;
                        }
                    });
                    return maxH;
                };
                const mainH = expandDoc(document, window);
                document.querySelectorAll('iframe').forEach(iframe => {
                    try {
                        const iwin = iframe.contentWindow;
                        const idoc = iframe.contentDocument;
                        const iH = expandDoc(idoc, iwin);
                        if (iH > 0) {
                            iframe.style.setProperty('height', iH + 'px', 'important');
                            iframe.style.setProperty('max-height', 'none', 'important');
                        }
                    } catch(e) {}
                });
                return mainH;
            }
        """
        expanded_h = await page.evaluate(expand_js)
        print(f"   展开容器高度: {expanded_h}px", flush=True)
        await page.wait_for_timeout(500)

        # 2. 获取真实页面高度（检查主框架和 iframe）
        page_height = await page.evaluate("""
            Math.max(
                document.body.scrollHeight,
                document.documentElement.scrollHeight,
                document.body.offsetHeight,
                document.documentElement.offsetHeight,
                ...Array.from(document.querySelectorAll('iframe')).map(f => {
                    try { return f.contentDocument.documentElement.scrollHeight || 0; } catch(e) { return 0; }
                })
            )
        """)
        print(f"   页面高度: {page_height}px", flush=True)

        # 3. 慢滚动触发懒加载（主框架 + iframe）
        scroll_js = """
            async () => {
                const scrollEl = (el) => new Promise(resolve => {
                    const total = el.scrollHeight;
                    if (total <= window.innerHeight) { resolve(); return; }
                    let current = 0;
                    const step = 300;
                    const timer = setInterval(() => {
                        el.scrollTop += step;
                        current += step;
                        if (current >= total) { clearInterval(timer); resolve(); }
                    }, 100);
                });
                const mainEl = document.scrollingElement || document.documentElement;
                await scrollEl(mainEl);
                for (const iframe of document.querySelectorAll('iframe')) {
                    try {
                        const doc = iframe.contentDocument;
                        const el = doc.scrollingElement || doc.documentElement;
                        await scrollEl(el);
                    } catch(e) {}
                }
            }
        """
        await page.evaluate(scroll_js)
        await page.wait_for_timeout(1500)

        # 4. fixed/sticky → absolute（主框架 + iframe，避免全页截图重复出现 header）
        fix_sticky_js = """
            () => {
                const selectors = [
                    'header', 'nav', 'footer',
                    '[class*="sticky"]', '[class*="fixed"]',
                    '[style*="position: fixed"]', '[style*="position:fixed"]',
                    '[style*="position: sticky"]', '[style*="position:sticky"]'
                ];
                const fixDoc = (doc) => {
                    selectors.forEach(sel => {
                        doc.querySelectorAll(sel).forEach(el => {
                            const style = window.getComputedStyle(el);
                            if (style.position === 'fixed' || style.position === 'sticky') {
                                el.style.setProperty('position', 'absolute', 'important');
                            }
                        });
                    });
                };
                fixDoc(document);
                document.querySelectorAll('iframe').forEach(iframe => {
                    try { fixDoc(iframe.contentDocument); } catch(e) {}
                });
            }
        """
        await page.evaluate(fix_sticky_js)

        # 5. 回顶部，等待渲染稳定
        await page.evaluate("""
            () => {
                window.scrollTo(0, 0);
                document.querySelectorAll('iframe').forEach(iframe => {
                    try {
                        iframe.contentDocument.documentElement.scrollTop = 0;
                    } catch(e) {}
                });
            }
        """)
        await page.wait_for_timeout(800)

        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=output_path, full_page=True, timeout=60000)

        final_height = await page.evaluate(
            "Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)"
        )
        print(f"✅ 截图保存: {output_path}  ({final_height}px 全页)", flush=True)

        await context.close()
        await browser.close()
        return output_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="竞品调研截图工具")
    parser.add_argument("url", help="目标 URL")
    parser.add_argument("output", help="输出图片路径")
    args = parser.parse_args()
    asyncio.run(screenshot_full_page(args.url, args.output))
