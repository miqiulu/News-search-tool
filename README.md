# 汇讯 · 财经新闻雷达

English overview and quick start are available in [`README.en.md`](README.en.md).

[![CI](https://github.com/miqiulu/News-search-tool/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/miqiulu/News-search-tool/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

汇讯是一个可自行部署的财经新闻聚合与分析工具，面向港股、A 股和美股。它从多个公开新闻源获取条目，在本地 SQLite 中去重和保存，并可通过 OpenAI 兼容 API 生成行业、情绪、影响级别和公司代码分析。

AI 输出可能不完整或有误。本项目不是投资建议、投资研究报告或交易信号，使用者应核对原始新闻和数据，并自行承担决策责任。

## 功能

- 东方财富快讯与财经导读
- 新浪财经滚动快讯
- Google News RSS 中英文查询
- AI 新闻分类、情绪与影响级别分析，可匹配公司和股票代码
- 实时新闻流、筛选、排序、日历和 24 小时行业热点时间线
- 每日简报和可选的 Server 酱、Telegram、邮件通知
- SQLite 本地存储和按月清理旧新闻

## 快速开始

推荐使用 Python 3.12。首次运行前创建虚拟环境并安装依赖。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp config.example.yaml config.yaml
cp .env.example .env
```

编辑 `.env`，需要 AI 分析时填写 `CHATANYWHERE_API_KEY`。`OPENROUTER_API_KEY` 是可选备用密钥。然后启动服务。

```bash
.venv/bin/python run.py
```

浏览器访问 <http://127.0.0.1:8000/>。OpenAPI 文档默认位于 <http://127.0.0.1:8000/docs>。

### 启动行为与费用

公开示例配置启用了调度器和后台分析。服务启动后，已启用的采集器会立即运行，随后按本地 `config.yaml` 中的间隔继续采集。设置 AI 密钥后，新新闻还可能进入后台分析。AI 服务的价格和免费额度由服务商决定，使用前请核对当前政策。

只想查看已有页面时，可复制配置文件并在副本中关闭 `scheduler.enabled`，再通过 `NEWS_TOOL_CONFIG` 指向该副本。不要把真实密钥写入 `config.yaml`。

```bash
cp config.example.yaml config.local.yaml
# 在 config.local.yaml 中设置 scheduler.enabled: false
NEWS_TOOL_CONFIG=./config.local.yaml .venv/bin/python run.py
```

`config.local.yaml` 已加入忽略规则，不会被 Git 或 Docker 纳入构建上下文。
设置 `scheduler.enabled: false` 会停用后台自动采集和定时简报。页面仍可显示本地数据，手动点击“抓取并分析”会访问新闻源，并可能调用 AI 服务。

## 命令行

```bash
.venv/bin/python run.py --collect      # 立即采集一轮
.venv/bin/python run.py --analyze      # 处理待分析新闻，可能调用 AI 服务
.venv/bin/python run.py --import-seed  # 导入公司和股票代码清单
.venv/bin/python run.py --report       # 生成昨日简报，可能调用 AI 服务
```

## 配置与数据

- `config.example.yaml` 是公开的运行配置模板，包括来源开关、采集间隔、模型名称和时区；复制为本地 `config.yaml` 后再按需修改
- 本地 `config.yaml` 可包含个人关注名单，已加入 Git 和 Docker 忽略规则
- `.env` 保存 API 密钥与部署凭据，只应保留在本地或部署环境
- SQLite 数据库位于 `data/news.db`，不随源码提交
- 默认保留本月和上一个完整月份的新闻
- `app/stock_universe/seed.csv` 提供公司名称、别名和多市场代码映射

新闻内容在运行时从东方财富、新浪财经和 Google News 获取。本仓库不附带运行数据库或新闻归档。各来源的可用性、速率限制和使用条款由来源方决定，部署者应自行遵守适用条款。AI 分析依赖外部模型服务，输入内容会发送给所配置的服务商。

## 访问控制与安全

本地开发默认开放页面和 API。当前 `ADMIN_PASSWORD` 只用于兼容的 `/api/admin/login` 接口，写操作路由不会检查该登录 cookie。需要限制远程访问时，应设置高熵 `ACCESS_TOKEN`，它会对除健康检查外的页面和 API 启用整站入口限制。公网部署还应使用 HTTPS，并把令牌当作凭据管理。

不要提交 `.env`、密钥、数据库、日志或备份。若凭据意外进入 Git 历史，应立即在服务商处撤销或轮换，即使后来删除了文件也一样。

## Docker 与 VPS

本地容器启动命令如下。

```bash
cp .env.example .env
# 按需编辑 .env
docker compose up -d --build
```

详细的 Ubuntu、HTTPS、备份和手动部署说明见 [`deploy/README.md`](deploy/README.md)。首次公开版本的 GitHub 部署工作流只允许手动触发，不会因推送 `main` 自动连接 VPS。

## 开发与测试

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests/ -q
```

GitHub Actions 会在 Python 3.12 上运行同一测试套件。测试使用临时数据库和替身模型，不需要真实 API 密钥，也不会主动调用新闻源或模型服务。

贡献方式见 [`CONTRIBUTING.md`](CONTRIBUTING.md)，安全问题处理方式见 [`SECURITY.md`](SECURITY.md)。

## 项目结构

```text
app/
├── analyzer/          # AI 分析、提示词、简报和代码匹配
├── api/               # REST API 与 SSE
├── collectors/        # 东方财富、新浪和 Google News 采集器
├── notifiers/         # 推送通知
├── stock_universe/    # 公司、别名与股票代码映射
└── web/               # 浏览器仪表盘
tests/                 # 单元与 API smoke tests
deploy/                # Docker/VPS 操作说明
```

## 许可证

本项目源码以 MIT License 发布，详见 [`LICENSE`](LICENSE)。许可证只覆盖项目贡献者有权授权的内容，不替代新闻来源、第三方数据或商标各自适用的条款。
