# 本地开发与多工作树

第 1 节适用于所有工作树。Windows 使用 WSL 里的 Podman 时，建立工作树后转到 [Podman 手册](./podman-wsl.md)，不需要安装 Docker。以下 Docker 前置条件与第 2–4 节适用于 Compose 整栈。

需要 Git、Node.js 24 和本机 Docker Compose v2。Windows 或 macOS 可用配置为 Linux 容器的本机 Docker Desktop；Linux 可用本机 Docker Engine 与 Compose 插件。先用 `git --version`、`node --version`、`docker compose version` 核对工具；Compose 需支持 `up --wait`。开发脚本只允许本机 Unix socket 或 Windows 命名管道类型的 Docker context，不使用 SSH/TCP 远程 Docker。以下命令在 PowerShell 和常用 POSIX shell 都可运行。不要把工作树放在多人并写的网络盘或同步目录；跨机器同步用 Git，不同步数据库卷或 `.env.local`。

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

同步前先 `git fetch origin`，核对分支和未提交改动。干净的主工作树只快进同步；功能分支按项目约定选择合并或 rebase，不重写他人分支。发现冲突、已有改动或远端非快进就暂停受影响部分；不用 `reset --hard`、`clean -fd` 或强推解决。

## 2. 同机使用不同项目和端口

分别在两个工作树的根目录运行。不同电脑各自有本机 Docker，可复用端口号；同一台电脑必须为两套实例选不同的空闲端口。

~~~sh
# 在第一个工作树
node scripts/init-local-env.mjs --project cpac-srs --port 8081
node scripts/dev.mjs config
node scripts/dev.mjs up
node scripts/dev.mjs status
node scripts/dev.mjs seed
node scripts/dev.mjs smoke

# 在第二个工作树
node scripts/init-local-env.mjs --project cpac-qa --port 8082
node scripts/dev.mjs config
node scripts/dev.mjs up
node scripts/dev.mjs status
node scripts/dev.mjs seed
node scripts/dev.mjs smoke
~~~

`up` 成功后再运行 `seed`；`status` 只列出正在运行的服务，不把它当作一次性迁移的退出码。演示账号及首轮验证见 [验收说明](./acceptance.md)；密码只从本工作树自己的 `.env.local` 本地查看，不贴进聊天、截图或日志。脚本安装时不会覆盖已有文件；每个工作树都各自生成密钥。端口占用时另选回环端口，不停用不属于自己的服务。

为避免跨工作树串用，启动、检查、seed、smoke、停止应使用同一 `scripts/dev.mjs` 入口。`COMPOSE_PROJECT_NAME` 是易读别名，实际 Compose 项目还带工作树路径的稳定后缀；即使借用了同一个别名，两份目录也不会共用容器或卷。浏览器 URL、后端 `APP_ORIGIN` 与 smoke 端口一致。只用 `http://127.0.0.1:<端口>` 打开，不混用 `localhost`，不把 MySQL 或 API 直接暴露给宿主网段。演示/测试会话名按端口区分，正式会话名和保护规则不改。Cookie 仍是同主机范围的浏览器数据；独立 Cookie 名避免两个本地实例互相覆盖，不是不互信的服务之间的安全隔离，也不代替认证和 CSRF。

只关闭自己的工作树：`node scripts/dev.mjs down`。保留本地卷，不加 `-v`。搬动或重命名工作树前先停止原项目；Git 只迁移代码，不携带本地运行作业和卷。

## 3. 从旧配置升级

如果 `.env.local` 是旧版，先确认旧 Compose 实例的确归这个工作树，升级前用原版本的 Compose 文件和旧命令 `docker compose --env-file .env.local down` 停止（不删卷）；不要用新版文件去停旧项目。保留现有密钥，按 [.env.example](../../.env.example)补 `COMPOSE_PROJECT_NAME`（如 `cpac-srs`）与未占用的 `DEV_WEB_PORT`（如 `8081`）；不要复制别的工作树的 `.env.local`。旧卷不自动迁移。本地会话名称已调整，旧版会话在升级后需要重新登录。如需保存旧演示数据，先留档，不拿正式数据来复现。

## 4. 记录验证

先用 `node --test scripts/tests/dev-config.test.mjs` 运行本地配置和 HTTP 传输回归。记录操作系统、Docker/Compose/Node 版本、Git 提交、覆盖点及实际结果。两套工作树同时运行时检查端口、`Origin`、卷与演示数据互不干扰；在同一浏览器分别登录，注销一套不影响另一套；停止一套，另一套仍可访问。模拟或静态检查不计为真实 Compose、数据库或浏览器验证。

前端在 [frontend](../../frontend/README.md) 目录使用 `npm ci --no-audit --no-fund`，与镜像构建共用 `package-lock.json`。Python 的运行与测试环境分别使用[哈希锁](../../backend/README.md)。变更依赖时单独提交并记录真实环境构建验证。镜像系列标签未固定摘要，Windows 本地构建不能证明 Linux 镜像已构建成功。

参考：[Git worktree](https://git-scm.com/docs/git-worktree) · [Compose 项目名称](https://docs.docker.com/compose/how-tos/project-name/) · [Docker 端口发布](https://docs.docker.com/engine/network/port-publishing/)。
