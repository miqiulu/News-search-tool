# Ubuntu VPS 部署

本指南适用于 Ubuntu 22.04 或 24.04。建议至少 1 vCPU、2 GB RAM 和 40 GB SSD。部署的服务会访问新闻源，并可能调用配置的 AI 服务。

## 安装 Docker

```bash
sudo apt update
sudo apt install -y ca-certificates curl git ufw
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
```

重新登录后确认 `docker compose version` 可以运行。只对 SSH、HTTP 和 HTTPS 开放防火墙端口。

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

## 首次部署

公开仓库的代码可以通过 HTTPS 克隆。

```bash
sudo mkdir -p /opt/news-tool
sudo chown "$USER":"$USER" /opt/news-tool
git clone https://github.com/miqiulu/News-search-tool.git /opt/news-tool
cd /opt/news-tool
cp .env.example .env
openssl rand -hex 32
```

把 `openssl` 输出的随机值保存为 `.env` 中的 `ACCESS_TOKEN`，并按需配置 `CHATANYWHERE_API_KEY` 和备用模型密钥。不要把 `.env` 上传到 GitHub。

此项目的 `ACCESS_TOKEN` 会限制整个页面和 API，只有健康检查保持开放。`ADMIN_PASSWORD` 目前不会保护写操作。公网部署请经由 HTTPS 访问，并妥善保管私密入口令。

构建并启动。

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f --tail=100
```

Compose 只将应用端口绑定到 VPS 的 `127.0.0.1:8000`。不要直接把应用端口暴露到公网。

## HTTPS

推荐使用 Caddy 反向代理。把域名 A 记录指向 VPS，再配置 `/etc/caddy/Caddyfile`。

```text
你的域名 {
    reverse_proxy 127.0.0.1:8000
}
```

保存后运行 `sudo systemctl reload caddy`。Caddy 会自动申请和续期 TLS 证书。

首次打开时访问 `https://你的域名/access/<ACCESS_TOKEN>`，服务会设置安全 cookie 并重定向到首页。后续操作继续使用 HTTPS。

## 数据与备份

SQLite 文件保存在 `/opt/news-tool/data/news.db`。容器重建不会删除绑定卷中的数据。可以用 SQLite 在线备份命令创建一致性副本。

```bash
mkdir -p /opt/backups
sqlite3 /opt/news-tool/data/news.db ".backup '/opt/backups/news-$(date +%F).db'"
```

定期将备份复制到独立存储。不要把线上数据库或备份放进公开仓库。

## GitHub Actions 手动部署

仓库的 `Deploy News Tool` 工作流只响应手动触发，不会因推送到 `main` 自动连接服务器。它会在服务器工作目录执行 `git reset --hard origin/main`，然后重建 Docker 服务。服务器工作区中不要保存未提交的代码改动。

在 GitHub 仓库设置中创建名为 `production` 的 Environment。建议为该环境配置 required reviewers，然后把以下值作为 **Environment secrets** 添加到 `production`。

- `VPS_HOST` — VPS 主机名或 IP
- `VPS_USER` — SSH 用户
- `VPS_SSH_KEY` — 专用部署私钥
- `VPS_SSH_PORT` — SSH 端口，可选，默认 `22`
- `VPS_APP_DIR` — 服务器上的项目目录，例如 `/opt/news-tool`

确认 `main` 上 CI 通过后，手动运行 `Deploy News Tool` 并选择 `main` 分支。GitHub Actions 只负责把代码更新部署到 VPS。应用的 `.env` 和数据库仍只保存在服务器上。

## 本地更新

也可以 SSH 到服务器手动更新。

```bash
cd /opt/news-tool
git pull --ff-only
docker compose up -d --build --remove-orphans
docker compose ps
```

GitHub Actions 部署、HTTPS 配置或数据备份问题可先查看容器日志和 `docker compose ps`。提交公开 issue 前请移除访问令牌、API key、主机地址和日志中的敏感字段。
