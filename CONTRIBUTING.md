# 贡献指南

欢迎提交问题报告、修复和功能建议。中文和英文交流都可以。

## 开发环境

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests/ -q
```

测试应使用临时数据库和替身服务，不应要求个人 API key，也不应在测试中主动调用新闻源或模型供应商。涉及日期窗口、去重和保留期的修改请补充边界测试。

## 提交改动

1. 先搜索已有 issue，避免重复讨论。
2. 将改动拆成单一目的，并添加能重现修复或验证新行为的测试。
3. 更新受影响的中文和英文文档。
4. 在本地运行完整测试，再提交 Pull Request。
5. 在 PR 描述中写明问题、变更、测试结果和可能影响。

提交前请检查差异，移除 `.env`、API key、访问令牌、真实数据库、个人日志和其他本地数据。不要在公开 issue 或 PR 中粘贴真实新闻数据库、服务凭据或未清理的错误日志。

## 许可证

提交的代码和文档默认按仓库 MIT License 发布。只有在你有权按该许可证授权时才提交内容。新闻来源内容、商标和第三方资料仍受各自条款约束。

---

# Contributing

Issues and pull requests are welcome. You may communicate in Chinese or English.

## Development setup

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests/ -q
```

Tests should use temporary databases and stubbed services. They should not require personal API keys or intentionally contact news and model providers. Changes to date windows, deduplication, or retention should include boundary tests.

## Pull requests

Keep each change focused. Include a regression test for fixes, update both language docs when affected, run the complete test suite, and describe the change and test results. Review the diff before submitting. Remove `.env`, API keys, access tokens, real databases, personal logs, and other local data.

Contributions must be content you are authorized to publish under this repository's MIT License. Provider content, trademarks, and third-party materials remain subject to their own terms.
