# HuiXun Finance News Radar

Read the [Chinese README](README.md).

[![CI](https://github.com/miqiulu/News-search-tool/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/miqiulu/News-search-tool/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

HuiXun is a self-hostable financial news aggregation and analysis dashboard for Hong Kong, mainland China, and US markets. It collects items from several public news feeds, deduplicates and stores them in local SQLite, and can use an OpenAI-compatible API to classify industries, sentiment, impact, companies, and tickers.

AI-generated analysis can be incomplete or wrong. This project is not investment advice, a research report, or a trading signal. Verify source material and make independent decisions.

## Features

- Eastmoney flash news and financial headlines
- Sina Finance rolling news
- Chinese and English Google News RSS queries
- Optional AI classification and ticker matching
- Live dashboard with filters, sorting, calendar, and a 24-hour industry timeline
- Daily briefs and optional ServerChan, Telegram, or email notifications
- Local SQLite storage with monthly retention

## Quick start

Python 3.12 is the tested development target. Create a virtual environment and install the runtime dependencies.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp config.example.yaml config.yaml
cp .env.example .env
```

Add `CHATANYWHERE_API_KEY` to `.env` if you want AI analysis. `OPENROUTER_API_KEY` is an optional fallback. Start the application.

```bash
.venv/bin/python run.py
```

Open <http://127.0.0.1:8000/>. The generated OpenAPI docs are at <http://127.0.0.1:8000/docs>.

### Startup behavior and costs

The public example configuration enables the scheduler and background analysis. Enabled collectors run immediately after startup and continue at the intervals in your local `config.yaml`. When an AI key is configured, newly collected news may be sent to the configured model provider for analysis. Pricing and free quotas are controlled by each provider. Check their current terms before use.

For a display-only launch, copy the configuration and set `scheduler.enabled: false` in the copy, then point `NEWS_TOOL_CONFIG` to it. Keep credentials out of `config.yaml`.

```bash
cp config.example.yaml config.local.yaml
# Set scheduler.enabled: false in config.local.yaml
NEWS_TOOL_CONFIG=./config.local.yaml .venv/bin/python run.py
```

`config.local.yaml` is ignored by Git and excluded from the Docker build context.
Setting `scheduler.enabled: false` disables automatic collection and scheduled briefs. The dashboard can still display local data. Manually clicking “Fetch and analyze” contacts news sources and may call the configured AI provider.

## CLI commands

```bash
.venv/bin/python run.py --collect      # Collect one batch now
.venv/bin/python run.py --analyze      # Analyze pending items, may call an AI provider
.venv/bin/python run.py --import-seed  # Import company and ticker mappings
.venv/bin/python run.py --report       # Generate yesterday's brief, may call an AI provider
```

## Configuration and data

- `config.example.yaml` is the public runtime template for source switches, intervals, model names, and timezone. Copy it to a local `config.yaml` before customizing it.
- The local `config.yaml` may contain a personal watchlist and is ignored by Git and Docker.
- `.env` contains API keys and deployment credentials and must stay outside version control
- The SQLite database is `data/news.db` and is not committed
- The default retention window keeps the current month and the previous full month
- `app/stock_universe/seed.csv` contains company names, aliases, and multi-market ticker mappings

News items are fetched at runtime from Eastmoney, Sina Finance, and Google News. The repository does not include a runtime database or news archive. Availability, rate limits, and terms are controlled by each provider. Operators are responsible for complying with applicable terms. AI analysis uses an external model provider, so submitted content is sent to the configured provider.

## Access control and security

Local development leaves the dashboard and API open. `ADMIN_PASSWORD` is currently used only by the compatibility `/api/admin/login` endpoint. Write routes do not check its cookie. For remote access, set a high-entropy `ACCESS_TOKEN`, which gates the whole site and API except the health check. Use HTTPS for public deployments and handle the token as a credential.

Do not commit `.env`, credentials, databases, logs, or backups. If a credential reaches Git history, revoke or rotate it at the provider even after removing the file.

## Docker and VPS

Start the local container with Docker Compose.

```bash
cp .env.example .env
# Edit .env as needed
docker compose up -d --build
```

See [`deploy/README.md`](deploy/README.md) for Ubuntu, HTTPS, backups, and manual deployment. The first public release keeps GitHub deployment manual, so a push to `main` will not connect to a VPS.

## Development and tests

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests/ -q
```

GitHub Actions runs the same suite on Python 3.12. Tests use temporary databases and a stub model. They do not require real API keys and do not intentionally call news or model providers.

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for contributions and [`SECURITY.md`](SECURITY.md) for vulnerability reporting.

## Project layout

```text
app/
├── analyzer/          # AI analysis, prompts, briefs, and ticker matching
├── api/               # REST API and SSE
├── collectors/        # Eastmoney, Sina, and Google News collectors
├── notifiers/         # Notification integrations
├── stock_universe/    # Company, alias, and ticker mappings
└── web/               # Browser dashboard
tests/                 # Unit and API smoke tests
deploy/                # Docker and VPS guidance
```

## License

The project source code is licensed under the MIT License. See [`LICENSE`](LICENSE). It does not grant rights to provider content, third-party data, or trademarks that contributors are not authorized to license.
