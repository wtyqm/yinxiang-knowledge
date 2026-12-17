# 印象笔记知识库开发

- 以 `F:\Dev\AgentTools\yinxiang-knowledge` 为独立 Git 仓库。先在此运行 `git rev-parse --show-toplevel` 和 `git status --short --branch`，保留用户的已有改动。阅读 README.md 并用 `scripts/manage.py check` 对比安装版。
- 在 `src/` 维护正式源码，测试放 `tests/`，工程工具放 `scripts/`。不要直接改安装目录或在历史任务副本中开发。不要在 AgentTools 父目录初始化 Git。
- 测试使用隔离数据，执行 `scripts/test.ps1`。不提交凭据、原始会话、备份、数据库、运行配置、缓存或日志。临时文件和交付物分别放本仓库的 `.codex_tmp/YYYYMMDD-task-name/` 和 `codex_output/YYYYMMDD-task-name/`。
- 部署前检查差异、运行测试，按 README 用已提交的版本部署及回读。区分源码提交、安装文件更新与常驻进程生效。保留备份程序、运行数据、登录入口和计划任务的位置。普通查询用安装版 knowledge.ps1。
