# 汇讯 · 财经新闻雷达

[![CI](https://github.com/miqiulu/News-search-tool/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/miqiulu/News-search-tool/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[English](README.en.md) · [下载 ZIP](https://github.com/miqiulu/News-search-tool/archive/refs/heads/main.zip) · [网页图解](docs/usage.md) · [常见问题](docs/usage.md#常见问题) · [部署](deploy/README.md)

汇讯把东方财富、新浪财经和 Google News RSS 的财经新闻放在一个网页里。可以按港股、A 股、美股筛选，查找某个时段的消息，再打开原文核对。新闻在本机去重并保存。

**第一次用，建议先不填 API 密钥。** 搜索、日历、市场筛选、热门排序和热点时间线都能使用。接入自己的模型后，可增加行业、情绪、影响级别、公司匹配和每日简报。

**这是自托管项目。** GitHub 提供源码和说明。先在自己的电脑上启动服务，再用同一台电脑的浏览器访问。若有人已为你搭建服务，直接打开对方提供的地址，跳到[第一次使用网页](#第一次使用网页)。

![汇讯桌面版。顶部筛选市场和关键词，左侧为行业、日历和时间线，中间是带来源和分析的新闻，右侧边缘可展开简报](docs/images/dashboard.png)

*截图使用虚构新闻和模拟分析，演示开启 AI 后的界面。下载包不含新闻库或密钥，首次打开时内容会不同。*

## 在本机启动

### 1. 下载并进入项目

两种方式任选一种。

- **不用 Git**　点击 [下载 ZIP](https://github.com/miqiulu/News-search-tool/archive/refs/heads/main.zip)，也可以在仓库上方选 **Code → Download ZIP**。先解压，再进入 `News-search-tool-main`。在能看到 `run.py` 和 `requirements.txt` 的那一层打开终端。Windows 可以在文件夹空白处右键选择「在终端中打开」，macOS 可在终端输入 `cd ` 后把解压的文件夹拖进去，再回车。
- **已安装 Git**　在准备存放项目的目录运行以下两行。

```bash
git clone https://github.com/miqiulu/News-search-tool.git
cd News-search-tool
```

### 2. 安装并运行

推荐 [Python 3.12](https://www.python.org/downloads/)。下面的命令创建项目专用的虚拟环境（virtual environment），不需要额外激活。已装 Docker 的用户也可以跳到 [Docker 启动](#docker-启动)。

> 第一次启动就会联网采集，此后按间隔重复。全新目录无需创建 `.env`。如果电脑环境变量或已有 `.env` 中配置过 `CHATANYWHERE_API_KEY` 或 `OPENROUTER_API_KEY`，启动后可能把新闻发给服务商并计费。希望明确关闭 AI 或先离线看界面，请在运行最后一行前按[开关说明](docs/usage.md#控制联网和费用)修改配置。

**macOS / Linux**　先用 `python3 --version` 确认版本。系统有多个版本时，可将第一行的 `python3` 换成 `python3.12`。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
test -e config.yaml || cp config.example.yaml config.yaml
.venv/bin/python run.py
```

**Windows PowerShell**　可先运行 `py -3.12 --version`。若只有 `python` 命令且指向 Python 3.12，第一行可改用 `python -m venv .venv`。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path config.yaml)) { Copy-Item config.example.yaml config.yaml }
.\.venv\Scripts\python.exe run.py
```

### 3. 打开网页

看到终端显示 `Uvicorn running on http://127.0.0.1:8000` 后，**保持终端打开**，访问 [汇讯首页](http://127.0.0.1:8000/)。能看到「汇讯」、市场下拉框和抓取按钮，说明网页已加载。右上角「实时」表示推送连接已建立，新闻源是否可用还要看采集结果。

- **停止**　在运行服务的终端按 `Ctrl+C`。只关浏览器，后台任务仍会继续。
- **下次打开**　在同一目录只运行上面对应系统的最后一行。改过配置后也应停止并重新启动。
- **打不开**　先试 [健康检查](http://127.0.0.1:8000/api/health)。正常会返回 `{"status":"ok"}`。再看[排查表](docs/usage.md#常见问题)。

## 第一次使用网页

1. **拿到新闻。** 保留「全部市场」「全部影响」，等首轮采集完成，或点「抓取新闻」。看按钮旁的新增数量。若今天暂无消息，点日历中下方有数字的日期。
2. **找到一条消息。** 选「最近排序」，从某条标题里取两个字输入搜索框。结果应缩小到标题或原始摘要含该词的新闻。点击带链接的标题，在新标签页核对原文。
3. **缩小范围。** 选市场，再点「热点时间线」的一根柱子，只看该小时。点「清除」取消小时限制，点「重置筛选」回到今天的全部市场。排序方式保留。
4. **了解 AI 结果。** 已配置后台分析时，按钮会变成「抓取并分析」。卡片有标签后再试「高影响」或行业筛选。在宽屏右侧点「简报」，选时段后再点生成。每次只生成所选栏目，可能产生费用。

手机窄屏可以点「行业热点」「日历」「每日简报」「热点时间线」展开或收起。手机上的 `127.0.0.1` 指手机自己，访问电脑上的实例需要另行配置可访问的服务地址。

**[查看完整图解 →](docs/usage.md)**　包含一轮从 26 条到 1 条的筛选示例、计数差异、手机布局、简报时间范围、无密钥模式、费用控制与排错。

## 数据和可选功能

| 你想做的事 | 需要什么 |
| --- | --- |
| 看新闻、搜索、按市场和日期筛选 | 可访问至少一个新闻源。已有数据可以离线阅读 |
| 生成新行业、情绪、影响级别和公司标签 | 启用 AI 并配置自己的模型密钥。默认后台分析开启 |
| 生成昨日、午间或晚间简报 | 主密钥和对应时段内已分析、带行业的新闻。[配置与重试](docs/usage.md#每日简报) |
| 接收站外通知 | 当前只提供 Server 酱、Telegram 和邮件适配器，应用尚未自动调用它们 |

- [config.example.yaml](config.example.yaml) 是公开模板，个人设置放在 `config.yaml`。`NEWS_TOOL_CONFIG` 可以指定另一份完整配置，未写的字段采用程序默认值。
- [.env.example](.env.example) 是空凭据模板。仅需要 AI 或入口限制时才需要填写本地 `.env`。详见[控制联网和费用](docs/usage.md#控制联网和费用)。
- 数据保存在 `data/news.db`。采集只接收上海时间今天及前两个自然日至当前时刻的新闻。数据库初始化或手动采集时会清理上月第一天之前的旧新闻。升级前先备份。
- [公司与代码表](app/stock_universe/seed.csv) 用于名称和代码匹配，覆盖有限。市场标签也可能有误，请以原始公告和交易所信息为准。

## Docker 启动

在已安装 Docker 和 Compose 的项目目录运行。首次需有 `.env` 文件，留空凭据即可。已有配置时下面的命令会保留原文件。

```bash
test -e .env || cp .env.example .env
docker compose up -d --build
docker compose ps
```

PowerShell 请把第一行换成 `if (!(Test-Path .env)) { Copy-Item .env.example .env }`。启动后打开 [本机首页](http://127.0.0.1:8000/)，用 `docker compose down` 停止。不要与本机 Python 服务同时占用 8000 端口。

容器默认使用打包的 `config.example.yaml`，仅挂载本地 `data/`。需要调整来源、关闭调度或 AI 时，**启动前**先按[容器配置说明](deploy/README.md#让容器读取本地配置)挂载 `config.yaml`。GitHub 部署工作流只响应手动触发。

## 命令行与开发

下面是 macOS / Linux 命令。PowerShell 将解释器换成 `.\.venv\Scripts\python.exe`。命令执行一次后退出，不会打开网页。

```bash
.venv/bin/python run.py --collect      # 只采集，访问已启用的来源
.venv/bin/python run.py --import-seed  # 导入公司与股票代码表
.venv/bin/python run.py --analyze      # 分析一批待处理新闻，可能计费
.venv/bin/python run.py --report       # 生成昨日简报，可能计费
```

服务运行时可查阅 [API 文档](http://127.0.0.1:8000/docs)。采集器在 [app/collectors](app/collectors)，模型逻辑在 [app/analyzer](app/analyzer)，接口和浏览器界面分别在 [app/api](app/api) 与 [app/web](app/web)。

[贡献与测试](CONTRIBUTING.md) · [报告使用问题](https://github.com/miqiulu/News-search-tool/issues/new/choose) · [安全问题](SECURITY.md) · [Ubuntu、HTTPS 与备份](deploy/README.md)

## 访问与许可

本地默认只监听回环地址。能访问服务的人可以触发抓取和生成。远程使用请先配置高强度 `ACCESS_TOKEN` 与 HTTPS，`ADMIN_PASSWORD` 无法保护写操作。不要发布真实密钥、私密入口链接、个人配置、数据库或未清理的日志。

项目源码按 [MIT License](LICENSE) 发布。新闻来源、数据和商标适用各自条款。新闻与模型分析可能遗漏或出错，请核对原文，内容仅供信息参考，不构成投资建议。
