"""从巨量引擎账号管理页面获取有消耗的账号列表"""

import asyncio
import json
from typing import Optional
from dataclasses import dataclass

from rich.console import Console
from rich.table import Table

from config import RunConfig, ACCOUNT_MANAGE_URL, API_PATTERNS
from browser_helper import BrowserHelper

console = Console()


@dataclass
class AccountInfo:
    account_id: str
    account_name: str
    advertiser_remark: str
    cost: float
    status: str
    company_name: str = ""
    balance: float = 0.0


async def fetch_accounts(browser: BrowserHelper, config: RunConfig) -> list[AccountInfo]:
    """获取有消耗的账号列表"""
    await browser.setup_api_interception(API_PATTERNS)

    url = f"{ACCOUNT_MANAGE_URL}?ebpid={config.ebpid}"
    await browser.navigate(url)
    await asyncio.sleep(2)
    await browser.dismiss_sso_login_modal()

    # 仅在整页跳转到 passport 等时才阻塞等待；弹层登录不再误判
    if await browser.is_explicit_login_page():
        success = await browser.wait_for_login()
        if not success:
            raise RuntimeError("未能登录巨量引擎，请检查账号状态")
        await browser.navigate(url)
        await asyncio.sleep(2)

    # await asyncio.sleep(2)

    accounts = await _try_api_extraction(browser)
    if accounts:
        return accounts

    console.print("[yellow]API 拦截未获取到账号列表数据[/yellow]")
    return []


def _page_meta_from_api(api_data: dict) -> tuple[Optional[int], Optional[int], Optional[int], int]:
    """从 get_account_list 响应解析 (total, page, page_size, raw_list_len)。"""
    d = api_data.get("data") or {}
    if not isinstance(d, dict):
        return None, None, None, 0
    raw_list = d.get("list", d.get("accounts", []))
    raw_len = len(raw_list) if isinstance(raw_list, list) else 0

    total = d.get("total")
    page = d.get("page") or d.get("page_no") or d.get("current")
    page_size = d.get("page_size") or d.get("limit") or d.get("size")

    for key in ("pagination", "page_info"):
        pi = d.get(key)
        if isinstance(pi, dict):
            if total is None:
                total = pi.get("total") or pi.get("total_count")
            if page is None:
                page = pi.get("page") or pi.get("page_no") or pi.get("current")
            if page_size is None:
                page_size = pi.get("page_size") or pi.get("limit") or pi.get("size")

    if page is not None:
        try:
            page = int(page)
        except (TypeError, ValueError):
            page = None
    if page_size is not None:
        try:
            page_size = int(page_size)
        except (TypeError, ValueError):
            page_size = None
    if total is not None:
        try:
            total = int(total)
        except (TypeError, ValueError):
            total = None

    return total, page, page_size, raw_len


def _api_indicates_more_pages(api_data: dict) -> Optional[bool]:
    """若响应含完整分页信息则返回是否还有下一页；无法判断时返回 None。"""
    total, page, page_size, _ = _page_meta_from_api(api_data)
    if total is None or page is None or page_size is None or page_size <= 0:
        return None
    return page * page_size < total


def _parse_account_items_from_response(api_data: dict) -> list[AccountInfo]:
    """解析单次 account_list 响应中的账号行（含消耗过滤）。"""
    accounts: list[AccountInfo] = []
    data = api_data.get("data", {})
    account_list = data.get("list", data.get("accounts", []))
    if not isinstance(account_list, list):
        return accounts

    for item in account_list:
        if not isinstance(item, dict):
            continue
        metrics = item.get("metrics", {})
        cost = _extract_number(metrics.get("stat_cost", 0))
        if cost <= 0:
            continue

        _name = item.get("advertiser_name", "")
        _remark = item.get("advertiser_remark", "")
        _st = item.get("advertiser_status", "")
        acc = AccountInfo(
            account_id=str(item.get("advertiser_id", "")),
            account_name=str(_name) if _name is not None else "",
            advertiser_remark=str(_remark) if _remark is not None else "",
            cost=cost,
            status=str(_st) if _st is not None else "",
            company_name=item.get("group_name_full_path", ""),
            balance=_extract_number(metrics.get("stat_total_balance", 0)),
        )
        accounts.append(acc)
    return accounts


async def _try_click_fetch_accounts_button(browser: BrowserHelper) -> None:
    """账号管理页底部「获取账号」等按钮，存在则点击以拉取列表。"""
    page = browser.page
    try:
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(0.4)
        for name in ("获取账号", "刷新", "查询"):
            try:
                btn = page.get_by_role("button", name=name, exact=True).first
                if await btn.is_visible(timeout=800):
                    await btn.click()
                    await asyncio.sleep(1.2)
                    return
            except Exception:
                continue
    except Exception:
        pass


async def _try_next_account_list_page(browser: BrowserHelper) -> bool:
    """点击账号列表分页「下一页」（通用选择器）。"""
    page = browser.page
    try:
        nxt = page.locator(".ovui-icon.ovui-page-turner__next-icon > svg").first
        if await nxt.is_visible(timeout=600):
            await nxt.click()
            await asyncio.sleep(1.5)
            return True
    except Exception:
        console.print(f"没找到下一页按钮nxt: {nxt}")
        pass
    return False


async def _try_api_extraction(browser: BrowserHelper) -> list[AccountInfo]:
    """从拦截的 API 响应中提取账号列表（含多页）。"""
    # await _try_click_fetch_accounts_button(browser)

    api_data = await browser.wait_for_api_response("account_list", timeout=15000)
    # if not api_data:
    #     return []

    merged: dict[str, AccountInfo] = {}

    def merge_batch(data: dict):
        for acc in _parse_account_items_from_response(data):
            if acc.account_id:
                merged[acc.account_id] = acc

    try:
        merge_batch(api_data)
        total, page, page_size, raw_len = _page_meta_from_api(api_data)
        if total is not None and page is not None and page_size is not None:
            console.print(
                f"[dim]账号列表分页: 第 {page} 页, 每页 {page_size}, 共 {total} 条[/dim]"
            )

        max_pages = 200
        for _ in range(max_pages):
            more = _api_indicates_more_pages(api_data)
            console.print(f"more: {more}")
            if more is False:
                break
            if more is None:
                if raw_len == 0:
                    break
                browser.clear_intercepted("account_list")
                if not await _try_next_account_list_page(browser):
                    break
            else:
                browser.clear_intercepted("account_list")
                if not await _try_next_account_list_page(browser):
                    break

            api_data = await browser.wait_for_api_response("account_list", timeout=15000)
            if not api_data:
                break
            merge_batch(api_data)
            total, page, page_size, raw_len = _page_meta_from_api(api_data)

        accounts = list(merged.values())
        console.print(f"[green]从 API 获取到 {len(accounts)} 个有消耗账号（已合并分页）[/green]")
    except Exception as e:
        console.print(f"[red]解析 API 数据失败: {e}[/red]")
        return list(merged.values()) if merged else []

    return list(merged.values())


def _extract_number(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace("¥", "").replace("￥", "").strip()
        try:
            return float(cleaned)
        except ValueError:
            return 0.0
    return 0.0


def print_accounts_table(accounts: list[AccountInfo]):
    """以表格形式打印账号列表"""
    table = Table(title="有消耗账号列表")
    table.add_column("账号ID", style="cyan")
    table.add_column("账号名称", style="white")
    table.add_column("备注", style="white")
    table.add_column("消耗", style="red", justify="right")
    table.add_column("余额", style="green", justify="right")
    table.add_column("状态", style="yellow")

    for acc in accounts:
        c = _extract_number(acc.cost)
        b = _extract_number(acc.balance)
        table.add_row(
            str(acc.account_id),
            str(acc.account_name),
            str(acc.advertiser_remark),
            f"¥{c:,.2f}",
            f"¥{b:,.2f}",
            str(acc.status),
        )

    console.print(table)
