---
name: oceanengine-data
description: 自动化采集巨量引擎(Ocean Engine)广告投放数据。浏览器打开账号管理页面，获取有消耗账号列表，批量抓取每个账号的投放项目数据，导出Excel并进行数据分析。Use when the user mentions 巨量引擎、Ocean Engine、广告数据采集、投放数据、账号消耗。
metadata: {"openclaw": {"requires": {"bins": ["python"]}, "os": ["win32", "darwin", "linux"]}}
---

# 巨量引擎数据采集 Skill

## 功能概述

自动化完成以下流程：
1. 打开巨量引擎账号管理页面，获取有消耗的广告账号列表
2. 逐个进入每个账号的投放管理页面，按指定列采集数据
3. 汇总所有数据导出为 Excel 文件
4. 对数据进行分析并输出报告

## 前置条件

- Python 3.9+
- 已安装依赖: `pip install -r {baseDir}/requirements.txt`
- Playwright 浏览器已安装: `playwright install chromium`
- 用户需要已登录巨量引擎（使用持久化浏览器配置）

## 快速开始

### 第一次使用

```bash
cd {baseDir}
pip install -r requirements.txt
playwright install chromium
```

### 运行数据采集

```bash
python {baseDir}/scripts/main.py --ebpid <EBP_ID> --date-range today
```

参数说明：
- `--ebpid`: 巨量引擎 EBP ID (从账号管理页面 URL 获取)
- `--date-range`: 日期范围 (today/yesterday/last7days/last30days/custom)
- `--start-date` / `--end-date`: 自定义日期范围时使用
- `--output`: 输出 Excel 文件路径 (默认 output/report.xlsx)
- `--chrome-profile`: Chrome 用户数据目录路径 (用于保持登录态)

### 只导出数据

```bash
python {baseDir}/scripts/main.py --ebpid xx --export-only
```

### 只分析已有数据

```bash
python {baseDir}/scripts/export_and_analyze.py --input output/report.xlsx
```

## 工作流程

1. **启动浏览器** — 使用 Playwright 启动 Chromium，加载用户的 Chrome profile 保持登录态
2. **获取账号列表** — 访问 `business.oceanengine.com` 账号管理页，解析有消耗的账号
3. **逐个采集数据** — 对每个有消耗账号，访问 `ad.oceanengine.com` 投放管理页，通过拦截 API 请求获取结构化数据
4. **导出 Excel** — 使用 openpyxl 将数据写入 Excel，包含汇总表和各账号明细
5. **数据分析** — 计算关键指标（消耗、展示、点击、转化、ROI等）并输出分析报告

## 采集的数据列

默认采集以下列（可通过 config.py 配置）：
- 项目名称、项目ID、状态
- 消耗、展示数、点击数、点击率
- 转化数、转化成本、转化率
- 深度转化数、深度转化成本
- 千次展示费用

## 注意事项

- 首次运行需要手动登录巨量引擎，之后会复用浏览器 session
- 数据采集受网络速度影响，大量账号可能需要较长时间
- 建议在网络稳定时运行
- 输出文件保存在 `{baseDir}/output/` 目录
