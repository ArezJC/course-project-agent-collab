# 本地开发与多工作树

当前只需 Git 和 Markdown 阅读工具。离线界面图册可直接用浏览器打开。应用环境在实现阶段按[技术选型](./10-engineering.md)配置。

## 1. 每个工作项有自己的工作树

从干净的仓库入口运行。开发示例假设已指定 origin/main 作起点。QA 独立使用交接的完整候选 SHA。先确认分支和目录尚未占用。

~~~sh
git fetch origin
git worktree add -b codex/laptop-srs ../cpac-laptop-srs origin/main
~~~

复验示例用 PowerShell。按 [16](./16-ai-collaboration.md) 核实候选来源，缺少提交标待复验，不能直接拿 origin/main 代验。

~~~powershell
$candidate = Read-Host '输入已核实的完整候选 SHA'
if ($candidate -notmatch '^[0-9a-f]{40}$') { throw '请核对本仓库完整提交号' }
$resolved = git rev-parse --verify "$candidate^{commit}"
if ($LASTEXITCODE -ne 0 -or $resolved -ne $candidate) { throw '候选不可用' }
git worktree add -b codex/desktop-qa ../cpac-desktop-qa $candidate
if ($LASTEXITCODE -ne 0) { throw '工作树未建成' }
git -C ../cpac-desktop-qa rev-parse HEAD
git -C ../cpac-desktop-qa status --porcelain=v1 --untracked-files=all
~~~

若电脑各自独立，分别克隆，再按需要建立各自工作树即可。若在同一台电脑并行，将对应工作树分别在本地 Codex 中打开，不要让两个任务写同一个目录。用 `git worktree list` 看本机分工；用 `git status --short` 和 `git branch --show-current` 核对每个工作项。共享接口、迁移、配置文件指定单一负责人，其他工作在不同文件推进。

## 2. 实现阶段的环境隔离

Windows 日常开发可在 WSL 2 中使用 Podman 运行独立 MySQL 实例。整栈验收计划使用 Docker Compose。工作树之间分开配置、项目名、卷、临时库和回环端口。禁止复用个人数据库或覆盖其他实例。构建和启动步骤待实际工程验证后补充，验收要求见[恢复演练](./19-verification-ops.md)。
