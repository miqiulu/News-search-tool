# HuiXun · Finance News Radar

[![CI](https://github.com/miqiulu/News-search-tool/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/miqiulu/News-search-tool/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[中文首页](README.md) · [Download ZIP](https://github.com/miqiulu/News-search-tool/archive/refs/heads/main.zip) · [Illustrated guide in Chinese](docs/usage.md) · [Troubleshooting](#troubleshooting)

HuiXun collects financial news from Eastmoney, Sina Finance and Google News RSS, merges duplicates and saves articles in a local SQLite database. Use the Chinese-language dashboard to search for headlines across Hong Kong, mainland China and US markets, narrow results to an hour and open the original source.

**Start without an API key.** Search, market filters, the calendar, popularity ranking and the hourly timeline work without a model. AI industry tags, sentiment, impact, company matching and briefs are optional.

This is a self-hosted Python application. GitHub hosts the source. Run the service on your computer before opening its local address. If someone has already given you a hosted instance, go straight to [using the dashboard](#using-the-dashboard).

![HuiXun dashboard with synthetic headlines, market filters, calendar and hourly activity](docs/images/dashboard.png)

*The screenshot shows invented news and simulated analysis. A fresh download contains neither a news archive nor service credentials.*

## Run locally

1. Install [Python 3.12](https://www.python.org/downloads/). If you prefer containers, see [Docker](#docker).
2. Choose **Code → Download ZIP**, unzip it and open a terminal inside `News-search-tool-main`. Look for `run.py` and `requirements.txt`. Alternatively, use Git from the parent directory.

```bash
git clone https://github.com/miqiulu/News-search-tool.git
cd News-search-tool
```

3. Run one of the following blocks. They preserve an existing `config.yaml`. There is no need to activate the virtual environment.

> The service starts contacting news feeds immediately and repeats on a schedule. A fresh Python install needs no `.env` file. If `CHATANYWHERE_API_KEY` or `OPENROUTER_API_KEY` is already set in your environment or local `.env`, automatic analysis may send content to a provider and incur charges. To disable AI or scheduled activity, edit the settings [below](#control-network-access-and-costs) **before the last command**.

**macOS / Linux** — Check `python3 --version` first. Use `python3.12` for the first line if necessary.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
test -e config.yaml || cp config.example.yaml config.yaml
.venv/bin/python run.py
```

**Windows PowerShell** — If `python` already points to Python 3.12, `python -m venv .venv` also works for the first line.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path config.yaml)) { Copy-Item config.example.yaml config.yaml }
.\.venv\Scripts\python.exe run.py
```

4. Keep the terminal open. When Uvicorn reports that it is running, open <http://127.0.0.1:8000/> on the **same computer**. Look for 汇讯, the market menu and a fetch button. Press `Ctrl+C` in the terminal to stop. Closing a tab leaves the service running. To restart after changes, run just the last command in the same folder.

## Using the dashboard

| Control | What to do |
| --- | --- |
| 抓取新闻 · Fetch news | Wait for automatic collection or click once. 新增 counts newly stored articles across dates and markets. 实时 refers to the browser event connection. |
| 日历 · Calendar | Select a day with a count. Arrows change the displayed month. The current and previous calendar months are available. Counts follow the market filter. |
| 最近排序 · Most recent | Pick a story, copy a few consecutive characters from its headline into the search box and pause. It searches titles and original snippets, treating % and _ literally. Click a linked title to verify the source. |
| 全部市场 · All markets | Choose 港股 (HK), A股 (CN) or 美股 (US). Tags are estimates. Market changes clear the industry and hour. |
| 全部影响 · All impact levels | Leave this on when starting without AI. 高 / 中 / 低 select high, medium or low model-rated items. |
| 行业热点 · Industries | Select an industry to filter or click it again to clear. Counts follow the date and market. 待分析 includes pending or failed items. |
| 热点时间线 · Hourly timeline | Click a bar to limit the list to one hour on the selected Shanghai date. The chart counts **all** markets. Click the same bar or 清除 to clear the hour. |
| 热门排序 / 影响排序 | Popularity ranks by distinct source count, then impact and time. Impact ranks by model rating and then time. Click 加载更多 for the next 50 items. |
| 重置筛选 · Reset filters | Return to today and clear all filters, keeping the sort order. |

For example, in the sample data, choosing 港股 reduces 26 stories to four. Typing 储能 finds two. Selecting the 15:00 bar leaves one, published at 15:48. The calendar still shows four. Try a keyword from an actual headline in your own feed.

![Example with the Hong Kong market and an energy storage keyword selected](docs/images/filters.png)

On a phone, tap panel headings to expand them. On a medium-width screen, scroll below the feed. The address `127.0.0.1` on a phone points to the phone itself. Use a protected instance address to access another computer.

### Briefs

On wide screens click 简报 on the right edge. On narrow screens expand 每日简报. Check the displayed date and update time before reading a saved result. Choose a tab and click its generation button only if you want a new result. A retry (重试) recomputes the current period for that tab. Generating can cost money.

| Tab | Coverage in Shanghai time, end excluded | Scheduled at |
| --- | --- | --- |
| 昨日总结 | Yesterday, midnight to midnight | 09:00 |
| 午间总结 | Today, midnight to 13:00 | 13:00 |
| 晚间总结 | Today, 13:00 to the next midnight | 23:59 |

The dashboard requests one tab at a time, independently of the calendar, filters and search. A successful rerun replaces the same period. A brief needs a primary key and analyzed articles with an industry in that period. It prioritizes up to 300 articles by impact and includes up to 15 per industry. Only data already processed at generation time is available. Scheduled runs need a running service and enabled scheduler and AI.

## Control network access and costs

- In `config.yaml` set `ai.enabled` to `false` to disable AI. Set `scheduler.enabled` to `false` to stop automatic collection and timed briefs. Manual fetching still contacts upstream feeds. Turning off background analysis alone leaves brief generation available.
- To opt into AI, copy [.env.example](.env.example) to `.env` only if missing. Add your own `CHATANYWHERE_API_KEY`. Check that `ai.base_url` and `ai.model` match your provider before restarting. System environment variables take precedence over `.env`.
- `OPENROUTER_API_KEY` is optional. With fallback enabled it can power article analysis alone. Briefs still require the primary key. The configured model may receive articles and company information. Check pricing and data policies. Retries and continuations can increase request counts.
- With background analysis enabled and a key present, 抓取并分析 fetches and processes the backlog, prioritizing today. Automatic analysis can begin at startup. Selecting a filter does not cap model usage.
- [config.example.yaml](config.example.yaml) contains the default 90, 180 and 300 second collection intervals. `NEWS_TOOL_CONFIG` selects a complete alternative configuration. Omitted fields use application defaults.
- Ingestion accepts today and the previous two Shanghai calendar days up to the present. Items without a verifiable publication time are skipped and counted as `skipped_undated`. Initialization and manual collection prune news older than the start of the previous calendar month. Back up `data/news.db` before upgrades. The [company seed](app/stock_universe/seed.csv) has limited coverage.
- ServerChan, Telegram and email adapters exist in the source. Automatic outbound notification delivery is not wired up.

## Docker

Run in the project root with Docker Compose. An empty credential template suffices. Stop a Python instance on port 8000 first.

```bash
test -e .env || cp .env.example .env
docker compose up -d --build
docker compose ps
```

PowerShell users can replace the first line with `if (!(Test-Path .env)) { Copy-Item .env.example .env }`. Open <http://127.0.0.1:8000/> and use `docker compose down` to stop.

By default Docker packages `config.example.yaml` and mounts only `data/`. To use local settings, create `config.yaml` first, then copy [the override template](deploy/compose.config.example.yaml) to `docker-compose.override.yml` in the project root before startup. Preserve existing overrides. Run `docker compose config --quiet`, then recreate the service after edits with `docker compose up -d --build --force-recreate`. See [deployment and backups](deploy/README.md). Deployment from GitHub requires manual dispatch.

## Troubleshooting

- **No page** — Check the server terminal and [health endpoint](http://127.0.0.1:8000/api/health). Expect `{"status":"ok"}`. Confirm the port is free. For a different port, run `.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8012` and visit <http://127.0.0.1:8012/>.
- **No results** — Clear filters, try yesterday, check [collector status](http://127.0.0.1:8000/api/collect/status) and fetch once. Duplicates, old stories, empty feeds or network problems can yield zero additions.
- **No AI labels** — Check `ai.enabled`, `ai.background_analysis` and the configured credentials. Restart after editing. A configured key may still be invalid or rate-limited.
- **Brief unavailable** — Check the primary key and whether that period has analyzed news. Check your provider before retrying. An evening brief needs news from 13:00 onwards.
- **Access from another device** — The default listener is local. Anyone with access can trigger writes and potentially paid jobs. Require HTTPS and a strong `ACCESS_TOKEN` for remote use. `ADMIN_PASSWORD` does not protect writes. Keep credential files, private URLs, databases and raw logs out of public reports.

## CLI and development

Replace the interpreter with `.\.venv\Scripts\python.exe` in PowerShell. Each command exits after its task.

```bash
.venv/bin/python run.py --collect      # Fetch enabled feeds once
.venv/bin/python run.py --import-seed  # Import company and ticker data
.venv/bin/python run.py --analyze      # Analyze one batch, potentially billable
.venv/bin/python run.py --report       # Generate yesterday's brief, potentially billable
```

[Local API docs](http://127.0.0.1:8000/docs) · [Development and tests](CONTRIBUTING.md) · [Report a problem](https://github.com/miqiulu/News-search-tool/issues/new/choose) · [Private reporting](SECURITY.md)

The project source is available under the [MIT License](LICENSE). News feeds, third-party data and trademarks remain subject to their own terms. Verify claims against original sources. Nothing here constitutes investment advice.
