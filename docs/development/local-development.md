# 本地开发与多工作树

离线界面图册可直接用浏览器打开。应用按[技术选型](./10-engineering.md)配置，当前实现见[步骤 0](#stage-0)。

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

Windows 日常开发在 WSL 2 中使用 Podman 运行独立 MySQL 实例。整栈验收计划使用 Docker Compose。工作树之间分开配置、项目名、卷、临时库和回环端口。从步骤 3 的文件联调开始，每个环境另备独立 RustFS 实例、私有桶、凭据与持久卷。步骤 0 启动器不创建 RustFS。禁止复用个人数据库、存储桶或覆盖其他实例。验收要求见[恢复演练](./19-verification-ops.md)。

## Stage 0

### 构建与演示

在仓库根目录使用 PowerShell。准备 Node 24、uv、Python 3.12、WSL 2 中非 root 的 Podman 和本地镜像 `docker.io/library/mysql:8.4`。默认发行版为 Arch，其他发行版可通过当前终端的 `WSL_DISTRO` 指定。逐条检查退出码。首次安装按锁文件获取依赖。

~~~powershell
wsl.exe -d Arch --exec podman image exists docker.io/library/mysql:8.4
npm.cmd --prefix frontend ci --no-audit --no-fund
npm.cmd --prefix frontend run build
uv sync --directory backend --locked
uv run --directory backend --frozen python local.py demo
~~~

打开 [本地演示](http://127.0.0.1:8010/)，端口占用可在最后增加 `--port 18010`。演示登录按钮分别建立虚构组长、组员、教师和管理员的真实服务端会话。可在启动前通过当前进程的 `DEMO_PASSWORD` 注入一次性测试口令，使用账号 `leader` 等验证密码登录。未设置时启动器随机生成口令，不显示或保存明文，可直接使用演示按钮。

1. 以组长进入软件工程课，查看自己在两个项目中的不同身份。切换到数据库课，验证没有立项按钮。
2. 回到软件工程课，创建项目，刷新后核对需求分析阶段、初始需求、组长与创建事件。复制带项目编号的页面地址。
3. 退出并用组员打开该地址，应提示资源不可用。该课教师可查看，管理员无项目权限。

启动器为每次运行生成隔离的库名、临时凭据和随机回环映射，执行空库迁移并写入虚构资料。数据放在容器内存文件系统。**Ctrl+C 结束后清理本次容器和临时数据**。异常中断时根据启动时输出的容器名核实状态和归属。该环境不用于存放需要持久保留的课程数据。

### 验证和开发服务器

~~~powershell
npm.cmd --prefix frontend test
uv run --directory backend --frozen python local.py check
~~~

`check` 在独立的 `APP_ENV=test`、名称以 `_test` 结尾的 MySQL 空库执行 Alembic 和 pytest，不连接正在演示的库。首次迁移为 `0001_foundation`，没有旧业务版本需要升级。前端构建包含 vue-tsc 类型检查。图册内的 U01 明暗两张图片为登录页校园插图的来源，构建时需保留该目录。

前端热更新可在两个终端分别运行 `uv run --directory backend --frozen python local.py api` 和 `npm.cmd --prefix frontend run dev`，浏览器访问 [Vite 开发地址](http://127.0.0.1:5173/)。改端口时将后端的 `--port` 与前端环境变量 `API_PORT` 对齐，将后端的 `--web-port` 与 Vite 的 `--port` 对齐。并行演示请用独立浏览器配置文件，避免同一主机不同端口共享 Cookie。

标准服务入口为 `backend` 下的 `uv run --frozen uvicorn app.main:create_app --factory --no-access-log`。运行和 Alembic 通过环境变量读取 `DB_HOST`、`DB_PORT`、`DB_NAME`、`DB_USER`、`DB_PASSWORD`，主机和端口默认为 127.0.0.1 和 3306。使用专属空库和迁移账号执行 `uv run --frozen alembic upgrade head`，运行账号单独配置。标准模式设置 `APP_MODE=standard`、`APP_ORIGIN` 为完整 HTTPS 来源（不带尾部斜杠）。不注册演示登录路由，不接受演示账号。标准部署需另行配置同源代理、TLS 和独立账号。步骤 0 未提供正式账户管理、生产部署或恢复验收。
