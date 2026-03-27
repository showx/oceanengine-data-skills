"""获取每个账号的投放项目数据"""

import asyncio
import json
import re
import time
from typing import Optional, Callable
from dataclasses import dataclass

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn
from playwright.async_api import Page

from config import RunConfig, PROMOTION_URL, API_PATTERNS, STATUS_MAP
from browser_helper import BrowserHelper
from fetch_accounts import AccountInfo

console = Console()


@dataclass
class ProjectData:
    account_id: str
    account_name: str
    project_name: str
    project_id: str
    status: str
    date: str = ""
    cost: float = 0.0
    show_cnt: int = 0
    click_cnt: int = 0
    ctr: float = 0.0
    cpm_platform: float = 0.0
    convert_cnt: int = 0
    conversion_cost: float = 0.0
    conversion_rate: float = 0.0
    deep_convert_cnt: int = 0
    deep_convert_cost: float = 0.0
    first_pay_intra_24hour_roi: float = 0.0
    attribution_game_in_app_ltv_2days: float = 0.0
    attribution_game_in_app_ltv_8days: float = 0.0
    first_pay_intra_24hour_amount: float = 0.0
    active_cnt: int = 0
    active_cost: float = 0.0
    first_pay_cost: float = 0.0
    game_pay_count: int = 0
    pay_cost: float = 0.0

    def to_dict(self) -> dict:
        return {
            "date": self.date,
            "account_id": self.account_id,
            "account_name": self.account_name,
            "project_name": self.project_name,
            "project_id": self.project_id,
            "status": STATUS_MAP.get(self.status, self.status),
            "cost": self.cost,
            "show_cnt": self.show_cnt,
            "click_cnt": self.click_cnt,
            "ctr": round(self.ctr, 2),
            "cpm_platform": round(self.cpm_platform, 2),
            "convert_cnt": self.convert_cnt,
            "conversion_cost": round(self.conversion_cost, 2),
            "conversion_rate": round(self.conversion_rate, 2),
            "deep_convert_cnt": self.deep_convert_cnt,
            "deep_convert_cost": round(self.deep_convert_cost, 2),
            "first_pay_intra_24hour_roi": round(self.first_pay_intra_24hour_roi, 4),
            "attribution_game_in_app_ltv_2days": round(self.attribution_game_in_app_ltv_2days, 4),
            "attribution_game_in_app_ltv_8days": round(self.attribution_game_in_app_ltv_8days, 4),
            "first_pay_intra_24hour_amount": round(self.first_pay_intra_24hour_amount, 4),
            "active_cnt": self.active_cnt,
            "active_cost": round(self.active_cost, 2),
            "first_pay_cost": round(self.first_pay_cost, 2),
            "game_pay_count": self.game_pay_count,
            "pay_cost": round(self.pay_cost, 2),
        }


async def fetch_all_accounts_data(
    browser: BrowserHelper,
    accounts: list[AccountInfo],
    config: RunConfig,
) -> list[ProjectData]:
    """批量获取所有账号的投放数据"""
    all_projects = []

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        console=console,
    ) as progress:
        task = progress.add_task("采集账号数据", total=len(accounts))

        for acc in accounts:
            progress.update(task, description=f"采集: {acc.account_name} ({acc.account_id})")
            try:
                projects = await fetch_single_account_data(browser, acc, config)
                all_projects.extend(projects)
                console.print(
                    f"  [green]✓[/green] {acc.account_name}: {len(projects)} 个项目"
                )
            except Exception as e:
                console.print(
                    f"  [red]✗[/red] {acc.account_name}: 获取失败 - {e}"
                )
            progress.advance(task)

    console.print(f"\n[green]共采集 {len(all_projects)} 条项目数据[/green]")
    return all_projects


def _make_step_logger(account_id: str) -> tuple[Callable[[str], None], Callable[[], None]]:
    """返回 (log_step, log_total)，每步打印相对上一段的耗时。"""
    mark = time.perf_counter()
    t_start = mark

    def log_step(msg: str) -> None:
        nonlocal mark
        now = time.perf_counter()
        ms = (now - mark) * 1000
        mark = now
        console.print(
            f"  [dim]│[/dim] [cyan]{account_id}[/cyan] [white]{msg}[/white] "
            f"[yellow]{ms:,.0f} ms[/yellow]"
        )

    def log_total() -> None:
        total = (time.perf_counter() - t_start) * 1000
        console.print(
            f"  [dim]└[/dim] [cyan]{account_id}[/cyan] [bold]本账号合计[/bold] "
            f"[magenta]{total:,.0f} ms[/magenta]"
        )

    return log_step, log_total


# (展示文案, 是否精确匹配整段文本；False 时用 filter(has_text=...))
_CUSTOM_METRIC_LABELS: tuple[tuple[str, bool], ...] = (
    ("平均千次展现费用(元)", False),
    ("激活后七日付费ROI", False),
    ("激活数", True),
    ("激活成本（元）", False),
    ("首次付费成本", True),
    ("付费次数", True),
    ("付费成本", True),
)


async def _click_unchecked_custom_metric_checkbox(
    page: Page, label: str, *, exact: bool = False
) -> None:
    """仅当存在未勾选的对应指标复选框时点击；不存在或已勾选则跳过。"""
    base = page.locator(".ovui-checkbox:not(.ovui-checkbox--checked)")
    if exact:
        checkbox = base.filter(has_text=re.compile("^" + re.escape(label) + "$"))
    else:
        checkbox = base.filter(has_text=label)
    if await checkbox.count() > 0:
        await checkbox.first.click(timeout=3000)
    else:
        console.print(f"[dim]「{label}」未找到或已勾选，跳过点击[/dim]")


async def fetch_single_account_data(
    browser: BrowserHelper,
    account: AccountInfo,
    config: RunConfig,
) -> list[ProjectData]:
    """获取单个账号的投放项目数据"""
    page = browser.page

    

    console.print(f"\n[bold cyan]━━ 开始采集账号 {account.account_id} ━━[/bold cyan]")
    log_step, log_total = _make_step_logger(account.account_id)

    browser.clear_intercepted()
    log_step("clear_intercepted（清空接口拦截）")

    start_date, end_date = config.get_date_range()
    url = f"{PROMOTION_URL}?aadvid={account.account_id}"
    await browser.navigate(url, wait_until="domcontentloaded")
    log_step("navigate 投放项目页 (domcontentloaded)")

    ## 自定义指标（按文案定位未勾选项，先 count 再 click）
    await page.locator(
        "#userDefineListButton > .oc-promotion-custom-column > div > span > .oc-popover > span > .oc-button-wrap > .ovui-button"
    ).click()
    for text, use_exact in _CUSTOM_METRIC_LABELS:
        await _click_unchecked_custom_metric_checkbox(page, text, exact=use_exact)
    await page.get_by_role("button", name="确定").click()
    await asyncio.sleep(1)

    # await asyncio.sleep(1)
    # log_step("asyncio.sleep(1) 首屏稳定")

    # await browser.dismiss_sso_login_modal()
    # log_step("dismiss_sso_login_modal")

    # await browser.dismiss_ad_promotion_modals()
    # log_step("dismiss_ad_promotion_modals")

    # await asyncio.sleep(2)
    # log_step("asyncio.sleep(2) 弹框后等待")

    # await _try_set_date_range(browser, config)
    # log_step("_try_set_date_range（日期/快捷项）")

    # browser.clear_intercepted("project_list")
    # log_step("clear_intercepted(project_list)")

    # await asyncio.sleep(1.5)
    # log_step("asyncio.sleep(1.5) 换日期后等请求")

    projects = await _try_api_project_extraction(browser, account, start_date, end_date)
    log_step("_try_api_project_extraction（等接口 JSON）")

    if projects:
        log_total()
        return projects

    console.print("[yellow]未从接口拦截到 project_list 数据[/yellow]")
    log_total()
    return projects


async def _try_api_project_extraction(
    browser: BrowserHelper,
    account: AccountInfo,
    start_date: str = "",
    end_date: str = "",
) -> list[ProjectData]:
    """从拦截的 API 响应中提取项目数据"""
    api_data = await browser.wait_for_api_response("project_list", timeout=12000)
    # console.print(f"api_data: {api_data}")
    if not api_data:
        return []

    projects = []
    try:
        data = api_data.get("data", {})
        project_list = data.get("list", data.get("projects", []))

        date_str = start_date if start_date == end_date else f"{start_date}~{end_date}"

        for item in project_list:
            stat = item.get("metrics", item)
            proj = ProjectData(
                account_id=account.account_id,
                account_name=account.account_name,
                project_name=item.get("name", item.get("project_name", "")),
                project_id=str(item.get("id", item.get("project_id", ""))),
                status=item.get("status", item.get("opt_status", "")),
                date=item.get("stat_datetime", item.get("date", date_str)),
                cost=_safe_float(stat.get("cost", stat.get("stat_cost", 0))),
                show_cnt=_safe_int(stat.get("show_cnt", stat.get("impression_cnt", 0))),
                click_cnt=_safe_int(stat.get("click_cnt", 0)),
                ctr=_safe_float(stat.get("ctr", 0)),
                cpm_platform=_safe_float(
                    stat.get(
                        "cpm_platform",
                        stat.get("avg_cpm", stat.get("cpm", stat.get("average_show_cost", 0))),
                    )
                ),
                convert_cnt=_safe_int(stat.get("convert_cnt", stat.get("convert", 0))),
                conversion_cost=_safe_float(stat.get("conversion_cost", stat.get("convert_cost", 0))),
                conversion_rate=_safe_float(stat.get("conversion_rate", stat.get("convert_rate", 0))),
                deep_convert_cnt=_safe_int(stat.get("deep_convert_cnt", 0)),
                deep_convert_cost=_safe_float(stat.get("deep_convert_cost", 0)),
                first_pay_intra_24hour_roi=_safe_float(
                    stat.get("first_pay_intra_24hour_roi", stat.get("pay_roi", stat.get("roi", 0)))
                ),
                attribution_game_in_app_ltv_2days=_safe_float(
                    stat.get(
                        "attribution_game_in_app_ltv_2days",
                        stat.get("pay_roi_1d", stat.get("active_pay_roi_1d", 0)),
                    )
                ),
                attribution_game_in_app_ltv_8days=_safe_float(
                    stat.get(
                        "attribution_game_in_app_ltv_8days",
                        stat.get("pay_roi_7d", stat.get("active_pay_roi_7d", 0)),
                    )
                ),
                first_pay_intra_24hour_amount=_safe_float(
                    stat.get(
                        "first_pay_intra_24hour_amount",
                        stat.get("pay_roi_24h", stat.get("first_pay_roi_24h", 0)),
                    )
                ),
                active_cnt=_safe_int(stat.get("active_cnt", stat.get("active", 0))),
                active_cost=_safe_float(stat.get("active_cost", 0)),
                first_pay_cost=_safe_float(stat.get("first_pay_cost", stat.get("first_order_cost", 0))),
                game_pay_count=_safe_int(
                    stat.get(
                        "game_pay_count",
                        stat.get("pay_count", stat.get("pay_cnt", stat.get("total_pay_count", 0))),
                    )
                ),
                pay_cost=_safe_float(stat.get("pay_cost", stat.get("in_app_pay_cost", 0))),
            )
            projects.append(proj)
    except Exception as e:
        console.print(f"[red]解析项目 API 数据失败: {e}[/red]")

    return projects


async def _try_next_page(browser: BrowserHelper) -> bool:
    """尝试翻到下一页"""
    page = browser.page
    try:
        next_btn = await page.query_selector(
            '[class*="next"]:not([class*="disabled"]):not([disabled]), '
            'button[aria-label="Next"], '
            '[class*="pagination"] li:last-child:not([class*="disabled"]) a'
        )
        if next_btn:
            await next_btn.click()
            await asyncio.sleep(2)
            return True
    except Exception:
        pass
    return False


def _safe_float(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace("¥", "").replace("￥", "").replace("%", "").strip()
        try:
            return float(cleaned)
        except ValueError:
            return 0.0
    return 0.0


def _safe_int(value) -> int:
    return int(_safe_float(value))


def _quick_labels_for_config(config: RunConfig) -> list[str]:
    """按 CLI 的 date-range / days 生成优先尝试的快捷文案（与巨量报表侧栏一致）。"""
    if config.days is not None:
        d = config.days
        if d <= 1:
            return ["今天", "今日"]
        if d <= 3:
            return ["最近3天", "近3天", "过去3天"]
        if d <= 7:
            return ["最近7天", "近7天", "近7日", "过去7天"]
        if d <= 15:
            return ["最近15天", "最近14天", "近14天", "过去14天"]
        return ["最近30天", "近30天", "近30日", "过去30天"]

    dr = config.date_range
    if dr == "today":
        return ["今天", "今日"]
    if dr == "yesterday":
        return ["昨天", "昨日"]
    if dr == "last3days":
        return ["最近3天", "近3天", "过去3天"]
    if dr == "last7days":
        return ["最近7天", "近7天", "近7日", "过去7天"]
    if dr == "last14days":
        # 巨量侧栏多为「最近15天」，与 last14days 接近，优先点 15 天
        return ["最近15天", "最近14天", "近14天", "过去14天"]
    if dr == "last30days":
        return ["最近30天", "近30天", "近30日", "过去30天"]
    if dr == "custom":
        return []
    return ["今天", "今日"]


async def _date_panel_is_open(page) -> bool:
    """时间控件是否已展开：类名各版本不一致，用侧栏快捷词「今天」等辅助判断。"""
    panel_sel = (
        ".ant-picker-dropdown, [class*='picker-dropdown'], [class*='Picker-dropdown'], "
        "[class*='calendar-popup'], [class*='Calendar-popup'], [class*='date-panel'], "
        "[class*='range-panel'], [class*='time-panel'], [class*='DatePicker'], "
        "[class*='preset'], [class*='Preset']"
    )
    try:
        if await page.locator(panel_sel).first.is_visible(timeout=400):
            return True
    except Exception:
        pass
    for marker in ("今天", "昨天", "最近7天", "最近15天"):
        try:
            if await page.get_by_text(marker, exact=True).first.is_visible(timeout=300):
                return True
        except Exception:
            continue
    return False


async def _open_date_range_picker(page) -> bool:
    """先点开时间/日期控件，快捷项一般在下拉面板里，不点开永远切不了。"""
    if await _date_panel_is_open(page):
        return True

    panel_sel = (
        ".ant-picker-dropdown, [class*='picker-dropdown'], [class*='Picker-dropdown'], "
        "[class*='calendar-popup'], [class*='Calendar-popup'], [class*='date-panel'], "
        "[class*='range-panel'], [class*='time-panel']"
    )

    async def _panel_visible() -> bool:
        try:
            return await page.locator(panel_sel).first.is_visible(timeout=500)
        except Exception:
            return False

    # A: 点常见 RangePicker / 日期筛选容器（优先点外层，避免只读 input 无法 fill）
    for sel in (
        ".ant-picker-range",
        ".ant-picker",
        "[class*='RangePicker']",
        "[class*='range-picker']",
        "[class*='DatePicker']",
        "[class*='date-picker']",
        "[class*='TimeRange']",
        "[class*='time-range']",
        "[class*='filter'] [class*='date']",
        "[class*='report'] [class*='date']",
    ):
        try:
            loc = page.locator(sel).first
            if await loc.count() < 1:
                continue
            await loc.click(timeout=2500)
            await asyncio.sleep(0.35)
            if await _panel_visible():
                return True
        except Exception:
            continue

    # B: 点「统计时间」「日期」等文案旁的可点区域
    for txt in ("统计时间", "数据时间", "日期范围", "时间范围", "报表时间", "投放时间"):
        try:
            await page.get_by_text(txt, exact=False).first.click(timeout=2000)
            await asyncio.sleep(0.35)
            if await _panel_visible():
                return True
        except Exception:
            continue

    # C: 点击展示为「yyyy-MM-dd ~ yyyy-MM-dd」样式的区域
    opened = await page.evaluate("""() => {
        const re = /\\d{4}[-/.年]\\d{1,2}[-/.月]?\\d{0,2}/;
        const nodes = document.querySelectorAll('div, span, button, section, label');
        for (const n of nodes) {
            const t = (n.innerText || '').trim().replace(/\\s+/g, ' ');
            if (t.length < 10 || t.length > 80) continue;
            if (!re.test(t)) continue;
            if (!(t.includes('~') || t.includes('至') || t.includes('-') || t.includes('—'))) continue;
            const clickEl = n.closest('[class*="picker"], [class*="Picker"], [class*="filter"], button') || n;
            if (clickEl && clickEl.getBoundingClientRect().width > 20) {
                clickEl.click();
                return true;
            }
        }
        return false;
    }""")
    if opened:
        await asyncio.sleep(0.5)
        if await _panel_visible() or await _date_panel_is_open(page):
            return True

    return await _date_panel_is_open(page)


async def _click_date_quick_label(page, label: str) -> bool:
    """在已展开的面板内点击左侧快捷项，优先缩在 dropdown 内避免点到表头重复文案。"""
    # container = page.locator(
    #     ".ant-picker-dropdown, [class*='picker-dropdown'], [class*='Picker-dropdown'], "
    #     "[class*='preset'], [class*='Preset'], [class*='shortcut'], [class*='panel']"
    # )
    # try:
    #     if await container.count() > 0:
    #         await container.first.get_by_text(label, exact=True).first.click(timeout=2000)
    #         return True
    # except Exception:
    #     pass
    try:
        await page.get_by_text(label, exact=True).first.click(timeout=2000)
        return True
    except Exception:
        return False


async def _try_set_date_range(browser: BrowserHelper, config: RunConfig):
    """先打开时间控件，再在面板内点「今天 / 最近7天」等快捷项。"""
    page = browser.page
    start_date, end_date = config.get_date_range()
    try:
        opened = await _open_date_range_picker(page)
        panel_open = await _date_panel_is_open(page)
        # if not opened and not panel_open:
        #     console.print("[yellow]未检测到已展开的日期面板，尝试再点一次日期输入区…[/yellow]")
        #     await asyncio.sleep(0.5)
        #     opened = await _open_date_range_picker(page)
        #     panel_open = await _date_panel_is_open(page)

        # if not panel_open:
        #     console.print("[yellow]仍无法确认时间控件已展开[/yellow]")
        #     console.print(
        #         "[dim]将使用页面当前时间范围；若已手动打开面板，可忽略本提示[/dim]"
        #     )
        # else:
        #     console.print("[dim]已检测到日期面板，尝试选择快捷日期…[/dim]")

        # await asyncio.sleep(0.3)

        labels = _quick_labels_for_config(config)
        if config.date_range == "custom" and start_date and end_date:
            console.print(
                "[dim]custom 范围需在面板内手动选起止日；脚本无法可靠点日历格子[/dim]"
            )

        for label in labels:
            try:
                if await _click_date_quick_label(page, label):
                    await asyncio.sleep(0.4)
                    # 巨量多数选完即生效、无「确定」；勿用长 timeout 全页找按钮，会卡住
                    # for ok in ("确定", "确认"):
                    #     try:
                    #         await page.get_by_text(ok, exact=True).first.click(timeout=350)
                    #         await asyncio.sleep(0.2)
                    #         break
                    #     except Exception:
                    #         continue
                    # # 收起日期面板，避免遮罩挡住列表与后续点击
                    # for _ in range(4):
                    #     if not await _date_panel_is_open(page):
                    #         break
                    #     await page.keyboard.press("Escape")
                    #     await asyncio.sleep(0.2)
                    # await asyncio.sleep(1.2)
                    # return
            except Exception:
                continue

        console.print(
            "[dim]面板内未匹配到快捷项，使用页面当前时间范围；custom 请手动选日期[/dim]"
        )
    except Exception as e:
        console.print(f"[dim]设置日期范围跳过: {e}[/dim]")
