"""巨量引擎数据采集配置"""

import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

ACCOUNT_MANAGE_URL = "https://business.oceanengine.com/ebp/account-manage/ad/bidding/superior/account"
PROMOTION_URL = "https://ad.oceanengine.com/promotion/promote-manage/project"

# 巨量引擎 API 端点（前端请求的后端接口）
API_PATTERNS = {
    "account_list": "**api/ebp/promotion/ad/get_account_list*",
    "account_info": "**/api/v1/bp/account/info*",
    "project_list": "**/ad/api/promotion/projects/list*",
    "project_cost": "**/report/ad/get*",
    "promotion_list": "**/promotion/v3/promotion/list*",
}

# 默认采集的数据列
DEFAULT_COLUMNS = [
    "date",               # 日期
    "project_name",       # 项目名称
    "project_id",         # 项目ID
    "status",             # 状态
    "cost",               # 消耗
    "show_cnt",           # 展示数
    "click_cnt",          # 点击数
    "ctr",                # 点击率
    "cpm_platform",            # 平均千次展现费用(元)
    "convert_cnt",        # 转化数
    "conversion_cost",       # 转化成本
    "conversion_rate",       # 转化率
    "deep_convert_cnt",   # 深度转化数
    "deep_convert_cost",  # 深度转化成本
    "first_pay_intra_24hour_roi",            # 当日付费ROI
    "attribution_game_in_app_ltv_2days",         # 激活后一日付费ROI
    "attribution_game_in_app_ltv_8days",         # 激活后七日付费ROI
    "first_pay_intra_24hour_amount",        # 首次付费后24h付费ROI
    "active",         # 激活数
    "active_cost",        # 激活成本(元)
    "first_pay_cost",     # 首次付费成本
    "game_pay_count",          # 付费次数
    "pay_cost",           # 付费成本
]

COLUMN_DISPLAY_NAMES = {
    "date": "日期",
    "project_name": "项目名称",
    "project_id": "项目ID",
    "status": "状态",
    "cost": "消耗(元)",
    "show_cnt": "展示数",
    "click_cnt": "点击数",
    "ctr": "点击率(%)",
    "cpm_platform": "平均千次展现费用(元)",
    "convert_cnt": "转化数",
    "conversion_cost": "转化成本(元)",
    "conversion_rate": "转化率(%)",
    "deep_convert_cnt": "深度转化数",
    "deep_convert_cost": "深度转化成本(元)",
    "first_pay_intra_24hour_roi": "当日付费ROI",
    "attribution_game_in_app_ltv_2days": "激活后一日付费ROI",
    "attribution_game_in_app_ltv_8days": "激活后七日付费ROI",
    "first_pay_intra_24hour_amount": "首次付费后24h付费ROI",
    "active": "激活数",
    "active_cost": "激活成本(元)",
    "first_pay_cost": "首次付费成本(元)",
    "game_pay_count": "付费次数",
    "pay_cost": "付费成本(元)",
    "account_id": "账号ID",
    "account_name": "账号名称",
    "total_cost": "总消耗(元)",
}

STATUS_MAP = {
    "enable": "投放中",
    "disable": "暂停",
    "deleted": "已删除",
    "audit_reject": "审核不通过",
    "audit": "审核中",
    "reaudit": "复审中",
    "done": "已完成",
}

DEFAULT_CHROME_PROFILE = os.path.expanduser("~/.oceanengine-data/chrome-profile")
# 非持久化启动时保存 Cookie/登录态，下次可复用
DEFAULT_STORAGE_STATE = os.path.expanduser("~/.oceanengine-data/storage_state.json")

@dataclass
class RunConfig:
    ebpid: str = "xx"
    date_range: str = "today"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    days: Optional[int] = None  # 最近N天
    output_path: str = str(OUTPUT_DIR / "report.xlsx")
    chrome_profile: str = DEFAULT_CHROME_PROFILE
    storage_state_path: Optional[str] = DEFAULT_STORAGE_STATE
    columns: list = field(default_factory=lambda: DEFAULT_COLUMNS.copy())
    headless: bool = False
    timeout: int = 30000
    page_size: int = 50

    def get_date_range(self) -> tuple[str, str]:
        """根据配置计算实际的开始/结束日期"""
        from datetime import datetime, timedelta
        today = datetime.now().strftime("%Y-%m-%d")

        if self.date_range == "custom" and self.start_date and self.end_date:
            return self.start_date, self.end_date
        if self.days:
            start = (datetime.now() - timedelta(days=self.days - 1)).strftime("%Y-%m-%d")
            return start, today

        range_map = {
            "today": (today, today),
            "yesterday": (
                (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
                (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
            ),
            "last3days": (
                (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d"), today
            ),
            "last7days": (
                (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d"), today
            ),
            "last14days": (
                (datetime.now() - timedelta(days=13)).strftime("%Y-%m-%d"), today
            ),
            "last30days": (
                (datetime.now() - timedelta(days=29)).strftime("%Y-%m-%d"), today
            ),
        }
        return range_map.get(self.date_range, (today, today))
