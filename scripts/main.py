"""巨量引擎数据采集主入口"""

import asyncio
import argparse
import sys
from pathlib import Path

# Windows 控制台默认 GBK，避免 Rich/异常信息含特殊字符时崩溃
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
from datetime import datetime

from rich.console import Console

from config import RunConfig, OUTPUT_DIR
from browser_helper import BrowserHelper
from fetch_accounts import fetch_accounts, print_accounts_table
from fetch_account_data import fetch_all_accounts_data
from export_and_analyze import export_to_excel, analyze_data, print_analysis_to_console

console = Console()


def parse_args() -> RunConfig:
    parser = argparse.ArgumentParser(
        description="巨量引擎广告投放数据自动采集工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python main.py --ebpid xx
  python main.py --ebpid xx --date-range today
  python main.py --ebpid xx --date-range last7days
  python main.py --ebpid xx --days 3
  python main.py --ebpid xx --date-range custom --start-date 2026-03-01 --end-date 2026-03-26
  python main.py --ebpid xx --output my_report.xlsx
        """,
    )
    parser.add_argument("--ebpid", required=True, help="巨量引擎 EBP ID")
    parser.add_argument(
        "--date-range",
        choices=["today", "yesterday", "last3days", "last7days", "last14days", "last30days", "custom"],
        default="today",
        help="日期范围 (默认: today)",
    )
    parser.add_argument("--days", type=int, help="最近N天 (例: --days 3 表示最近3天，优先级高于 --date-range)")
    parser.add_argument("--start-date", help="开始日期 (YYYY-MM-DD), --date-range=custom 时使用")
    parser.add_argument("--end-date", help="结束日期 (YYYY-MM-DD), --date-range=custom 时使用")
    parser.add_argument(
        "--output",
        default=str(OUTPUT_DIR / f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"),
        help="输出 Excel 文件路径",
    )
    parser.add_argument("--chrome-profile", help="Chrome 用户数据目录路径")
    parser.add_argument("--headless", action="store_true", help="无头模式运行（不显示浏览器）")
    parser.add_argument("--export-only", action="store_true", help="只导出不分析")
    parser.add_argument("--timeout", type=int, default=30000, help="页面加载超时(ms)")

    args = parser.parse_args()

    config = RunConfig(
        ebpid=args.ebpid,
        date_range=args.date_range,
        days=args.days,
        start_date=args.start_date,
        end_date=args.end_date,
        output_path=args.output,
        headless=args.headless,
        timeout=args.timeout,
    )
    if args.chrome_profile:
        config.chrome_profile = args.chrome_profile

    return config


async def run(config: RunConfig):
    console.print("\n[bold blue]═══ 巨量引擎数据采集工具 ═══[/bold blue]\n")
    start_date, end_date = config.get_date_range()
    date_display = f"{start_date}" if start_date == end_date else f"{start_date} ~ {end_date}"

    console.print(f"  EBP ID:   {config.ebpid}")
    console.print(f"  日期范围: {date_display}")
    console.print(f"  输出文件: {config.output_path}")
    console.print(f"  无头模式: {'是' if config.headless else '否'}")
    console.print()

    browser = BrowserHelper(config)

    try:
        # 1. 启动浏览器
        console.print("[bold]第 1 步: 启动浏览器...[/bold]")
        await browser.start()
        console.print("[green]浏览器已启动[/green]\n")

        # 2. 获取有消耗的账号列表
        console.print("[bold]第 2 步: 获取有消耗账号列表...[/bold]")
        accounts = await fetch_accounts(browser, config)

        if not accounts:
            console.print("[red]未找到有消耗的账号，请检查：[/red]")
            console.print("  1. 是否已登录巨量引擎")
            console.print("  2. EBP ID 是否正确")
            console.print("  3. 选择的日期范围是否有数据")
            return

        print_accounts_table(accounts)
        console.print()

        # 3. 批量获取每个账号的投放数据
        console.print("[bold]第 3 步: 采集各账号投放数据...[/bold]")
        all_projects = await fetch_all_accounts_data(browser, accounts, config)

        if not all_projects:
            console.print("[red]未采集到项目数据[/red]")
            return

        # 4. 导出 Excel
        console.print(f"\n[bold]第 4 步: 导出 Excel...[/bold]")
        projects_dicts = [p.to_dict() for p in all_projects]
        output_file = export_to_excel(projects_dicts, config.output_path)

        # 5. 数据分析
        if not config.headless:
            console.print(f"\n[bold]第 5 步: 数据分析...[/bold]")
            report = analyze_data(projects_dicts)
            print_analysis_to_console(report)

            report_path = Path(config.output_path).with_suffix(".txt")
            report_path.write_text(report, encoding="utf-8")
            console.print(f"[green]分析报告已保存到:[/green] {report_path}")

        console.print(f"\n[bold green]采集完成！[/bold green]")
        console.print(f"  Excel 文件: {output_file}")
        console.print(f"  账号数量: {len(accounts)}")
        console.print(f"  项目数量: {len(all_projects)}")

    except KeyboardInterrupt:
        console.print("\n[yellow]用户中断操作[/yellow]")
    except Exception as e:
        try:
            console.print(f"\n[red]运行出错: {e}[/red]")
        except UnicodeEncodeError:
            print("运行出错:", repr(e), file=sys.stderr)
        raise
    finally:
        await browser.close()
        try:
            console.print("[dim]浏览器已关闭[/dim]")
        except UnicodeEncodeError:
            print("浏览器已关闭", file=sys.stderr)


def main():
    config = parse_args()
    asyncio.run(run(config))


if __name__ == "__main__":
    main()
