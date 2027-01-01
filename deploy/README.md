# Ubuntu VPS 部署

[本机启动](../README.md#在本机启动) · [操作指南](../docs/usage.md) · [容器配置](#让容器读取本地配置) · [备份](#数据与备份)

本页面向自建服务器的维护者。只在自己电脑上看新闻的用户无需购买服务器、配置域名或运行 GitHub 部署工作流。以下示例使用 Ubuntu 22.04 或 24.04、Docker Compose、Caddy 和一台独立主机。

## 安装工具

```bash
sudo apt update
sudo apt install -y ca-certificates curl git openssl sqlite3 ufw
```

按 [Docker 官方安装指南](https://docs.docker.com/engine/install/ubuntu/) 安装 Docker Engine 和 Compose 插件。按 [Caddy 官方安装指南](https://caddyserver.com/docs/install) 安装带系统服务的 Caddy。以下命令假定部署账号有 Docker 运行权限。Docker 用户组权限很高，仅授予可信运维账号。

```bash
docker version
docker compose version
caddy version
sqlite3 --version
```

放行实际使用的 SSH 端口及 TCP 80、443。如果 SSH 使用自定义端口，先确认防火墙允许该端口，再启用防火墙，避免断开远程管理。也要检查云平台防火墙。应用只绑定本机 `127.0.0.1:8000`，无需对外开放 8000。

## 首次部署

以下命令适用于新的空目录。已有实例先[备份](#数据与备份)，再看[手动更新](#手动更新)。

```bash
sudo mkdir -p /opt/news-tool
sudo chown "$USER":"$(id -gn)" /opt/news-tool
git clone https://github.com/miqiulu/News-search-tool.git /opt/news-tool
cd /opt/news-tool
test -e .env || cp .env.example .env
chmod 600 .env
openssl rand -hex 32
```

将随机输出保存在服务器 `.env` 的 `ACCESS_TOKEN` 字段中，不要将它粘贴到公开帖子或日志中。若已有令牌，请保留原值，除非计划轮换。私密入口限制页面和 API，健康检查除外。`ADMIN_PASSWORD` 不能保护写操作。入口获准的所有访客都能触发采集、分析和简报生成。不要向不受信任的人开放付费实例。

默认镜像启用定时采集。首次可保持模型密钥为空，确认采集正常后再决定是否开启付费分析。新闻与模型输入可能被发送给外部服务商。详见[联网与费用](../docs/usage.md#控制联网和费用)。

## 让容器读取本地配置

默认镜像从 `config.example.yaml` 构建 `/app/config.yaml`，Compose 只挂载 `./data`。若要使用自己的 `config.yaml`，请在项目根目录执行以下命令。

```bash
test -e config.yaml || cp config.example.yaml config.yaml
test -e docker-compose.override.yml || cp deploy/compose.config.example.yaml docker-compose.override.yml
docker compose config --quiet
```

PowerShell 下可用以下命令。

```powershell
if (!(Test-Path config.yaml)) { Copy-Item config.example.yaml config.yaml }
if (!(Test-Path docker-compose.override.yml)) { Copy-Item deploy/compose.config.example.yaml docker-compose.override.yml }
docker compose config --quiet
```

Compose 自动合并同目录的覆盖文件。已有自定义覆盖文件时，手动合入[模板中的只读挂载](compose.config.example.yaml)，保留其他设置。挂载要求宿主机文件已存在。配置改动后运行 `docker compose up -d --build --force-recreate`。`docker compose config --quiet` 只验证配置结构，省略 `--quiet` 可能显示解析后的凭据。

## 启动与验证

```bash
docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:8000/api/health
```

确认服务为 `healthy`，健康检查应返回 `{"status":"ok"}`。若启动失败，查看 `docker compose logs --tail=100`。健康检查只验证应用可响应。通过私密入口进入后，在同一浏览器访问 `/api/collect/status`，核对 `auto_running` 与 `auto_sources`，再检查网页是否有实际新闻。设置 `scheduler.enabled: false` 时，`auto_running` 应为 `false`。

## HTTPS

将域名解析到 VPS。把站点段加入 `/etc/caddy/Caddyfile`，将 `news.example.com` 替换成自己的域名，保留其他站点。

```caddyfile
news.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

首次访问 `https://news.example.com/access/<ACCESS_TOKEN>`，将占位符替换为真实值。浏览器会保存访问 Cookie 并跳转到首页。后续使用普通 HTTPS 地址。私密入口可能出现在历史记录或访问日志中，不要公开分享。需要撤销访问时轮换 `ACCESS_TOKEN` 并重新创建容器。

## 数据与备份

数据库位于 `/opt/news-tool/data/news.db`。宿主机目录在重建容器时保留。服务启动可能迁移数据库并清理过期新闻。升级前可用 SQLite 的在线备份命令创建副本。下面在登录用户的主目录创建备份，请使用可读写该数据库及其目录的运维账号。

```bash
umask 077
mkdir -p "$HOME/news-tool-backups"
backup="$HOME/news-tool-backups/news-$(date +%Y%m%d-%H%M%S).db"
dbfile=/opt/news-tool/data/news.db
test -s "$dbfile" &&
  sqlite3 -bail "$dbfile" ".backup '$backup'" &&
  sqlite3 -bail "$backup" 'PRAGMA quick_check;'
```

检查最后一行返回 `ok`。若账号没有读取权限，使用具备权限的运维账号执行。另行私密备份 `.env`、`config.yaml` 和覆盖文件。定期复制到独立存储。需要恢复时先停服务，保留现有数据目录和 WAL 文件，再在空目录验证备份。

## 手动更新

确认工作树干净、备份可读并检查目标版本的 CI。使用 Git 克隆安装的实例可以通过 SSH 更新。

```bash
cd /opt/news-tool
git status --short
git pull --ff-only
docker compose up -d --build --remove-orphans
docker compose ps
curl -fsS http://127.0.0.1:8000/api/health
```

## GitHub Actions 手动部署

可选的 [Deploy News Tool](../.github/workflows/deploy.yml) 只响应手动触发。普通推送和 CI 均不会连接 VPS。维护自己的副本时，在自己的 GitHub 仓库设置中创建 `production` 环境，按需设置审批者，再添加以下环境机密（Environment secrets）。

| 名称 | 用途 |
| --- | --- |
| `VPS_HOST` | 主机名或 IP |
| `VPS_USER` | 有 Docker 和项目目录权限的 SSH 用户 |
| `VPS_SSH_KEY` | 专用部署私钥 |
| `VPS_SSH_PORT` | 可选，默认 22 |
| `VPS_APP_DIR` | 服务器项目目录，如 `/opt/news-tool` |

工作流会在服务器上执行 `git reset --hard origin/main`，覆盖跟踪文件的本地修改。它取执行时的最新 `origin/main`，不会锁定触发页面选择的其他提交。确认服务器的 `origin`、备份和最新 CI 后，在 **Actions → Deploy News Tool → Run workflow** 选择 `main`。工作流最后运行 `docker compose ps`，仍应按[启动与验证](#启动与验证)检查实际健康状态和页面。
