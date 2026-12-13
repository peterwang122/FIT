import type { ScheduledTask, TaskMarketScope } from '../types/tasks'

type CollectionTargetOption = {
  value: string
  label: string
  group: string
  marketScope: TaskMarketScope
  targetType: 'stock' | 'index' | null
  requiresTargetSelection: boolean
  description: string
  manualOnly?: boolean
  calendarDaily?: boolean
  weekdayDaily?: boolean
  fixedTargetCode?: string
  fixedTargetName?: string
}

const COLLECTION_TARGET_OPTIONS = [
  {
    value: 'stock_hfq_single',
    label: 'A股股票单只 HFQ 采集',
    group: '股票专项',
    marketScope: 'cn_stock',
    targetType: 'stock',
    requiresTargetSelection: true,
    description: '通过股票搜索选择单只 A 股，继续走现有后复权采集链路。',
  },
  {
    value: 'stock_daily',
    label: '股票日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行文档定义的股票日更整批采集，无需选择具体标的。',
  },
  {
    value: 'stock_exchange_official_daily',
    label: '沪深官网股票日更',
    group: '独立日更',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '从上交所、深交所官网接口采集独立股票日线与指标数据，不影响原股票日更。',
  },
  {
    value: 'index_cn_daily',
    label: 'A股指数日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行 A 股指数日更整批采集，无需选择具体指数。',
  },
  {
    value: 'index_csi_dividend_daily',
    label: '中证红利指数日更',
    group: '独立日更',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '中证官网仅承诺交易日每日发布；17:10 起在同一条记录内每 5 分钟检查，发布后写入。',
  },
  {
    value: 'index_bj50_daily',
    label: '北证50日更',
    group: '独立日更',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '单独执行北证50日更采集，避免与 A 股指数主链任务互相影响。',
  },
  {
    value: 'cffex_daily',
    label: '中金所会员持仓日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行中金所会员持仓日更整批采集。',
  },
  {
    value: 'forex_daily',
    weekdayDaily: true,
    label: '汇率日更',
    group: '全球市场日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '09:10 从新浪日 K 更新 7 个货币对；只写入已结算交易日，缺任一货币对即不判成功。',
  },
  {
    value: 'forex_intraday',
    weekdayDaily: true,
    label: '汇率18时盘中更新',
    group: '全球市场日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '18:00 写入新浪当天盘中 OHLC；次日09:10的已结算日更会按同一交易日覆盖更新。',
  },
  {
    value: 'usd_index_daily',
    weekdayDaily: true,
    label: '美元指数日更',
    group: '全球市场日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '09:15 从新浪 DXY 日 K 更新美元指数；排除北京时间当天尚未结算的 K 线。',
  },
  {
    value: 'usd_index_intraday',
    weekdayDaily: true,
    label: '美元指数18时盘中更新',
    group: '全球市场日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '18:00 写入新浪当天 DXY 盘中 OHLC；次日09:15的已结算日更会按同一交易日覆盖更新。',
  },
  {
    value: 'futures_daily',
    label: '中金所期货日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行中金所期货日更整批采集。',
  },
  {
    value: 'etf_daily',
    label: 'ETF 日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行 ETF 日更整批采集。',
  },
  {
    value: 'option_daily',
    label: '中金所期权日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行中金所期权日更整批采集。',
  },
  {
    value: 'exchange_option_daily',
    label: '沪深交易所期权行情日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '17:00采集上交所、深交所全部ETF指数期权合约与官方日K量额，供17:30看板计算。',
  },
  {
    value: 'exchange_option_stats_daily',
    label: '沪深交易所期权官方统计补齐',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '21:10补齐交易所晚间发布的产品成交与持仓统计，上交所5个、深交所4个产品齐全才成功。',
  },
  {
    value: 'option_minute_daily',
    label: '期权分钟行情采集',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '交易日09:25启动，盘中逐分钟采集中金所及沪深交易所期权，15:00后汇总并校验十个VIX来源。',
  },
  {
    value: 'cn_risk_free_rate_daily',
    label: '人民币无风险利率日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '采集中国货币网 SHIBOR 八期限曲线，目标日八个期限齐全才算成功。',
  },
  {
    value: 'cn_bank_liquidity_daily',
    label: '银行流动性日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '22:10采集中国货币网定盘与日终回购、中债1年期曲线和央行公开市场操作；单条记录内每3分钟检查到22:25。',
  },
  {
    value: 'cn_macro_daily',
    label: 'A股宏观指标日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '采集指数估值、10年国债收益率、三所A股市值，并检查居民存款与季度GDP更新，计算宏观指标。',
  },
  {
    value: 'cn_macro_cycle_daily',
    label: '宏观周期数据检查',
    group: '独立日更',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    calendarDaily: true,
    description: '每天检查宏观周期指标的发布和更新情况。',
  },
  {
    value: 'market_regime_daily',
    label: '市场环境轻量更新',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '按 A 股交易日更新市场环境数据。',
  },
  {
    value: 'margin_trading_daily',
    label: 'A股融资融券日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '下一交易日09:20开始检查上一交易日沪深北三所官方融资融券汇总，单条记录内轮询到09:35；三所齐全才成功。',
  },
  {
    value: 'fund_purchase_limit_daily',
    label: 'A股公募基金限购日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '采集境内权益类开放式公募基金申购状态，按基金产品去重统计大额限购家数；普通暂停申购保留原始记录但不计入指标。',
  },
  {
    value: 'global_risk_daily',
    label: '全球冲击因子日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '16:10更新KOSPI、SOX、IXN/ACWI、原油和COMEX铜，并回看最近10个交易日修复延迟发布数据。',
  },
  {
    value: 'a_share_turnover_concentration_daily',
    label: 'A股成交集中度日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '22:05采集公开前5%成交集中度，并用沪深北逐股成交额计算前1%集中度；单条记录内等待到22:25。',
  },
  {
    value: 'quant_index_daily',
    label: '量化指数看板日更',
    group: 'A股日更主链',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行量化指数看板日更计算刷新。',
  },
  {
    value: 'index_hk_daily',
    label: '港股指数日更',
    group: '独立日更',
    marketScope: 'hk_index',
    targetType: 'index',
    requiresTargetSelection: false,
    description: '执行港股指数全市场日更采集，按港股交易日自动调度。',
    fixedTargetCode: 'ALL_HK_INDEX',
    fixedTargetName: '港股指数全市场',
  },
  {
    value: 'index_us_daily',
    label: '美股指数日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: 'index',
    requiresTargetSelection: false,
    description: '执行美股指数全市场日更采集，按美股交易日自动调度。',
    fixedTargetCode: 'ALL_US_INDEX',
    fixedTargetName: '美股指数全市场',
  },
  {
    value: 'hk_index_futures_daily',
    label: '港股股指期货日更',
    group: '独立日更',
    marketScope: 'hk_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '采集港交所股指期货日市况报告。官网通常约22:30发布，任务22:45启动并在同一条记录内重试至23:30。',
  },
  {
    value: 'us_index_futures_daily',
    label: '美股股指期货日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行美股股指期货日更整批采集，按美股交易日自动调度。',
  },
  {
    value: 'us_index_futures_official_daily',
    label: '美股股指期货官方合约日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行 CME 官方 ES / NQ 逐合约结算数据采集，按美股交易日自动调度；不替代现有新浪连续期货任务。',
  },
  {
    value: 'index_qvix_daily',
    label: 'QVIX 日更',
    group: '独立日更',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行 QVIX 日更整批采集，按 A 股交易日自动调度。',
  },
  {
    value: 'index_news_sentiment_daily',
    label: '新闻情绪日更',
    group: '独立日更',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行新闻情绪日更整批采集，按 A 股交易日自动调度。',
  },
  {
    value: 'index_cn_market_fear_greed_daily',
    label: 'A股大盘恐贪指数日更',
    group: '独立日更',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '21:50同步 MIUMIU 大盘总体恐贪指数的完整公开窗口，并自动回补网站修订或新增的历史记录。',
  },
  {
    value: 'index_cn_baifenwei_fear_greed_daily',
    label: '百分位A股恐贪指数日更',
    group: '独立日更',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    description: '23:10同步百分位A股恐贪综合分与六个分项，并按公开权重重建和回补完整历史。',
  },
  {
    value: 'excel_emotion_import',
    label: '情绪指标 Excel 导入',
    group: '手动任务',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    manualOnly: true,
    description: '执行 python run.py emotion-excel import 情绪指标.xlsx，只能手动立即执行，不进入自动调度。',
  },
  {
    value: 'douyin_coze_emotion_daily',
    label: '抖音四大指数情绪日更',
    group: '独立日更',
    marketScope: 'cn_stock',
    targetType: null,
    requiresTargetSelection: false,
    calendarDaily: true,
    description: '每天19:00启动一次任务，任务内部每分钟检查指定抖音博主主页；发现当天新作品后通过 Coze 提取四大指数情绪并停止，21:00仍未更新则在同一条执行记录中标记未更新。',
  },
  {
    value: 'index_us_vix_daily',
    label: '美股 VIX 日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行美股 VIX 日更整批采集，按美股交易日自动调度。',
  },
  {
    value: 'index_us_fear_greed_daily',
    label: '美股恐贪指数日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行美股恐贪指数日更整批采集，按美股交易日自动调度。',
  },
  {
    value: 'index_us_hedge_proxy_daily',
    label: '美股对冲基金代理日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行美股对冲基金代理日更整批采集，按美股交易日自动调度。',
  },
  {
    value: 'index_us_put_call_ratio_daily',
    label: '美股 Put/Call Ratio 日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行美股 Put/Call Ratio 日更整批采集，按美股交易日自动调度。',
  },
  {
    value: 'index_us_option_premium_daily',
    label: '美股期权成交额 P/C 日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '采集 Optionomics 公共网页展示的 Call/Put 成交额，按0.1M美元精度保存。',
  },
  {
    value: 'index_us_option_price_pc_daily',
    label: '美股ETF期权价格 P/C 日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '采集 Nasdaq 公共网页的 SPY/QQQ 真实收盘成交，按当月、下月、季月1、季月2计算价格 P/C。',
  },
  {
    value: 'index_us_treasury_yield_daily',
    label: '美债收益率日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行美债 3M / 2Y / 10Y 收益率与利差日更采集，按美股交易日自动调度。',
  },
  {
    value: 'index_us_credit_spread_daily',
    label: '美股高收益债利差日更',
    group: '独立日更',
    marketScope: 'us_index',
    targetType: null,
    requiresTargetSelection: false,
    description: '执行美股高收益债 HY OAS 日更采集，按美股交易日自动调度。',
  },
] as const satisfies readonly CollectionTargetOption[]

export type CollectionCollectorKey = (typeof COLLECTION_TARGET_OPTIONS)[number]['value']

export const COLLECTION_GROUPS = Array.from(new Set(COLLECTION_TARGET_OPTIONS.map((item) => item.group))).map((group) => ({
  group,
  options: COLLECTION_TARGET_OPTIONS.filter((item) => item.group === group),
}))

type EditableCollectionOption = CollectionTargetOption & { value: CollectionCollectorKey }

export function getCollectionOption(key: string | null): EditableCollectionOption | undefined {
  return COLLECTION_TARGET_OPTIONS.find((item) => item.value === key)
}

function formatMarketScope(scope: TaskMarketScope) {
  if (scope === 'hk_index') return '港股交易日'
  if (scope === 'us_index') return '美股交易日'
  return 'A股交易日'
}

export function formatCollectionSchedule(key: string | null) {
  if (key === 'csi_tech_concentration_daily') return 'A股交易日'
  const option = getCollectionOption(key)
  if (!option) return '调度规则未知'
  if (option.manualOnly) return '仅手动'
  if (option.calendarDaily) return '自然日'
  if (option.weekdayDaily) return '周一至周五'
  return formatMarketScope(option.marketScope)
}

export function formatTaskScheduleScope(task: ScheduledTask) {
  if (task.manual_only) return '仅手动'
  return task.task_type === 'collection'
    ? formatCollectionSchedule(task.collector_key)
    : formatMarketScope(task.market_scope)
}
