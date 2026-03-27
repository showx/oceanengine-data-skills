"""Playwright 浏览器自动化工具"""

import asyncio
import json
from pathlib import Path
from typing import Optional, Callable, Any

from playwright.async_api import async_playwright, Browser, BrowserContext, Page
from rich.console import Console

from config import RunConfig

console = Console()


def _cleanup_chrome_singleton_locks(profile_dir: Path) -> None:
    """Chrome 异常退出后可能残留锁文件，导致下次 launch_persistent 立即 exit 21。"""
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile"):
        p = profile_dir / name
        if p.is_file():
            try:
                p.unlink()
            except OSError:
                pass


class BrowserHelper:
    """管理 Playwright 浏览器实例，支持持久化登录态"""

    def __init__(self, config: RunConfig):
        self.config = config
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._intercepted_responses: dict[str, list] = {}

    async def start(self) -> Page:
        profile_dir = Path(self.config.chrome_profile)
        profile_dir.mkdir(parents=True, exist_ok=True)
        _cleanup_chrome_singleton_locks(profile_dir)

        self._playwright = await async_playwright().start()
        self._browser = None
        self._context = None

        launch_kwargs = dict(
            user_data_dir=str(profile_dir),
            headless=self.config.headless,
            viewport={"width": 1920, "height": 1080},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )

        has_chrome = self._find_system_chrome() is not None
        last_err: Optional[Exception] = None

        for mode in ("chrome_channel", "bundled"):
            try:
                if mode == "chrome_channel" and has_chrome:
                    console.print("[dim]使用 channel=chrome 持久化启动[/dim]")
                    self._context = await self._playwright.chromium.launch_persistent_context(
                        **launch_kwargs, channel="chrome"
                    )
                elif mode == "bundled":
                    console.print("[dim]使用 Playwright Chromium 持久化启动[/dim]")
                    self._context = await self._playwright.chromium.launch_persistent_context(**launch_kwargs)
                else:
                    continue
                break
            except Exception as e:
                last_err = e
                self._context = None
                continue

        if self._context is None:
            console.print(
                "[yellow]持久化启动失败（常见：用户数据目录被锁/残留 SingletonLock），"
                "改用普通会话 + storage_state 保存登录态[/yellow]"
            )
            try:
                ctx_args: dict = dict(
                    viewport={"width": 1920, "height": 1080},
                    locale="zh-CN",
                    timezone_id="Asia/Shanghai",
                )
                sp = getattr(self.config, "storage_state_path", None)
                if sp:
                    state_path = Path(sp)
                    if state_path.exists():
                        ctx_args["storage_state"] = str(state_path)
                        console.print(f"[dim]已加载登录态: {state_path}[/dim]")

                launch_args = [
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                ]
                if has_chrome:
                    self._browser = await self._playwright.chromium.launch(
                        headless=self.config.headless,
                        channel="chrome",
                        args=launch_args,
                    )
                else:
                    self._browser = await self._playwright.chromium.launch(
                        headless=self.config.headless,
                        args=launch_args,
                    )
                self._context = await self._browser.new_context(**ctx_args)
            except Exception as e:
                if self._playwright:
                    await self._playwright.stop()
                    self._playwright = None
                raise last_err if last_err else e

        if self._context.pages:
            self._page = self._context.pages[0]
        else:
            self._page = await self._context.new_page()

        return self._page

    async def setup_api_interception(self, patterns: dict[str, str]):
        """设置 API 响应拦截，用于捕获前端请求的数据"""
        for key, pattern in patterns.items():
            self._intercepted_responses[key] = []

        async def handle_response(response):
            url = response.url
            for key, pattern in patterns.items():
                clean = pattern.replace("**/", "").replace("*", "")
                if clean in url:
                    try:
                        body = await response.json()
                        self._intercepted_responses[key].append(body)
                    except Exception:
                        pass

        self._page.on("response", handle_response)

    def get_intercepted(self, key: str) -> list:
        return self._intercepted_responses.get(key, [])

    def clear_intercepted(self, key: Optional[str] = None):
        if key:
            self._intercepted_responses[key] = []
        else:
            for k in self._intercepted_responses:
                self._intercepted_responses[k] = []

    async def navigate(self, url: str, wait_until: str = "domcontentloaded"):
        """打开 URL。默认 domcontentloaded：巨量等 SPA 若用 networkidle 会等很久（长连接/轮询永不 idle）。"""
        console.print(f"[cyan]导航到:[/cyan] {url}")
        await self._page.goto(url, wait_until=wait_until, timeout=self.config.timeout)

    async def _dismiss_marketing_splash_modal(self) -> bool:
        """关闭「巨量营销 / 巨量广告」等全屏宣传弹窗（火箭图、立即体验），优先点右上角关闭，不点「立即体验」。"""
        page = self._page
        has_modal = False
        for marker in ("巨量营销", "关注内容和经营", "巨量广告"):
            try:
                loc = page.get_by_text(marker, exact=False)
                if await loc.count() < 1:
                    continue
                if await loc.first.is_visible(timeout=300):
                    has_modal = True
                    break
            except Exception:
                continue
        if not has_modal:
            return False

        console.print("[dim]检测到巨量营销类弹窗，尝试关闭…[/dim]")
        # 弹窗内右上角关闭（圆形 X）
        for sel in (
            "[class*='modal'] [class*='close'], [class*='Modal'] [class*='close'], "
            "[class*='modal'] [class*='Close'], [class*='dialog'] [class*='close'], "
            "[class*='modal'] button[class*='close'], [class*='Drawer'] [class*='close'], "
            "[class*='popup'] [class*='close'], [class*='overlay'] [class*='close']",
            "[class*='modal'] [class*='icon-close'], [class*='modal'] [class*='IconClose']",
            "button[aria-label*='关闭'], [aria-label*='关闭']",
        ):
            try:
                await page.locator(sel).first.click(timeout=900)
                await asyncio.sleep(0.35)
                return True
            except Exception:
                continue
        # 在包含文案的遮罩内找小尺寸关闭按钮
        try:
            clicked = await page.evaluate("""() => {
                const markers = ['巨量营销', '关注内容和经营', '让营销更简单'];
                const roots = document.querySelectorAll('div, section, dialog, [role="dialog"]');
                for (const root of roots) {
                    const txt = root.innerText || '';
                    if (txt.length < 20 || txt.length > 2000) continue;
                    if (!markers.some(m => txt.includes(m))) continue;
                    const candidates = root.querySelectorAll(
                        'button, [role="button"], [class*="close"], [class*="Close"], svg'
                    );
                    for (const c of candidates) {
                        const r = c.getBoundingClientRect();
                        if (r.width <= 0 || r.height <= 0) continue;
                        if (r.width < 56 && r.height < 56 && r.top < 200) {
                            c.click();
                            return true;
                        }
                    }
                }
                return false;
            }""")
            if clicked:
                await asyncio.sleep(0.35)
                return True
        except Exception:
            pass
        try:
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.3)
            return True
        except Exception:
            pass
        return False

    async def dismiss_ad_promotion_modals(self) -> None:
        """关闭 ad.oceanengine.com 投放管理页的新手引导/气泡（否则会挡住列表，接口与表格不加载）。

        常见：「推广架构升级」引导、「跳过」「下一步」；「巨量营销」全屏弹窗。
        """
        page = self._page
        console.print("[dim]关闭投放页引导/弹框…[/dim]")
        for _ in range(4):
            if await self._dismiss_marketing_splash_modal():
                await asyncio.sleep(0.25)
        idle = 0
        for idx in range(18):
            if idx % 4 == 0:
                await self._dismiss_marketing_splash_modal()
            clicked = False
            for label in (
                "跳过",
                "知道了",
                "我知道了",
                "暂不查看",
                "不再提示",
                "关闭",
            ):
                try:
                    await page.get_by_text(label, exact=True).first.click(timeout=700)
                    clicked = True
                    idle = 0
                    await asyncio.sleep(0.35)
                    break
                except Exception:
                    continue
            if clicked:
                continue
            try:
                await page.get_by_text("下一步", exact=True).first.click(timeout=700)
                idle = 0
                await asyncio.sleep(0.35)
                continue
            except Exception:
                pass
            try:
                await page.get_by_role("button", name="下一步").first.click(timeout=600)
                idle = 0
                await asyncio.sleep(0.35)
                continue
            except Exception:
                pass
            try:
                await page.locator(
                    "[class*='guide'] button, [class*='tour'] button, "
                    "[class*='popover'] [class*='close'], [class*='tooltip'] [class*='close']"
                ).first.click(timeout=500)
                idle = 0
                await asyncio.sleep(0.3)
                continue
            except Exception:
                pass
            try:
                await page.locator(
                    "[class*='modal'] [class*='close'], [class*='Modal'] [class*='Close'], "
                    "[class*='drawer'] [class*='close'], button[aria-label*='关闭']"
                ).first.click(timeout=500)
                idle = 0
                await asyncio.sleep(0.3)
                continue
            except Exception:
                pass
            try:
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.2)
            except Exception:
                pass
            idle += 1
            if idle >= 3:
                break
        await asyncio.sleep(0.6)

    async def wait_for_selector(self, selector: str, timeout: Optional[int] = None):
        t = timeout or self.config.timeout
        return await self._page.wait_for_selector(selector, timeout=t)

    async def wait_for_api_response(self, key: str, timeout: int = 15000) -> Optional[dict]:
        """等待特定 API 响应被拦截"""
        elapsed = 0
        interval = 500
        while elapsed < timeout:
            responses = self.get_intercepted(key)
            if responses:
                return responses[-1]
            await asyncio.sleep(interval / 1000)
            elapsed += interval
        return None

    async def scroll_to_bottom(self):
        await self._page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(1)

    async def get_table_data(self, table_selector: str = "table") -> list[dict]:
        """从页面表格中提取数据"""
        return await self._page.evaluate(f"""
            () => {{
                const table = document.querySelector('{table_selector}');
                if (!table) return [];
                const headers = [...table.querySelectorAll('thead th')].map(th => th.innerText.trim());
                const rows = [...table.querySelectorAll('tbody tr')];
                return rows.map(row => {{
                    const cells = [...row.querySelectorAll('td')];
                    const obj = {{}};
                    cells.forEach((cell, i) => {{
                        if (headers[i]) obj[headers[i]] = cell.innerText.trim();
                    }});
                    return obj;
                }});
            }}
        """)

    async def is_explicit_login_page(self) -> bool:
        """是否为明确的登录/授权页（整页跳转），而非业务页内的登录弹窗。

        巨量业务页上常出现 SSO 登录**弹层**（带密码框），若用密码框判断会误判为「未登录」，
        导致 wait_for_login 死循环或反复提示。巨量域名下**仅以 URL** 判定整页登录。
        """
        try:
            return await self._page.evaluate("""() => {
                const u = location.href.toLowerCase();
                const h = location.hostname;
                if (h.includes('oceanengine.com') || h.includes('bytedance.com')) {
                    if (u.includes('passport') || u.includes('/login') || u.includes('signin') ||
                        u.includes('authorize') || u.includes('/cas')) return true;
                    return false;
                }
                if (u.includes('passport') || u.includes('/login') || u.includes('signin') ||
                    u.includes('sso') || u.includes('authorize') || u.includes('/cas')) return true;
                const pwd = document.querySelector('input[type="password"]');
                if (!pwd) return false;
                const st = window.getComputedStyle(pwd);
                const r = pwd.getBoundingClientRect();
                const visible = r.width > 8 && r.height > 8 && st.visibility !== 'hidden' &&
                    st.display !== 'none' && parseFloat(st.opacity || '1') > 0.1;
                if (!visible) return false;
                const inForm = pwd.closest('form, [class*="login"], [class*="Login"], [class*="sign"]');
                return !!(inForm || document.querySelector('button[type="submit"], input[type="submit"]'));
            }""")
        except Exception:
            return False

    async def check_login_status(self) -> bool:
        """检查是否已登录巨量引擎业务端。

        旧逻辑用 [class*="login"] 会误判（已登录页也常含 login 文案/类名），
        且头像选择器与巨量 UI 不一致。改为：非登录页 + 业务域名即视为已登录。
        """
        try:
            if await self.is_explicit_login_page():
                return False
            url = self._page.url.lower()
            if "oceanengine.com" in url or "bytedance.com" in url:
                return True
            return False
        except Exception:
            return False

    async def wait_for_login(self, max_wait: int = 120):
        """仅在 URL 为整页登录/授权时调用；业务页请勿依赖本方法处理弹窗登录。"""
        console.print("[yellow]检测到整页登录/授权，请在浏览器中完成登录...[/yellow]")
        for i in range(max_wait):
            if await self.check_login_status():
                console.print("[green]登录成功！[/green]")
                return True
            await asyncio.sleep(1)
            if i % 20 == 19:
                console.print(f"[yellow]已等待 {i+1} 秒...[/yellow]")
        console.print("[red]等待登录超时[/red]")
        return False

    async def dismiss_sso_login_modal(self) -> None:
        """关闭业务页上的登录/验证弹层（非整页跳转），避免挡住操作。"""
        page = self._page
        for _ in range(6):
            hit = False
            # 不点「取消」以免误关需完成的登录；优先关遮罩/右上角关闭
            for label in ("关闭", "暂不登录", "稍后再说", "跳过"):
                try:
                    await page.get_by_text(label, exact=True).first.click(timeout=500)
                    hit = True
                    await asyncio.sleep(0.3)
                    break
                except Exception:
                    continue
            if hit:
                continue
            try:
                await page.locator(
                    "[class*='modal'] [class*='close'], [class*='dialog'] [class*='close'], "
                    "[class*='Drawer'] [class*='close'], button[aria-label*='关闭']"
                ).first.click(timeout=400)
                await asyncio.sleep(0.3)
                continue
            except Exception:
                pass
            try:
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.2)
            except Exception:
                pass
            break

    async def close(self):
        # 非持久化会话：退出前保存 Cookie，下次可免登
        if self._context and self._browser:
            sp = getattr(self.config, "storage_state_path", None)
            if sp:
                try:
                    Path(sp).parent.mkdir(parents=True, exist_ok=True)
                    await self._context.storage_state(path=sp)
                    console.print(f"[dim]已保存登录态: {sp}[/dim]")
                except Exception:
                    pass
        if self._context:
            try:
                await self._context.close()
            except Exception:
                pass
            self._context = None
        if self._browser:
            try:
                await self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._playwright:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

    @staticmethod
    def _find_system_chrome() -> Optional[str]:
        """查找系统安装的 Chrome 浏览器"""
        import platform
        candidates = []
        system = platform.system()

        if system == "Windows":
            import os
            for base in [os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("LOCALAPPDATA", "")]:
                if base:
                    candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
        elif system == "Darwin":
            candidates.append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
        else:
            candidates.extend([Path("/usr/bin/google-chrome"), Path("/usr/bin/chromium-browser"), Path("/usr/bin/chromium")])

        for path in candidates:
            if path.exists():
                return str(path)
        return None

    @property
    def page(self) -> Page:
        return self._page

    @property
    def context(self) -> BrowserContext:
        return self._context
