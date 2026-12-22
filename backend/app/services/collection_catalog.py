"""Public collector metadata. Never expose worker endpoints or validation probes."""

from app.services.task_service import (
    COLLECTION_TASK_DEFINITIONS,
    HK_INDEX_ALL_CODE,
    HK_INDEX_ALL_NAME,
    US_INDEX_ALL_CODE,
    US_INDEX_ALL_NAME,
)


# Listing a worker in the creation form is opt-in. All other keys, including
# newly deployed workers, remain visible on saved tasks in read-only mode.
_PUBLIC_OPTIONS = {
    "stock_hfq_single": ("股票专项", "通过股票搜索选择单只 A 股，采集后复权行情。"),
    "stock_daily": ("A股日更主链", "批量更新股票行情，无需选择具体标的。"),
    "stock_exchange_official_daily": ("独立日更", "从沪深交易所官网采集股票日线与指标，独立于股票日更。"),
    "index_cn_daily": ("A股日更主链", "批量更新 A 股指数，无需选择具体指数。"),
    "index_csi_dividend_daily": ("独立日更", "检查中证官网的红利指数数据，发布后写入。"),
    "index_bj50_daily": ("独立日更", "单独更新北证50行情。"),
    "cffex_daily": ("A股日更主链", "批量采集中金所会员持仓。"),
    "forex_daily": ("全球市场日更", "更新新浪日 K 的 7 个货币对，仅写入已结算交易日。"),
    "forex_intraday": ("全球市场日更", "写入当天盘中汇率，结算后由日更覆盖同一交易日数据。"),
    "usd_index_daily": ("全球市场日更", "从新浪 DXY 日 K 更新美元指数，排除北京时间当天未结算行情。"),
    "usd_index_intraday": ("全球市场日更", "写入当天盘中美元指数，结算后由日更覆盖同一交易日数据。"),
    "futures_daily": ("A股日更主链", "批量更新中金所期货行情。"),
    "etf_daily": ("A股日更主链", "批量更新 ETF 行情。"),
    "option_daily": ("A股日更主链", "批量更新中金所期权行情。"),
    "exchange_option_daily": ("A股日更主链", "采集沪深交易所 ETF 指数期权合约与官方日 K 量额。"),
    "exchange_option_stats_daily": ("A股日更主链", "补齐沪深交易所晚间发布的产品成交与持仓统计。"),
    "option_minute_daily": ("A股日更主链", "盘中逐分钟采集中金所及沪深交易所期权，收盘后汇总并校验 VIX 来源。"),
    "cn_risk_free_rate_daily": ("A股日更主链", "采集中国货币网 SHIBOR 八期限曲线。"),
    "cn_bank_liquidity_daily": ("A股日更主链", "采集定盘与日终回购、中债 1 年期曲线和央行公开市场操作。"),
    "cn_macro_daily": ("A股日更主链", "采集估值、国债收益率、三所 A 股市值，检查存款与 GDP 更新并计算宏观指标。"),
    "cn_macro_cycle_daily": ("独立日更", "检查宏观周期指标的发布和更新情况。"),
    "market_regime_daily": ("A股日更主链", "更新市场环境数据。"),
    "margin_trading_daily": ("A股日更主链", "检查上一交易日沪深北三所官方融资融券汇总是否齐全。"),
    "fund_purchase_limit_daily": ("A股日更主链", "采集境内权益类开放式公募基金申购状态，按产品去重统计大额限购家数。"),
    "quant_index_daily": ("A股日更主链", "重新计算量化指数看板。"),
    "global_risk_daily": ("A股日更主链", "更新 KOSPI、SOX、IXN/ACWI、原油和 COMEX 铜，回看近期延迟发布的数据。"),
    "a_share_turnover_concentration_daily": ("A股日更主链", "采集前 5% 成交集中度，并用沪深北逐股成交额计算前 1% 集中度。"),
    "index_hk_daily": ("独立日更", "更新港股指数全市场行情。"),
    "index_us_daily": ("独立日更", "更新美股指数全市场行情。"),
    "hk_index_futures_daily": ("独立日更", "采集港交所股指期货日市况报告。"),
    "us_index_futures_daily": ("独立日更", "批量更新美股股指期货行情。"),
    "us_index_futures_official_daily": ("独立日更", "采集 CME 官方 ES / NQ 逐合约结算数据。"),
    "index_qvix_daily": ("独立日更", "更新 QVIX 指数行情。"),
    "index_news_sentiment_daily": ("独立日更", "更新新闻情绪指标。"),
    "index_cn_market_fear_greed_daily": ("独立日更", "同步 MIUMIU 大盘总体恐贪指数，回补修订或新增的历史记录。"),
    "index_cn_baifenwei_fear_greed_daily": ("独立日更", "同步百分位 A 股恐贪综合分和六个分项，按公开权重重建历史。"),
    "excel_emotion_import": ("手动任务", "从预先准备的 Excel 文件导入情绪指标。"),
    "douyin_coze_emotion_daily": ("独立日更", "检查当天新作品，发现更新后提取四大指数情绪。"),
    "index_us_vix_daily": ("独立日更", "更新美股 VIX 行情。"),
    "index_us_fear_greed_daily": ("独立日更", "更新美股恐贪指数。"),
    "index_us_hedge_proxy_daily": ("独立日更", "检查 OFR 最新月度美股持仓代理数据。"),
    "index_us_put_call_ratio_daily": ("独立日更", "更新美股 Put/Call Ratio。"),
    "index_us_option_premium_daily": ("独立日更", "采集 Optionomics 公布的 Call/Put 成交额。"),
    "index_us_option_price_pc_daily": ("独立日更", "采集 SPY/QQQ 收盘成交，按四个到期月份计算价格 P/C。"),
    "index_us_treasury_yield_daily": ("独立日更", "采集美债 3M / 2Y / 10Y 收益率与利差。"),
    "index_us_credit_spread_daily": ("独立日更", "更新美股高收益债利差 HY OAS。"),
}

_FIXED_TARGETS = {
    "index_hk_daily": (HK_INDEX_ALL_CODE, HK_INDEX_ALL_NAME),
    "index_us_daily": (US_INDEX_ALL_CODE, US_INDEX_ALL_NAME),
}
# Match the legacy key accepted by default-task migration. Do not rewrite saved tasks.
_ALIASES = {"a_share_turnover_concentration_daily": ("csi_tech_concentration_daily",)}


def _schedule_kind(definition: dict) -> str:
    if definition.get("manual_only"):
        return "manual"
    if definition.get("calendar_daily"):
        return "calendar"
    if definition.get("weekday_daily"):
        return "weekday"
    return "trading_day"


def collection_catalog() -> list[dict]:
    items = []
    for key, definition in COLLECTION_TASK_DEFINITIONS.items():
        group, description = _PUBLIC_OPTIONS.get(key, ("兼容任务", "仅供查看已有采集记录。"))
        code, name = _FIXED_TARGETS.get(key, (None, None))
        end_time = definition.get("poll_end_time")
        items.append({
            "collector_key": key,
            "label": definition["label"],
            "aliases": list(_ALIASES.get(key, ())),
            "group": group,
            "description": description,
            "creatable": key in _PUBLIC_OPTIONS,
            "market_scope": definition["market_scope"],
            "target_type": definition.get("target_type"),
            "requires_target": bool(definition.get("requires_target")),
            "fixed_target_code": code,
            "fixed_target_name": name,
            "schedule_kind": _schedule_kind(definition),
            "poll_end_time": end_time,
            "poll_interval_minutes": max(1, int(definition.get("poll_interval_minutes") or 1)) if end_time else None,
            "poll_inside_run": bool(definition.get("poll_inside_run")),
            "manual_emotions": key == "douyin_coze_emotion_daily",
        })
    return items


def validate_collection_write(payload: dict) -> None:
    """Validate public editor policy in addition to TaskService's role and target checks."""
    if str(payload.get("task_type") or "").strip() != "collection":
        return
    key = str(payload.get("collector_key") or "").strip().lower()
    if not key:
        return  # Preserve TaskService's keyless legacy inference.
    if key not in _PUBLIC_OPTIONS or key not in COLLECTION_TASK_DEFINITIONS:
        raise ValueError("unsupported collection collector_key")
    end_time = COLLECTION_TASK_DEFINITIONS[key].get("poll_end_time")
    if end_time and str(payload.get("schedule_time") or "").strip() >= end_time:
        raise ValueError(f"轮询任务的执行时间必须早于 {end_time}")
