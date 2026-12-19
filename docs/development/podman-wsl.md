# Windows + WSL 2 + Podman 开发手册

适用于 Windows 本地工作树。由集成负责人维护。开发机默认 WSL 发行版为 Arch，已有 Podman 的 MySQL 8.4 镜像。使用该镜像启动项目专用实例，脚本不会启动或修改个人的 `mysql` 容器，无需提供其密码。Docker Compose 整栈验证仍按[原手册](./local-development.md)执行。

## 1. 环境检查

在工作树根目录打开 PowerShell。首次准备 Python 3.12、uv、Node.js 24、npm、Git。WSL 需要普通用户、Python 3 和本地 rootless Podman。下面只检查版本、用户和镜像。 若终端只有 node 找不到 npm.cmd，用 `Get-Command node,npm.cmd` 检查是否来自预期环境。使用 fnm 等版本管理器时打开已初始化它的 PowerShell 再核对版本，无需改系统 PATH。

~~~powershell
git status --short --branch
node --version
npm.cmd --version
uv --version
uv python find 3.12
wsl.exe --list --verbose
wsl.exe -d Arch --exec id -u
wsl.exe -d Arch --exec python3 --version
wsl.exe -d Arch --exec podman --remote=false version
wsl.exe -d Arch --exec podman --remote=false image inspect docker.io/library/mysql:8.4 --format '{{.Digest}}'
~~~

发行版名称不同可在当前 PowerShell 设置 `$env:CPAC_WSL_DISTRO = 'Ubuntu'`，并将示例检查命令中的 Arch 换成实际名称。用户 ID 不应为 0。启动使用 `--pull=never`，若缺镜像，联网后在选定发行版手动执行 `podman pull docker.io/library/mysql:8.4`。无需在 Windows 安装 Docker、MySQL 或第二套 Linux 前端依赖。

## 2. 首次准备

每个工作树单独准备。已有 `.env.local` 时沿用原配置，跳过初始化。端口示例为 18182，API 用前一端口 18181，选择两个未占用的回环端口。避免与其他工作树和烟测端口重叠。

~~~powershell
node scripts/init-local-env.mjs --project cpac-prep --port 18182
uv venv --python 3.12 backend/.venv
uv pip sync --python backend/.venv/Scripts/python.exe --require-hashes backend/requirements-test.lock
uv pip check --python backend/.venv/Scripts/python.exe
npm.cmd --prefix frontend ci --no-audit --no-fund
node scripts/podman.mjs seed
~~~

已有项目专用虚拟环境跳过 `uv venv`。同步与 npm ci 仅在工作树专用环境执行。首次 seed 在本工作树的开发卷迁移并写入虚构数据，完成后停止容器。已有数据时不要再次 seed。该过程不使用自有 MySQL 的 root 口令。

## 3. 日常开发

~~~powershell
node scripts/podman.mjs dev
~~~

看到 `Local development` 后打开该回环地址，例如 `http://127.0.0.1:18182`。用 `demo_leader` 登录，密码只在本地 `.env.local` 查看 `DEMO_PASSWORD`。参照[角色预期](./06-operations.md#deployment)核对。Vite 支持页面热更新，后端改动后按 Ctrl+C 停止并重启。等待数据库容器退出。再次 dev 自动检查迁移，不重新写种子。

| 命令 | 数据与生命周期 | 预期 |
| --- | --- | --- |
| `node scripts/podman.mjs test` | 每次单独的 `cpac_test` 空库，测试自行造数 | 迁移、pytest 配置和 MySQL 集成。确认无意外跳过 |
| `node scripts/podman.mjs smoke` | 每次独立临时 `cpac_demo`，自动迁移、造数、启动服务并退出 | 真实 Vite 代理 → FastAPI → MySQL。会新增虚构项目，不写日常卷 |
| `node scripts/podman.mjs seed` | 工作树持久卷，仅空库使用 | 初始化后退出，不清理已有数据 |
| `node scripts/podman.mjs dev` | 同一工作树路径和项目名共用专属卷 | 只在前台运行，退出保留 MySQL 数据 |

测试与烟测不依赖 `.env.local`。烟测默认用 18179、18180，端口冲突可在本次 PowerShell 设 `$env:CPAC_TEST_PORT = '18280'`。用完可执行 `Remove-Item Env:CPAC_TEST_PORT`。各命令失败时先查退出码和首次错误，不用其他库补跑。

## 4. 隔离与排障

- Windows 脚本用 `wsl.exe --exec` 在工作树内执行 Python 助手，启动 `podman --remote=false`。容器只在 WSL 的 127.0.0.1 上随机映射数据库端口。Windows 端另开回环临时端口，通过 WSL 标准流传递 MySQL 连接。无需 Windows 直接访问 WSL 的 3306，也不修改 NAT、防火墙或 `.wslconfig`。此通道用于开发，不能作为性能基线。
- 容器名为 `cpac-<20位标识>-dev`，开发卷名追加 `-data`。标识来自工作树路径与项目名。移动目录、改项目名或换发行版会选择不同卷。保留配置与原卷，先备份再迁移。改密钥不会改已有数据库用户的密码。
- 提示同名容器占用时，在该发行版用 `podman ps -a --format '{{.Names}} {{.Status}} {{.Ports}}'` 核对本次打印的名称。先联系占用者；若确定为自己异常退出遗留的实例，用 `podman stop` 加该实例全名停止。不得批量停止、清卷或重建其他项目。
- 镜像网络异常时先查 `wsl.exe -d Arch --exec ip -br addr`。有本地镜像和已安装依赖时可用上述流程。若镜像缺失且 WSL 无法联网，先解决镜像供给。端口被占用则改本工作树端口，不能改绑所有网卡。
- 使用 Podman 原生命令管理单个数据库，未假设 `podman compose` 的外部提供方兼容 Docker Compose 的全部参数。容器启动、迁移、HTTP 和浏览器分别留证。Docker Compose 部署仍须单独验证 TC-22。

参考 [Podman run](https://docs.podman.io/en/latest/markdown/podman-run.1.html)、[Podman Compose 提供方](https://docs.podman.io/en/latest/markdown/podman-compose.1.html)、[WSL 网络](https://learn.microsoft.com/en-us/windows/wsl/networking)、[uv 依赖锁](https://docs.astral.sh/uv/pip/compile/)。
