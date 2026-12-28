# 安全问题报告

请勿在公开 issue、Pull Request 或讨论中发布可用的 API key、访问令牌、个人数据或可直接利用的漏洞细节。

如果仓库的 Security 页面启用了 Private vulnerability reporting，请通过该入口私下提交漏洞。如果该入口不可用，请通过仓库维护者的 GitHub 个人页面联系维护者，并先只提供最少的背景信息。维护者会确认收件方式后再接收复现细节。

当前项目只有滚动维护的 `main` 分支。报告中请尽可能包含受影响的提交或版本、运行环境、最小复现步骤、实际影响和建议修复。

部署提示：未配置 `ACCESS_TOKEN` 时，页面和写操作 API 默认开放。`ADMIN_PASSWORD` 目前不会保护写操作。公网部署前请先阅读 [VPS 部署说明](deploy/README.md)。

---

# Security policy

Please do not post usable API keys, access tokens, personal data, or directly exploitable vulnerability details in public issues, pull requests, or discussions.

If Private vulnerability reporting is enabled on the repository's Security page, use that private channel. If it is unavailable, contact the maintainer through their GitHub profile and share only minimal context first. The maintainer will confirm a safe channel before receiving reproduction details.

This project currently maintains the rolling `main` branch. Include the affected commit or version, environment, minimal reproduction steps, concrete impact, and a suggested fix when possible.

Deployment note: the dashboard and write APIs are open by default when `ACCESS_TOKEN` is empty. `ADMIN_PASSWORD` does not currently protect write operations. Read the [VPS deployment guide](deploy/README.md) before exposing an instance to the internet.
