"""数据导出 Excel 及分析报告"""

import argparse
from pathlib import Path
from datetime import datetime

import pandas as pd
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from config import COLUMN_DISPLAY_NAMES, OUTPUT_DIR

console = Console()


def export_to_excel(projects: list[dict], output_path: str) -> str:
    """将项目数据导出为 Excel 文件"""
    if not projects:
        console.print("[yellow]没有数据可导出[/yellow]")
        return ""

    df = pd.DataFrame(projects)
    rename_map = {k: v for k, v in COLUMN_DISPLAY_NAMES.items() if k in df.columns}
    df_display = df.rename(columns=rename_map)

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(str(output), engine="xlsxwriter") as writer:
        # 汇总表：按账号聚合
        summary = _build_account_summary(df)
        summary_display = summary.rename(columns=rename_map)
        summary_display.to_excel(writer, sheet_name="账号汇总", index=False)
        _format_sheet(writer, "账号汇总", summary_display)

        # 明细表：所有项目数据
        df_display.to_excel(writer, sheet_name="项目明细", index=False)
        _format_sheet(writer, "项目明细", df_display)

        # 按账号分 sheet
        for acc_id in df["account_id"].unique():
            acc_df = df[df["account_id"] == acc_id]
            acc_name = acc_df["account_name"].iloc[0] if "account_name" in acc_df.columns else acc_id
            sheet_name = f"{acc_name[:20]}" if len(acc_name) > 20 else acc_name
            sheet_name = _sanitize_sheet_name(sheet_name)
            acc_display = acc_df.rename(columns=rename_map)
            acc_display.to_excel(writer, sheet_name=sheet_name, index=False)
            _format_sheet(writer, sheet_name, acc_display)

    console.print(f"[green]数据已导出到:[/green] {output}")
    return str(output)


def _build_account_summary(df: pd.DataFrame) -> pd.DataFrame:
    """按账号汇总数据"""
    agg_dict = {
        "cost": "sum",
        "show_cnt": "sum",
        "click_cnt": "sum",
        "convert_cnt": "sum",
        "deep_convert_cnt": "sum",
        "active": "sum",
        "game_pay_count": "sum",
    }
    available_agg = {k: v for k, v in agg_dict.items() if k in df.columns}
    if not available_agg:
        return df.groupby(["account_id", "account_name"]).size().reset_index(name="项目数")

    summary = df.groupby(["account_id", "account_name"]).agg(available_agg).reset_index()
    summary["项目数"] = df.groupby("account_id").size().values

    if "click_cnt" in summary.columns and "show_cnt" in summary.columns:
        summary["ctr"] = (summary["click_cnt"] / summary["show_cnt"].replace(0, 1) * 100).round(2)
    if "convert_cnt" in summary.columns and "click_cnt" in summary.columns:
        summary["conversion_rate"] = (summary["convert_cnt"] / summary["click_cnt"].replace(0, 1) * 100).round(2)
    if "convert_cnt" in summary.columns and "cost" in summary.columns:
        summary["conversion_cost"] = (summary["cost"] / summary["convert_cnt"].replace(0, 1)).round(2)
    if "show_cnt" in summary.columns and "cost" in summary.columns:
        summary["cpm_platform"] = (summary["cost"] / summary["show_cnt"].replace(0, 1) * 1000).round(2)
    if "active_cnt" in summary.columns and "cost" in summary.columns:
        summary["active_cost"] = (summary["cost"] / summary["active_cnt"].replace(0, 1)).round(2)
    if "game_pay_count" in summary.columns and "cost" in summary.columns:
        summary["pay_cost"] = (summary["cost"] / summary["game_pay_count"].replace(0, 1)).round(2)

    # ROI 使用加权平均
    for roi_col in [
        "first_pay_intra_24hour_roi",
        "attribution_game_in_app_ltv_2days",
        "attribution_game_in_app_ltv_8days",
        "first_pay_intra_24hour_amount",
    ]:
        if roi_col in df.columns and "cost" in df.columns:
            weighted = df.groupby("account_id").apply(
                lambda g: (g[roi_col] * g["cost"]).sum() / g["cost"].sum() if g["cost"].sum() > 0 else 0
            )
            summary[roi_col] = summary["account_id"].map(weighted).round(4)

    return summary


def _format_sheet(writer, sheet_name: str, df: pd.DataFrame):
    """格式化 Excel 工作表"""
    workbook = writer.book
    worksheet = writer.sheets[sheet_name]

    header_fmt = workbook.add_format({
        "bold": True,
        "bg_color": "#4472C4",
        "font_color": "white",
        "border": 1,
        "text_wrap": True,
        "valign": "vcenter",
        "align": "center",
    })
    money_fmt = workbook.add_format({"num_format": "¥#,##0.00", "border": 1})
    number_fmt = workbook.add_format({"num_format": "#,##0", "border": 1})
    pct_fmt = workbook.add_format({"num_format": "0.00%", "border": 1})
    cell_fmt = workbook.add_format({"border": 1, "valign": "vcenter"})

    for col_num, col_name in enumerate(df.columns):
        worksheet.write(0, col_num, col_name, header_fmt)
        max_len = max(df[col_name].astype(str).map(len).max(), len(str(col_name)))
        worksheet.set_column(col_num, col_num, min(max_len + 4, 30))

    money_cols = {
        "消耗(元)", "转化成本(元)", "深度转化成本(元)", "平均千次展现费用(元)",
        "总消耗(元)", "激活成本(元)", "首次付费成本(元)", "付费成本(元)",
    }
    number_cols = {"展示数", "点击数", "转化数", "深度转化数", "项目数", "激活数", "付费次数"}
    roi_cols = {"当日付费ROI", "激活后一日付费ROI", "激活后七日付费ROI", "首次付费后24h付费ROI"}

    roi_fmt = workbook.add_format({"num_format": "0.0000", "border": 1})

    for row_num in range(len(df)):
        for col_num, col_name in enumerate(df.columns):
            val = df.iloc[row_num, col_num]
            if col_name in money_cols:
                worksheet.write_number(row_num + 1, col_num, float(val) if pd.notna(val) else 0, money_fmt)
            elif col_name in number_cols:
                worksheet.write_number(row_num + 1, col_num, int(val) if pd.notna(val) else 0, number_fmt)
            elif col_name in roi_cols:
                worksheet.write_number(row_num + 1, col_num, float(val) if pd.notna(val) else 0, roi_fmt)
            else:
                worksheet.write(row_num + 1, col_num, val if pd.notna(val) else "", cell_fmt)

    worksheet.autofilter(0, 0, len(df), len(df.columns) - 1)
    worksheet.freeze_panes(1, 0)


def _sanitize_sheet_name(name: str) -> str:
    """清理 sheet 名称中的非法字符"""
    invalid_chars = r'\/:*?[]'
    for ch in invalid_chars:
        name = name.replace(ch, "_")
    return name[:31]


def analyze_data(projects: list[dict]) -> str:
    """分析采集到的数据并输出报告"""
    if not projects:
        return "没有数据可分析"

    df = pd.DataFrame(projects)
    report_lines = []

    report_lines.append("=" * 60)
    report_lines.append(f"  巨量引擎投放数据分析报告")
    report_lines.append(f"  生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    report_lines.append("=" * 60)

    # 日期范围
    if "date" in df.columns:
        dates = df["date"].dropna().unique()
        if len(dates) > 0:
            report_lines.append(f"\n  数据日期: {', '.join(sorted(str(d) for d in dates))}")

    # 整体概览
    report_lines.append("\n【整体概览】")
    total_accounts = df["account_id"].nunique()
    total_projects = len(df)
    total_cost = df["cost"].sum() if "cost" in df.columns else 0
    total_show = df["show_cnt"].sum() if "show_cnt" in df.columns else 0
    total_click = df["click_cnt"].sum() if "click_cnt" in df.columns else 0
    total_convert = df["convert_cnt"].sum() if "convert_cnt" in df.columns else 0
    total_active = df["active_cnt"].sum() if "active_cnt" in df.columns else 0
    total_game_pay_count = df["game_pay_count"].sum() if "game_pay_count" in df.columns else 0

    report_lines.append(f"  账号数量: {total_accounts}")
    report_lines.append(f"  项目数量: {total_projects}")
    report_lines.append(f"  总消耗: ¥{total_cost:,.2f}")
    report_lines.append(f"  总展示: {total_show:,}")
    report_lines.append(f"  总点击: {total_click:,}")
    report_lines.append(f"  总转化: {total_convert:,}")
    report_lines.append(f"  总激活: {total_active:,}")
    report_lines.append(f"  总付费次数: {total_game_pay_count:,}")

    if total_show > 0:
        overall_ctr = total_click / total_show * 100
        report_lines.append(f"  整体点击率: {overall_ctr:.2f}%")
        overall_cpm = total_cost / total_show * 1000
        report_lines.append(f"  平均千次展现费用: ¥{overall_cpm:,.2f}")
    if total_click > 0:
        overall_cvr = total_convert / total_click * 100
        report_lines.append(f"  整体转化率: {overall_cvr:.2f}%")
    if total_convert > 0:
        overall_cpa = total_cost / total_convert
        report_lines.append(f"  整体转化成本: ¥{overall_cpa:,.2f}")
    if total_active > 0:
        overall_active_cost = total_cost / total_active
        report_lines.append(f"  整体激活成本: ¥{overall_active_cost:,.2f}")

    # ROI 概览
    roi_fields = {
        "first_pay_intra_24hour_roi": COLUMN_DISPLAY_NAMES["first_pay_intra_24hour_roi"],
        "attribution_game_in_app_ltv_2days": COLUMN_DISPLAY_NAMES["attribution_game_in_app_ltv_2days"],
        "attribution_game_in_app_ltv_8days": COLUMN_DISPLAY_NAMES["attribution_game_in_app_ltv_8days"],
        "first_pay_intra_24hour_amount": COLUMN_DISPLAY_NAMES["first_pay_intra_24hour_amount"],
    }
    has_roi = any(col in df.columns and df[col].sum() > 0 for col in roi_fields)
    if has_roi:
        report_lines.append("\n【ROI 概览】")
        for col, label in roi_fields.items():
            if col in df.columns:
                valid = df[df[col] > 0][col]
                if len(valid) > 0:
                    if total_cost > 0:
                        weighted_avg = (df[col] * df["cost"]).sum() / total_cost
                        report_lines.append(f"  {label} (加权平均): {weighted_avg:.4f}")
                    report_lines.append(f"    范围: {valid.min():.4f} ~ {valid.max():.4f}")
                else:
                    report_lines.append(f"  {label}: 无数据")

    # 账号维度分析
    if "cost" in df.columns:
        report_lines.append("\n【账号消耗排名 Top10】")
        acc_cost = df.groupby(["account_id", "account_name"])["cost"].sum().sort_values(ascending=False)
        for i, ((acc_id, acc_name), cost) in enumerate(acc_cost.head(10).items()):
            pct = cost / total_cost * 100 if total_cost > 0 else 0
            report_lines.append(f"  {i+1}. {acc_name} ({acc_id}): ¥{cost:,.2f} ({pct:.1f}%)")

    # 项目维度分析
    if "cost" in df.columns:
        report_lines.append("\n【高消耗项目 Top10】")
        top_projects = df.nlargest(10, "cost")
        for i, row in top_projects.iterrows():
            name = row.get("project_name", "未知")
            cost = row.get("cost", 0)
            convert = row.get("convert_cnt", 0)
            cpa = cost / convert if convert > 0 else 0
            report_lines.append(f"  {i+1}. {name}: 消耗¥{cost:,.2f}, 转化{convert}, CPA¥{cpa:,.2f}")

    # 效率分析
    if "convert_cnt" in df.columns and "cost" in df.columns:
        report_lines.append("\n【效率分析】")
        has_convert = df[df["convert_cnt"] > 0]
        no_convert = df[df["convert_cnt"] == 0]
        report_lines.append(f"  有转化项目: {len(has_convert)} ({len(has_convert)/len(df)*100:.1f}%)")
        report_lines.append(f"  无转化项目: {len(no_convert)} ({len(no_convert)/len(df)*100:.1f}%)")
        if len(no_convert) > 0 and "cost" in df.columns:
            wasted_cost = no_convert["cost"].sum()
            report_lines.append(f"  无转化项目浪费消耗: ¥{wasted_cost:,.2f} ({wasted_cost/total_cost*100:.1f}%)")

        if len(has_convert) > 0:
            report_lines.append(f"\n  有转化项目 CPA 分布:")
            has_convert = has_convert.copy()
            has_convert["cpa"] = has_convert["cost"] / has_convert["convert_cnt"]
            report_lines.append(f"    最低 CPA: ¥{has_convert['cpa'].min():,.2f}")
            report_lines.append(f"    最高 CPA: ¥{has_convert['cpa'].max():,.2f}")
            report_lines.append(f"    中位 CPA: ¥{has_convert['cpa'].median():,.2f}")
            report_lines.append(f"    平均 CPA: ¥{has_convert['cpa'].mean():,.2f}")

    # 异常项目识别
    if "cost" in df.columns and "convert_cnt" in df.columns:
        report_lines.append("\n【需关注项目】")

        high_cost_no_convert = df[(df["cost"] > df["cost"].median()) & (df["convert_cnt"] == 0)]
        if len(high_cost_no_convert) > 0:
            report_lines.append(f"  高消耗无转化 ({len(high_cost_no_convert)} 个):")
            for _, row in high_cost_no_convert.head(5).iterrows():
                report_lines.append(f"    - {row.get('project_name', '未知')}: ¥{row['cost']:,.2f}")

        if "ctr" in df.columns:
            low_ctr = df[(df["ctr"] > 0) & (df["ctr"] < df["ctr"].quantile(0.1))]
            if len(low_ctr) > 0:
                report_lines.append(f"\n  低点击率项目 ({len(low_ctr)} 个，底部10%):")
                for _, row in low_ctr.head(5).iterrows():
                    report_lines.append(f"    - {row.get('project_name', '未知')}: CTR {row['ctr']:.2f}%")

    report_lines.append("\n" + "=" * 60)
    report = "\n".join(report_lines)
    return report


def print_analysis_to_console(report: str):
    """在控制台以美化格式输出分析报告"""
    console.print(Panel(report, title="数据分析报告", border_style="blue"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="分析已导出的巨量引擎数据")
    parser.add_argument("--input", required=True, help="输入 Excel 文件路径")
    args = parser.parse_args()

    df = pd.read_excel(args.input, sheet_name="项目明细")
    projects = df.to_dict("records")
    report = analyze_data(projects)
    print_analysis_to_console(report)
