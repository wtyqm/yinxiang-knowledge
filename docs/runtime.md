# 运行边界与入口

| 功能 | 仓库文件 | 本机运行方式 |
| --- | --- | --- |
| 命令行查询 | `src/knowledge.ps1`、`src/kb.py` | 日常查询调用安装版脚本 |
| 自动注入 | `src/bridge.ps1`、`src/retrieve.py`、`src/dialog.py` | 外部的 yinxiang-backup.ps1 相对加载安装目录里的 bridge.ps1 |
| 后台任务 | `src/login.ps1`、`src/agent.py`、`src/guide_service.py` | 登录入口和现有看护任务继续启动安装版，后台进程按周期派发任务 |
| 知识中心 | `src/dashboard.py`、`src/guides.js`、`src/panel*` | 常驻进程使用安装目录的代码及资源 |
| 资料核对 | `src/guide_store.py`、`src/guide_tool_sources.py` | AgentTools 资料按当前进程的 HERE 取源码，已安装服务核对已部署版本 |
| 存储与同步 | `src/base.py`、`src/remote.cjs` | SQLite 位置由备份数据根目录决定。云端适配器继续使用原备份程序目录的 evernote 依赖和外部授权 |

本机 `%USERPROFILE%\.codex` 指向 `F:\AppDataMoved\.codex`，`%USERPROFILE%\Documents\Codex` 指向 `F:\AppDataMoved\CodexDocuments`。备份程序的父目录、Node 依赖、计划任务、登录入口、技能和项目映射均独立于此仓库。

## 版本边界

首次导入包含 54 个文件。排除了 `original-backup.ps1`、`installed.sha256`、`intake.enabled`、历史归档和字节码目录。部署只接受 `src` 下的单层程序文件及明确列出的结构定义、提示词和说明文件。新增资源类型时同步更新 `scripts/manage.py` 的清单规则和部署测试。

仓库中的源代码保留现有笔记本标识和访问范围判断，仅作本地开发。凭据、会话、镜像、运行参数和数据库不入库。向其他环境分发前，应单独审查本机配置与标识。

## 验证范围

- `tests/intake.py` 覆盖指定收录、修订、人工保护、证据和审批条件。
- `tests/schedule.py` 覆盖工作日和旧周期调度、唤醒、重复执行、自动额度与手动记账。
- `tests/nightly.py` 用合成项目验证依据变化、检索过滤、部分失败、重试与修复。
- `tests/deployment.py` 验证版本切换、回退、异常恢复、安装差异和任务互斥。

隔离测试不会实际发布。涉及网页交互、真实调度或云同步的变更，应另做对应的运行验证。
