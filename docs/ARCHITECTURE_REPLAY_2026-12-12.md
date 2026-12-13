# FIT 架构审查附录 · 离线复现

[返回升级方案](./ARCHITECTURE_REVIEW_2026-12-12.md) · 基线 `1240b88` · 2026-12-12

以下为基线版本的**问题样本**。修复后根据右栏验收，不能把原有错误结果固化为预期。脚本只依赖 FIT 环境和仓库中现有的测试辅助代码。2026-12-14 增加了缺价拒绝分支和通知的假行情，使同一脚本也能在新版本执行到底。两版输出见[前两阶段验收记录](./PHASES_1_2_2026-12-14.md)。

## 1. 结果如何解读

| 标记 | 本次观察 | 修复验收 |
|---|---|---|
| redispatch | 故意停在建记录与投递之间，下一轮返回空列表，记录仍为 queued，无 Celery ID | 中断恢复后同一计划只有一个运行，待投递记录能被重新领取 |
| target | 17 点的任务建好记录后改到 18 点，用同一计划时间重算，目标日从 4 月 30 日变成 29 日 | 已创建运行的目标日和配置版本不变，新计划仅影响未来运行 |
| executions | 同一运行顺序执行两遍，模拟采集调用两遍 | 已结束的运行再次收到消息不再调用采集，轮询续跑按独立条件领取 |
| case 1 | 买卖均在信号后第 1 日，开盘买、收盘卖。计划可交易，成交数 0，期末仍持仓 10,000 | 预览和执行使用同一品种规则。允许时按时点平仓，禁止时预览明确拦截 |
| case 2 | 本金 10,000。A 卖在第 3 天收盘，B 买在同一天开盘。两笔各用 10,000，均成交 | B 在开盘时资金不足，不能使用尚未发生的收盘卖款 |
| case 3 | 两只标的各占一半，价格恒为 10，A 缺中间一天。净值 1 → 0.5 → 1 → 1，回撤 50% | 已知停牌按明确政策估值并标注。原因未知应报告估值不完整，不能将持仓静默归零 |
| notification | 含扫描策略的摘要构建报缺日期，通用构造器能读出截止日 | 预览、回测、摘要共用参数构造。按通知基准日汇总所有命中，不借用分页结果 |
| recent / full | 只传截止日，两种顺序分别得到 2、2 根和 4、4 根 | 分别得到 2、4 和 4、2，冷、热缓存一致 |
| minute | 模拟 17 个合约回补失败，20 个汇总探针均通过，结果 success | 保留上游异常和核验状态。只有逐合约核对才能判断是否真的缺数 |

## 2. 后端复现脚本

在 FIT 根目录、已安装测试依赖的 FIT 环境中执行下方代码块。脚本对外部连接设置阻断，使用独立 SQLite 内存库、假行情和内存缓存，不启动 API、Celery，不调用采集端或发信。这里只验证应用代码路径，MySQL 事务、并发竞争、队列断线和真实邮件回执需要在独立集成环境另测。

```sh
python3 -B - <<'PY'
import os
import sys
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("offline replay")

sys.addaudithook(offline)
os.environ.update(DATABASE_URL="sqlite:///:memory:", REDIS_URL="redis://127.0.0.1:1/0")
sys.path[:0] = ["backend", "backend/tests"]

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from app.services import quant_service as quant
from app.services.task_service import TaskService
from app.models.scheduled_task import ScheduledTask
from app.models.scheduled_task_run import ScheduledTaskRun
from test_task_service_collection_validation import _FixedMarketCalendar, _make_collection_task
from test_quant_sequence_scan_lot_rules import _scan_payload, _candle

# 只为 SQLite 内存库适配自增主键
@compiles(BigInteger, "sqlite")
def sqlite_id(*args, **kwargs):
    return "INTEGER"

engine = create_engine("sqlite:///:memory:")
for model in (ScheduledTask, ScheduledTaskRun):
    model.__table__.create(engine)

with Session(engine) as db:
    task = _make_collection_task("exchange_option_daily")
    task.schedule_time = "17:00"
    db.add(task)
    db.commit()
    svc = TaskService(db)
    svc.market_calendar = _FixedMarketCalendar(date(2026, 4, 30))
    svc._now = lambda: datetime(2026, 4, 30, 17, 1)
    run_id, = svc.enqueue_due_task_runs()
    # 在提交后停止，不调用 Celery。再次执行同一时段的调度检查
    new_ids = svc.enqueue_due_task_runs()
    run = db.get(ScheduledTaskRun, run_id)
    print("redispatch", new_ids, run.status, run.celery_task_id)
    def target():
        return svc._collection_target_trade_date_for_task(
            "exchange_option_daily", task, run.scheduled_for)
    original = target()
    task.schedule_time = "18:00"
    db.commit()
    print("target", original, target())
    with patch.object(svc, "_execute_collection_task", return_value="mock") as call:
        svc.execute_run(run_id)
        svc.execute_run(run_id)
        print("executions", call.call_count)

# 扫描与回测使用真实业务方法，价格均为 10。信号字段独立构造
days = [f"2026-01-0{d}" for d in range(5, 10)]
def run_case(offset, capital, signals, missing=None):
    rows = {
        code: {"target_code": code, "target_name": code, "board": "沪市主板",
               "candles": [_candle(day, 10, 10, pct_chg=2 if i == signal else 0)
                           for i, day in enumerate(days) if (code, i) != missing]}
        for code, signal in signals.items()
    }
    svc = quant.QuantService(MagicMock())
    svc.stock_service.list_stock_scan_universe = lambda **kwargs: rows
    payload = _scan_payload(buy_amount=10000)
    payload.update(scan_start_date=days[0], scan_end_date=days[-1])
    payload["scan_trade_config"].update(initial_capital=capital, sell_offset_trading_days=offset)
    normalized, events = svc._build_market_scan_events(payload)
    result = svc._simulate_market_scan_backtest(
        normalized_payload=normalized, matched_events=events, use_all_events=True,
        excluded_event_ids=[], selected_event_ids=None,
        candles_by_target={code: data["candles"] for code, data in rows.items()})
    print("case", offset, result["summary"]["executed_event_count"],
          [p["nav"] for p in result["points"]], result["max_drawdown_pct"],
          result["points"][-1]["position_value"])

run_case(1, 10000, {"A": 0})
run_case(2, 10000, {"A": 0, "B": 1})
try:
    run_case(3, 20000, {"A": 0, "B": 0}, missing=("A", 2))
except ValueError as error:
    print("case 3", error)

# 同一份已保存的扫描策略传给通知摘要与通用构造器，只构造摘要，不发邮件
db = MagicMock()
item = SimpleNamespace(id=1, name="sample", owner_user_id=1, start_date=None,
    target_name="sample", sequence_mode="market_scan", strategy_engine="sequence",
    **_scan_payload())
db.query.return_value.filter.return_value.all.return_value = [item]
svc = quant.QuantService(db)
svc.stock_service.list_stock_scan_universe = lambda **kw: {
    "A": {"target_name": "A", "board": "沪市主板",
          "candles": [_candle("2026-01-04", 10, 10, pct_chg=2)]}}
try:
    summary, = svc.list_strategy_notification_summaries([1], 1, date(2026, 1, 4))
    print("notification", summary["signal_text"], summary["note"])
except ValueError as error:
    print("notification", error)
print("shared builder", svc._normalize_scan_payload(
    svc._build_market_scan_payload_from_strategy(item))["scan_end_date"])

# 以字典替换 Redis，模拟 4 根日线和 2 根近期日线
svc._resolve_index_option = lambda *a: {"code": "sh000688", "name": "科创50"}
svc._resolve_recent_index_start_date = lambda *a: date(2026, 1, 7)
svc._load_precomputed_index_indicator_rows = lambda *a: []
svc.stock_service.list_index_qvix_daily_data = lambda *a, **kw: []
def candles(start_date, end_date, **kwargs):
    return [_candle(day, 10, 10) for day in days
            if (start_date or date.min) <= date.fromisoformat(day) <= end_date]
svc.stock_service.list_index_daily_kline = candles
for order in [("recent", "full"), ("full", "recent")]:
    cache = {}
    fake = SimpleNamespace(get=cache.get, set=lambda k, v, **kw: cache.update({k: v}))
    with patch.object(quant, "redis_client", fake):
        print(order, [len(svc.get_index_dashboard(
            "sh000688", mode=mode, end_date=date(2026, 1, 8))["candles"]) for mode in order])

# 组合成功与逐合约回补异常的情况
from test_task_service_collection_validation import _make_run, _FakeSession
from app.services import task_service as tasks
task = _make_collection_task("option_minute_daily")
run = _make_run()
trade_date = run.scheduled_for.date()
fake_db = _FakeSession(tasks=[task], runs=[run], execute_rows=[
    {"target_count": 242, "latest_date": trade_date} for _ in range(20)])
svc = TaskService(fake_db)
svc.market_calendar = _FixedMarketCalendar(trade_date)
upstream = {"status": "ok", "upstream_status": "SUCCESS",
    "upstream_response": {"task_name": "option_minute_daily", "result": {
        "status": "SUCCESS", "target_date": str(trade_date),
        "recent_backfill": {"status": "PARTIAL", "failed_contracts": 17}}}}
with patch.object(tasks, "run_daily_collection_request", return_value=upstream):
    print("minute", svc.execute_run(run.id)["status"], len(fake_db.executed))
PY
```

以下保留 `1240b88` 的基线输出。每条 case 的数字依次为卖出偏移天数、已成交事件数、每日净值数组、最大回撤百分数、期末持仓市值。通知样本中的 1 月 4 日为合成数据日期，只检验参数和基准日选择。

```text
redispatch [] queued None
target 2026-04-30 2026-04-29
executions 2
case 1 0 [1.0] 0.0 10000.0
case 2 2 [1.0, 1.0, 1.0] 0.0 0.0
case 3 2 [1.0, 0.5, 1.0, 1.0] 50.0 0.0
notification market scan requires scan_start_date and scan_end_date
shared builder 2026-01-04
('recent', 'full') [2, 2]
('full', 'recent') [4, 4]
minute success 20
```

## 3. 补充回归清单

| 范围 | 测试输入 | 通过条件 |
|---|---|---|
| 扫描 API | 对 `routes_stock.router` 注入测试用户、假行情、内存 Redis，调用 `scan-preview` 再以相同配置全选调用 `scan-backtest` | 上述三例在本次路由复核中均返回 HTTP 200，修复后还要断言成交、资金、估值质量和期末持仓 |
| 看板 | 表结构检查成功，预计算查询单独抛 SQLAlchemyError，恢复后依次提供 0、空值、正常值 | 查询失败不能污染成功缓存，合法 0 必须从看板到策略快照保持 0 |
| 扫描快照 | 扫描完修改影响成交的参数或修订历史行情，使用原扫描 ID 回测 | 使用冻结版本，或明确提示重扫。事件价格、数量与估值不能跨版本混用 |
| 通知 | 造 101 个按日期升序的事件，仅最后一个命中基准日，再造当天零命中的情形 | 分别报告 1 个和 0 个当日命中，不显示以前的信号为当日信号 |
| 任务编辑 | 用 `cn_macro_cycle_daily`、`market_regime_daily`、旧键、未知键和已有标的的单股任务逐条回填 | 原值保留。未支持项只读并说明原因。仅主动改类型才应用新默认值 |
| 首页行情 | 在 Pinia 中拦截指数与汇率请求。先选 A 再选 B，让 B 先返回，A 后返回 | 当前页和 B 缓存均为 B。过期响应与错误提示均不覆盖新标的 |
| 历史分页 | A 加载更多时切换到 B，A 返回或失败后切回 A | A 可正常续载，旧请求不能清掉新请求的占用标记 |
| 调度对账 | 模拟跨午夜离线、非交易日、工作日规则、轮询截止、修改或停用计划，再做两轮对账 | 报告按历史配置计算，重复对账不重复投递，历史邮件不会自动发送 |
| 构建 | 临时前端副本只把 `router/index.ts` 的 24 条静态视图导入改为 `() => import(...)`，用相同依赖分别生产构建 | 沿 Vite manifest 递归累加入口与目标视图的静态依赖，每个 JS 文件只计一次。按 gzip 级别 6 计算，不计 CSS、图片和网络时延 |
