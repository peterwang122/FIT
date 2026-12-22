# FIT 股票量化系统

FIT 是一个基于 `Vue 3 + FastAPI + Celery + Redis + MySQL` 的股票量化分析平台。

当前项目已经包含这些主要能力：

- 首页行情与总览
- 个股行情
- 量化分析
  - 指数
  - 股票
  - 条件策略
  - 策略回测
- 用户体系
  - 手机验证码登录
  - 账号密码登录
  - 游客账号
- 用户隔离的策略空间
- 任务中心
  - 任务管理
  - Flower 任务监控
  - root 专属“全部策略”
- 站内消息提醒

## 1. 技术栈

- 前端：Vue 3、TypeScript、Vite、Pinia、Vue Router、Lightweight Charts
- 后端：FastAPI、SQLAlchemy、Pydantic Settings
- 异步任务：Celery、Redis、Flower
- 数据库：MySQL

## 2. 目录说明

- `frontend/`：前端工程
- `backend/`：后端工程
- `docs/`：补充文档
- `docker-compose.yml`：本机 MySQL、Redis、Flower 基础设施

## 3. 运行前准备

你至少需要准备：

- Docker Desktop
- Miniconda / conda

创建或更新开发环境：

```bash
conda env create -f environment.yml
conda env update -f environment.yml --prune
conda activate FIT
```

`environment.yml` 同时安装 Python 后端依赖和 Node.js/npm。首次运行前端仍需安装 npm 依赖：

```bash
cd frontend
npm install
```

如果你要用到这些功能，还需要额外准备：

- 手机验证码登录：阿里云短信认证服务配置
- 定时通知任务：SMTP 邮件配置
- 股票后复权临时采集：采集端服务

## 4. 环境变量

先复制环境变量模板：

```bash
cp .env.example .env
cp backend/.env.example backend/.env
```

然后按你自己的环境修改 `backend/.env`。

最关键的配置通常是：

- `DATABASE_URL`
- `REDIS_URL`
- `ROOT_USERNAME`
- `ROOT_PASSWORD`
- `GUEST_USERNAME`
- `GUEST_PASSWORD`
- `COLLECTOR_BASE_URL`
- `FLOWER_URL`
- 短信配置
- SMTP 配置

说明：

- `DATABASE_URL` 默认指向本机 Docker MySQL：`mysql+pymysql://fit:fitpass@127.0.0.1:3306/stock_info`
- FIT 前端不直接连接 MySQL，只通过 FIT 后端 API 读取数据。
- `docker-compose.yml` 会启动持久化 MySQL、Redis、Flower。
- **不会**帮你启动 FastAPI、Celery worker、Celery beat、前端 dev server

## 5. 启动顺序

### 5.1 启动 MySQL、Redis 和 Flower

```bash
docker compose up -d
```

默认端口：

- MySQL：`127.0.0.1:3306`
- Redis：`6379`
- Flower：`5555`

MySQL 数据写入 Docker 命名 volume `mysql_data`，容器重启不会丢数据。

### 5.2 启动后端 API

```bash
conda activate FIT
python scripts/dev.py api
```

默认地址：

- API：[http://127.0.0.1:8000](http://127.0.0.1:8000)

### 5.3 启动 Celery Worker

在仓库根目录为每个 worker 单独打开终端，先执行 `conda activate FIT`。完整环境需要下表中的八个进程。每个 worker 只监听一个队列，预取倍数为 1。Windows 使用 solo 池，每个进程并发 1。

| 启动命令 | 队列 | macOS / Linux 并发 | 用途 |
| --- | --- | ---: | --- |
| `python scripts/dev.py worker` | `celery` | 1 | 看门狗、默认任务、旧版遗留消息 |
| `python scripts/dev.py scheduler_worker` | `fit-scheduler` | 1 | 计划生成、投递、恢复与跨日检查 |
| `python scripts/dev.py notifications_worker` | `fit-notifications` | 1 | 任务中心通知 |
| `python scripts/dev.py collections_worker` | `fit-collections` | 2 | 常规采集、单只 HFQ 和直接调用的采集任务 |
| `python scripts/dev.py long_worker` | `fit-long` | 1 | 期权分钟、交易所期权行情、交易所官方股票 |
| `python scripts/dev.py window_worker` | `fit-window` | 1 | 抖音情绪限时轮询 |
| `python scripts/dev.py recovery_worker` | `fit-recovery` | 1 | 按原目标日复核和补采 |
| `python scripts/dev.py wechat_worker` | `wechat-miniapp` | 1 | 微信小程序同步 |

路由和并发配置见 [queues.py](backend/app/workers/queues.py)。只启动 `worker` 时，手动发出的采集和通知也会等待相应的专用进程。

#### macOS 已有服务切换

launchd 沿用 `com.fit.worker` 和 `com.fit.wechat-worker`。安装脚本使用表中命令末尾的服务名。以下命令只写入六个专用服务的 plist，不会加载或重启服务。

```bash
python scripts/install_launchd.py --write-only scheduler_worker notifications_worker collections_worker long_worker window_worker recovery_worker
```

去掉 `--write-only` 会卸载并重新加载指定服务。切换前先检查正在执行、已预取、定时重试的任务和队列积压，在维护窗口按以下顺序操作。

1. 在 `backend` 运行 `python -m app.db.scheduler_upgrade` 预检，确认后加 `--apply` 执行兼容旧版本的增量迁移。再次运行预检须显示 0 项。空库先通过 API 初始化。
2. 切换前核对当日运行、在途任务和重试。保留已有消费者处理旧版消息，切换 Beat 时确保前一轮调度已结束。
3. 先加载六个专用 worker，微信队列空闲时更新微信进程。在 `backend` 目录运行 `python -m celery -A app.workers.celery_app inspect active_queues`，核对每个专用队列都有消费者。
4. 更新 API 和唯一的 Beat。原 `celery` 进程如有预约重试，保留至排空后才更新。按[调度升级说明](docs/SCHEDULER_UPGRADE.md)复查订阅、积压和运行记录。
5. 如需回滚，先暂停新增投递，保留新队列的消费者直到消息处理完毕，核对运行记录后再切回。不要清空队列或重复提交同一任务。

### 5.4 启动 Celery Beat

```bash
conda activate FIT
python scripts/dev.py beat
```

同一环境只运行一个 Beat。它定时投递调度任务，由调度 worker 分发给对应的专用 worker。

### 5.5 启动前端

```bash
conda activate FIT
python scripts/dev.py frontend
```

默认地址：

- 前端：[http://127.0.0.1:5173](http://127.0.0.1:5173)

## 6. 本地开发时最常见的 4 组进程

如果你是完整开发任务中心、回测、通知这套链路，通常要同时跑这 4 组：

1. `uvicorn`
2. 5.3 节的六个 Celery worker
3. `celery beat`
4. `vite`

再加上：

- `docker compose up -d` 提供的 `MySQL + Redis + Flower`

## 7. 登录说明

系统支持三种进入方式：

- 手机验证码登录/注册
- 账号密码登录
- 游客一键进入

内置账号来自 `backend/.env`：

- `root`
- `guest`

建议你在正式使用前修改默认密码。

## 8. 任务中心说明

管理员可在任务管理中打开[采集质量中心](docs/COLLECTION_QUALITY.md)，查看期权分钟与 SHIBOR 的目标日、实际数据、缺失合约和复核记录。采集选项与轮询规则由服务端目录提供。

任务中心目前包含：

- `任务管理`
- `任务监控`
- `全部策略`（root 专属）

任务类型目前有：

- 采集任务：仅 root 可创建
- 通知任务：root 和普通用户可创建，guest 不可创建

注意：

- 采集任务和通知任务的“按日定时触发”，依赖 `celery beat`
- Flower 只是监控页，不负责定时调度

## 9. 数据口径说明

### 个股行情

- 使用个股行情同口径的日线数据
- 不走股票量化的后复权链路

### 股票量化 / 股票策略回测

- 当前使用后复权链路
- 对接采集端时请参考 `docs/STOCK_HFQ_COLLECTION_MIGRATION.md`

### 条件策略

- 单标的模式：支持指数 / 个股 / ETF
- 全市场扫描：当前支持 `stock / etf`
- `stock` 扫描使用个股行情同口径的非复权日线

## 10. 全市场扫描说明

全市场扫描现在已经做了超时治理，规则如下：

- 必须手选 `scan_start_date / scan_end_date`
- 扫描结果会生成 `scan_result_id`
- 条件策略页翻页不会重新扫全市场
- 策略回测页会复用同一个扫描快照做事件勾选回测
- 只有扫描相关请求单独放宽超时到 `300000ms`

## 11. 常见问题

### 11.1 任务中心里定时任务不执行

先检查 `beat` 和 `scheduler_worker`。如果运行记录已创建却一直排队，再核对 5.3 节对应队列有无消费者。在 `backend` 目录执行以下命令查看订阅。

```bash
python -m celery -A app.workers.celery_app inspect active_queues
```

### 11.2 Flower 打得开，但任务还是不自动跑

Flower 只是监控，不是调度器。

你还需要：

- `worker` 及对应的专用 worker
- `beat`

### 11.3 手机验证码发不出去

请检查：

- `ALIBABA_CLOUD_ACCESS_KEY_ID`
- `ALIBABA_CLOUD_ACCESS_KEY_SECRET`
- `ALIYUN_SMS_SIGN_NAME`
- `ALIYUN_SMS_TEMPLATE_CODE`

本地开发如果短信配置不完整，后端会回退到调试模式，把验证码打到后端日志里。

### 11.4 通知任务不发邮件

请检查 SMTP 配置：

- `SMTP_HOST`
- `SMTP_PORT`
- `SMTP_USERNAME`
- `SMTP_PASSWORD`
- `SMTP_USE_TLS`
- `SMTP_FROM_EMAIL`
- `SMTP_FROM_NAME`

### 11.5 股票后复权采集失败

请确认：

- 采集端已经按 `docs/STOCK_HFQ_COLLECTION_MIGRATION.md` 切到 `hfq`
- `COLLECTOR_BASE_URL` 正确
- `collections_worker` 正常运行

## 12. 推荐启动命令汇总

### 基础依赖

```bash
docker compose up -d
```

### 后端

```bash
conda activate FIT
python scripts/dev.py api
```

### Celery Worker

每个进程在单独的终端中运行，均先激活 FIT 环境。

```bash
conda activate FIT
python scripts/dev.py worker
python scripts/dev.py scheduler_worker
python scripts/dev.py notifications_worker
python scripts/dev.py collections_worker
python scripts/dev.py long_worker
python scripts/dev.py window_worker
python scripts/dev.py recovery_worker
python scripts/dev.py wechat_worker
```

### Celery Beat

```bash
conda activate FIT
python scripts/dev.py beat
```

### 前端

```bash
conda activate FIT
python scripts/dev.py frontend
```

## 13. 构建检查

前端：

```bash
conda activate FIT
python scripts/dev.py frontend-build
```

后端语法检查：

```bash
conda activate FIT
python scripts/dev.py backend-check
```
