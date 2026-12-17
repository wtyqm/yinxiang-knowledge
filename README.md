# 印象笔记知识库

本机开发入口为 `F:\Dev\AgentTools\yinxiang-knowledge`，使用独立的本地 Git 仓库。首次导入的安装版为 `bf23087`。请先读 [AGENTS.md](AGENTS.md) 和[程序入口说明](docs/runtime.md)。

| 目录 | 用途 |
| --- | --- |
| `src/` | 正式源码、知识中心静态资源、提示词与结构定义 |
| `tests/` | 用合成数据覆盖收录、调度、夜间复核和部署 |
| `scripts/` | 本地测试、安装差异检查、部署和代码回滚 |
| `%USERPROFILE%\.codex\yinxiang-auto-backup\knowledge` | 正在使用的安装副本 |
| `%USERPROFILE%\Documents\Codex\.yinxiang-auto-backup\knowledge` | 运行数据库、配置、锁及诊断数据 |

## 开始开发

使用 Windows 下的 PowerShell 7、本机 Codex 自带的 Python 3.12 和 Node.js，以及 Git。在仓库根目录运行以下命令。

```powershell
git rev-parse --show-toplevel
git status --short --branch
$py = "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe"
& $py -I -B -X utf8 scripts/manage.py check
& ./scripts/test.ps1
```

`check` 对比 HEAD 和已安装的程序文件。如果存在未提交的源码改动或安装差异，退出码为 1。可以用 `check --to bf23087` 核对初始安装版。首次开发前记录匹配安装版的 Git 提交，供部署时使用。

测试会解析 Python、JSON、JavaScript 和 PowerShell，逐组创建临时数据目录，并拦截测试场景中的外部进程和网络连接。测试使用模拟模型和模拟发布。请通过统一入口运行，直接启动 `src/knowledge.ps1` 默认会连接真实运行库。

## 部署和回滚

下面的示例假定当前安装版仍为首版。后续请把 `$old` 换成上次已核验的版本。先测试和提交修改，再预览变更。两种操作都需要显式传入 `--apply` 才会写入。

```powershell
$old = 'bf23087'
$new = git rev-parse HEAD
& $py -I -B -X utf8 scripts/manage.py deploy --from $old --to $new
```

在无活动任务的维护窗口关闭知识中心，避开提交新问题和自动更新。确认清单后执行部署并重新比较。

```powershell
& $py -I -B -X utf8 scripts/manage.py deploy --from $old --to $new --apply
& $py -I -B -X utf8 scripts/manage.py check --to $new
& "$HOME/.codex/yinxiang-auto-backup/knowledge/knowledge.ps1" status
```

仅在需要撤回这次代码变更时执行以下操作。

```powershell
& $py -I -B -X utf8 scripts/manage.py rollback --from $new --to $old
& $py -I -B -X utf8 scripts/manage.py rollback --from $new --to $old --apply
& $py -I -B -X utf8 scripts/manage.py check --to $old
```

部署直接读取 Git 对象，保留原始换行和文件指纹。安装内容必须与 `--from` 一致。脚本检查 worker、指南任务、知识中心的锁和未结束批次，逐文件替换并回读。移出清单的源码保留为安装目录中的 `.archived` 文件。发生可捕获的写入错误时会尝试恢复已换入的文件。

多文件更新无法保证断电时整体原子性。中断后应先比较新旧版本，保留现场并核对差异。脚本不重启常驻服务，不回退数据库或云端内容。涉及存储结构变化时，另行安排备份和兼容性验证。更新常驻代码后应在维护窗口重启相应进程，复测受影响的功能。
