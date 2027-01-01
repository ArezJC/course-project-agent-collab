# 本地开发与环境隔离

离线界面图册可直接用浏览器打开。应用按[技术选型](./10-engineering.md)配置，[本地环境](#stage-0)支持步骤 0、步骤 1 样例追问和[可选的 DeepSeek 联调](#deepseek)。

## 1. 在当前目录交接

按[仓库规则](../../AGENTS.md)在当前目录和分支开发。未经用户明确授权，不另建工作树或分支，不切换分支。开工和交接时在仓库根目录核对以下信息。

~~~sh
git rev-parse --show-toplevel
git branch --show-current
git rev-parse HEAD
git status --short --untracked-files=all
~~~

开发自查、独立 QA 复验和审核依次进行，同一时间只允许一方写入。交接前停止写入，记录候选提交的完整 SHA。QA 按[候选冻结与复验](./16-ai-collaboration.md#candidate-check)核对当前 HEAD、工作区和提交关系。发现版本不符或未提交改动时保留现场，暂停相关复验，不自行清理或切换版本。

## 2. 实现阶段的环境隔离

Arch Linux 本地运行前后端进程，使用 Docker Engine 启动独立的 MySQL 实例。整栈验收计划使用 Docker Compose。不同运行环境分开配置、项目名、卷、临时库和回环端口。从步骤 3 的文件联调开始，每个环境另备独立 RustFS 实例、私有桶、凭据与持久卷。步骤 0 启动器不创建 RustFS。禁止复用个人数据库、存储桶或覆盖其他实例。验收要求见[恢复演练](./19-verification-ops.md)。

## Stage 0

### Arch Linux 环境准备

在仓库根目录运行以下命令。需要 Node.js 24、npm、uv、Python 3.12 和本机 Docker Engine。先检查已安装版本，缺少的系统软件若在 Arch 官方仓库中提供，使用 pacman 按默认路径安装。步骤 0 无需启动整套 Compose 服务。

~~~sh
node --version
npm --version
uv --version
uv python find 3.12
systemctl is-active docker.service
docker --host unix:///var/run/docker.sock version
~~~

启动器固定使用本机 `/var/run/docker.sock`。若服务未启动，可执行 `sudo systemctl start docker.service`。若遇到权限错误，先检查 `id -nG`。经主机管理员授权后，可用 `sudo usermod -aG docker "$USER"` 加入已有的 docker 组，重新登录并重启开发工具后再检查服务端版本。`newgrp docker` 仅对新 shell 及其子进程生效。[Docker 组拥有主机 root 级权限](https://docs.docker.com/engine/install/linux-postinstall/)，不要将套接字开放给所有用户。

启动器只使用本机已有镜像。先运行 `docker --host unix:///var/run/docker.sock image inspect mysql:8.4 --format '{{.Id}}'`。仅当镜像缺失时执行 `docker --host unix:///var/run/docker.sock pull docker.io/library/mysql:8.4`，再核实镜像。

### 构建与演示

首次安装或迁移到 Linux 时按锁文件重建项目依赖。跨平台迁移时不要复用 Windows 的 `backend/.venv` 或 `frontend/node_modules`。先核实并移出旧环境，保留本地配置和数据。逐条检查退出码。

~~~sh
npm --prefix frontend ci --no-audit --no-fund
npm --prefix frontend run build
uv sync --directory backend --locked --python 3.12
uv run --directory backend --frozen python local.py demo
~~~

打开 [本地演示](http://127.0.0.1:8010/)，端口占用可在最后增加 `--port 18010`。演示登录按钮分别建立虚构组长、组员、教师和管理员的真实服务端会话。可在启动前通过当前进程的 `DEMO_PASSWORD` 注入一次性测试口令，使用账号 `leader` 等验证密码登录。未设置时启动器随机生成口令，不显示或保存明文，可直接使用演示按钮。

1. 以组长进入软件工程课，查看自己在两个项目中的不同身份。切换到数据库课，验证只能浏览选题，不能领取或提交。
2. 回到软件工程课，按[选题步骤](#stage-8-2)领取教师发布的项目，刷新后核对需求分析阶段、初始需求、组长与创建事件。复制带项目编号的页面地址。
3. 退出并用组员打开该地址，应提示资源不可用。该课教师可查看，管理员无项目权限。

### 步骤 1 样例追问与需求锁定

演示前先重新构建前端。在同一次演示中以组长进入“实验室设备预约系统”，点击“开始需求追问”。先补充并发预约规则，刷新后应恢复已提交的回答和下一道问题。再提交验收示例，退出并重登，核对两轮回答仍在、项目仍处于需求分析阶段。换组员进入同一项目，只能看到动态中的补答事件，看不到回答正文或追问入口。

样例使用固定问题，初始需求为空时先询问用户和使用场景。补答完成后，组长可在项目概览中查看需求规格说明书草案。规划角色用本地规则检查结构、引用与冲突分支覆盖。样例仅验证流程，语义正确性由组长核对。

1. 检查首轮复核指出缺少冲突分支验收项，复审覆盖 F1、N1、A1 和新增的 A2。换任课教师只显示待决概要。
2. 组长选择“驳回”，填写“需要明确另一方是否获得编号”，确认并刷新。应保留理由且不能锁定旧版。
3. 选择“按意见修订”，将 A2 改成“另一人收到冲突提示，没有预约编号且不新增记录”。提交并重新复核，对照修改前内容。未驳回的待决稿也可直接编辑。
4. 点击“锁定需求”并核对后果，再选择“确认锁定”。项目应进入架构与规划，生成正式版 v1，不自动派发任务。换组员可查看正式版并下载 Markdown，看不到驳回理由。

重登恢复依赖同一个数据库，停止演示会释放临时库。若从 0002 保留了已答完且尚无草案的本地数据，升级后由组长补充冲突分支验收条件再生成草案，读取页面不会触发写入。

启动器为每次运行生成隔离的库名、临时凭据和随机回环映射，执行空库迁移并写入虚构资料。数据放在容器内存文件系统。**Ctrl+C 结束后清理本次容器和临时数据**。异常中断时根据启动时输出的容器名核实状态和归属。该环境不用于存放需要持久保留的课程数据。

<a id="deepseek"></a>
### 步骤 1 可选 DeepSeek 联调

默认 `CPAC_MODEL_MODE=SAMPLE`。只有在确认服务地域、价格、外发范围和费用上限后才启用 REAL。使用官方 [Chat Completions](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/)、[JSON 输出](https://api-docs.deepseek.com/zh-cn/guides/json_mode/)和[非思考模式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)。服务地址为 `https://api.deepseek.com/chat/completions`。配置中的 CN 是预期服务区域，不能保证数据驻留或指定机房。受地域限制的部署应先与服务商核实。

#### 在本地保存密钥

在仓库根目录运行以下命令，按终端提示粘贴密钥并回车。不要把密钥写在命令行、示例文件、聊天或前端环境中。保存和检查均无需 Docker，也不向供应商发送请求。

~~~sh
uv run --directory backend --frozen python local.py set-key
uv run --directory backend --frozen python local.py key-status
~~~

- `set-key` 仅通过无回显输入读取。密钥保存在当前项目的 `backend/.env`，文件权限为 600，关闭终端或重启后仍保留。文件为明文，当前用户及有系统管理权限的用户可读取，避免将该文件同步到共享目录。已有非空密钥时拒绝覆盖。更新空配置前会生成仅当前用户可读写的 `.env.bak.*` 备份。
- `key-status` 只报告文件中是否有值，不能验证供应商是否接受密钥。可用 `stat -c '%a %U %n' backend/.env` 和 `git check-ignore -v backend/.env` 核对权限与忽略规则。Git 只跟踪无密钥的 [示例文件](../../backend/.env.example)，不要强制添加本地配置或备份。
- `local.py demo` 和 `local.py api` 只读取当前项目的 `backend/.env`，不向上查找。仅支持示例中的五个字段，逐行填写 `名称=值`，支持整行注释和成对引号，不执行脚本或变量替换。文件必须属于当前用户，权限为 600 或 400，不接受链接。启动参数优先于进程环境变量，环境变量优先于文件。修改后需重启服务。先前导出过同名密钥时，可在当前终端运行 `unset DEEPSEEK_API_KEY` 后再启动，以使用文件中的值。

#### 启动真实模型演示

保存密钥后默认仍为 SAMPLE。确认费用和外发许可后，启动时显式加 `--deepseek`。默认示例已限定虚构预约案例。Docker 需已运行。本机演示支持直接切换虚构用户，限可信的单人开发环境。

~~~sh
npm --prefix frontend run build
uv run --directory backend --frozen python local.py demo --deepseek
~~~

1. 进入[本机演示](http://127.0.0.1:8010/)，选择组长和“实验室设备预约系统”。核对标签显示 DeepSeek 与 `deepseek-flash`。仅种子项目 1 且标题与需求完全匹配时允许启用。配置缺失会停止启动。打开页面、读取进度及切换身份均不发模型请求。
2. 点击“开始需求追问”才发送第一条请求。只提交虚构内容，例如“同一时段按服务端提交顺序，首位成功。后一位收到冲突提示，预约总数为一”。根据实际问题逐条补答。允许外发初始需求、问答、草案、驳回理由与复核意见。禁填真实个人资料、凭据、代码和附件。常见凭据检查无法识别所有敏感信息。
3. 核对每次尝试的角色、用量与结果。高峰估费按每百万输入 2 元、输出 8 元计算，未计缓存或时段优惠。草案通过复核后仍需组长确认。修订会重新复核。出现失败先核对供应商控制台，未知用量保留预留额度。手动重新发送会新建运行，可能再次计费。测试后用 Ctrl+C 结束，临时库和额度记录同时释放。
4. 全局和项目的 UTC 自然月额度各为 0 至 100000 tokens，默认各 100000，任一为 0 时禁止调用。预留采用请求 UTF-8 字节数加 512 余量及 2048 输出上限。单次输入估算上限 16000，单次超时 40 秒，一次运行最多 4 次、180 秒。按[官方价目](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)的 Flash 高峰输出价每百万 8 元保守估算，10 万 tokens 对应 0.80 元。额度仅约束同一数据库和周期，不是账户硬限额。跨月、重启新库或其他进程使用同一密钥都会影响总账单。

`local.py check` 强制使用样例配置并移除供应商密钥。DeepSeek 测试通过注入响应验证，不会产生付费调用。验收时另行记录真实请求成功与失败、模型标识、时间、用量和脱敏证据，不能拿注入结果代替。

### 验证和开发服务器

<a id="backend-regression"></a>

已安装依赖后，在仓库根目录依次运行前端测试、类型检查与生产构建、后端完整测试。

~~~sh
npm --prefix frontend test
npm --prefix frontend run build
uv run --directory backend --frozen python local.py check
~~~

`check` 在独立的 `APP_ENV=test`、名称以 `_test` 结尾的 MySQL 空库执行 Alembic 和 pytest，不连接正在演示的库。初始迁移为 `0001_foundation`，`0002_requirement_runs` 增加样例追问记录，`0003_srs` 增加草案与正式文档，`0004_model_usage` 增加模型作业及计量，`0005_planning` 增加成员容量和计划派发。前端构建包含 vue-tsc 类型检查。图册内的 U01 明暗两张图片为登录页校园插图的来源，构建时需保留该目录。

只运行单元测试时使用 `uv run --directory backend --frozen python -m pytest -q tests/unit`。其中 `tests/unit/test_local.py` 模拟 Docker 调用，`test_architecture.py` 检查应用导入环和标准、演示两种模式的路由契约。单元测试不会创建 MySQL 实例。

完整回归使用上面的 `local.py check`，同时运行 `tests/unit/` 和 `tests/integration/`。集成测试的隔离库检查和应用 fixture 位于 `tests/integration/conftest.py`，公共请求与样例准备函数位于 `tests/helpers.py`。跨进程用例通过 `tests.integration.test_srs_restart` 启动新解释器。不要把集成测试指向个人数据库。

前端热更新可在两个终端分别运行 `uv run --directory backend --frozen python local.py api` 和 `npm --prefix frontend run dev`，浏览器访问 [Vite 开发地址](http://127.0.0.1:5173/)。改端口时将后端的 `--port` 与前端环境变量 `API_PORT` 对齐，将后端的 `--web-port` 与 Vite 的 `--port` 对齐。并行演示请用独立浏览器配置文件，避免同一主机不同端口共享 Cookie。

标准服务入口为 `backend` 下的 `uv run --frozen uvicorn app.main:create_app --factory --no-access-log`。运行和 Alembic 通过环境变量读取 `DB_HOST`、`DB_PORT`、`DB_NAME`、`DB_USER`、`DB_PASSWORD`，主机和端口默认为 127.0.0.1 和 3306。使用专属空库和迁移账号执行 `uv run --frozen alembic upgrade head`，运行账号单独配置。标准模式设置 `APP_MODE=standard`、`APP_ORIGIN` 为完整 HTTPS 来源（不带尾部斜杠）。不注册演示登录路由，不接受演示账号。标准部署需另行配置同源代理、TLS 和独立账号。步骤 0 未提供正式账户管理、生产部署或恢复验收。

<a id="stage-2"></a>
### 步骤 2 · 本地规则规划与派发

使用上述演示启动方式和虚构组长会话，无需密钥。锁定设备预约 SRS 后打开项目概览。即使开启 DeepSeek 需求演示，规划仍是 SAMPLE，不向外发送计划和成员数据。演示用服务端模板，按“预约”关键词选择预约示例，其余走通用记录示例，不能替代人工语义核对。

1. 点击“生成规划”，核对需求角色首轮指出 A2、第二轮覆盖 A1 和 A2。左侧切换任务，右侧按验收项查看检查编号及周容量。每个有效项目成员默认每周 8 小时，未填写技能时按剩余容量、编号排序。按 UTC 周一分周，按截止周归集本项目本批工时。容量不足的任务留空。
2. 点击“编辑并重审”，修改责任人、局部检查或依赖后提交。将 T1 设为依赖 T3 将出现环，无法确认。修正后再次提交。驳回需填写理由，组长可对驳回稿再编辑。编辑以整份候选为单位，旧待决立即失效。
3. 核对任务数和未分配项，选择“派发任务”及“确认派发”。正式需求、架构和 WBS 的 Markdown 可下载。刷新后项目进入开发，显示派发时的任务快照。任务认领、移交和开发阶段的任务操作由步骤 4 处理。

<a id="stage-3"></a>
## P0 步骤 3 · 私有仓库验证

在 Linux 使用项目锁文件同步后端依赖。完整回归需要 Git、prlimit、Poppler、Docker、MySQL 8.4 和本机缓存的 RustFS 镜像。镜像固定为 `rustfs/rustfs@sha256:2b7ab5b97481d4670de29826b09999ec809ad94e1825cec39642023477742620`。启动器使用 `--pull=never`。从仓库根目录运行 `uv run --directory backend --frozen python local.py check`。自动化测试只读写本地临时 Git 对象，使用真实临时 MySQL 和 RustFS。单元测试不需要 Docker。

真实演示另需 OpenSSH、prlimit 和已核验的 github.com 主机密钥。仅用于本人批准、只含虚构资料的独立私有测试仓库。由仓库管理者登记单仓只读部署公钥，将本机仓库外的专属私钥文件绝对路径放入环境变量 `CPAC_DEPLOY_IDENTITY`，文件归本人且权限为 600。不要把私钥写进项目、命令行、浏览器或日志。核对环境后将下例的 owner/repo 替换成获准仓库。

```sh
npm --prefix frontend run build
uv run --directory backend --frozen python local.py demo --github-fixture owner/repo
```

访问回环端口 8010，选组长和实验室设备预约系统。验证绑定，读取分支，核对完整 SHA 后确认取件。查看校验结果并下载 ZIP，比对页面 SHA-256。解绑后再下载同一份，组员和任课教师可复查。管理操作只向演示项目 1 的指定组长开放。演示身份可直接选择，因此绝不能接入真实课程数据、共享部署或对外监听。仓库演示固定样例模型，不加载模型密钥。普通演示不挂载这些路由。

该演示为单机临时环境。启动器用随机凭据和独占回环端口创建一次性 RustFS 实例、私有桶并确认匿名读取返回 403。实例管理凭据仅用于这套隔离环境。MySQL 与 RustFS 都使用 tmpfs，正常退出销毁本轮实例和全部验证材料，包括未登记的对象。若需留存，请在退出前下载。应用解绑立即阻止本次绑定继续取件，GitHub 部署密钥由仓库管理者在平台单独撤销。

<a id="stage-4"></a>
## P0 步骤 4 · 团队协作

沿用普通演示和完整回归命令。自动化回归在独立 MySQL 测试资格、移交和任务并发，源码开始使用本地模拟分支头。真实 GitHub 读取仅在获授权后按[单仓演示](#stage-3)开启。不要将此模式用于真实课程数据。

1. 以教师进入课程大厅，展开课程管理，测试建课、立项资格和三档辅助策略。虚构组长、组员和另一组学生的编号分别为 1、2、3。每个学生可在大厅编辑本人技能与周容量。
2. 以组长进入实验室设备预约系统。已有组员 2。完成样例追问、锁定和规划确认。任务看板展示实际责任，原规划仍作为派发时的记录。仅授权演示项目 1 的预设组长可绑定测试仓库。
3. 独立浏览器会话分别以组长和组员进入。将 T3 分配给组员，T1、T3 可并行开始，T2 等待 T1。核对源码任务的完整起始 SHA。报告无需仓库。没有绑定时源码开始会拒绝，不能跳过基线。
4. 组长指定有效成员，目标接受后再看两人的权限。教师确认失联等异常并填写原因后可应急指定。原组长的仓库绑定、在途操作和未用授权会失效，已有快照保留。单仓演示不会自动把私钥授权给继任者。旧组长重新获任后可用原授权重新绑定。教师撤销选课资格会使该生在这门课的所有小组身份失效，重新选课不会恢复原项目权限。
5. 开发辅助策略设置与任务看板已接入。在审任务转派需先明确撤回，见[交付审查](#stage-5)。

<a id="stage-5"></a>
## P0 步骤 5 · 任务辅助、交付和审查

继续使用步骤 3 的临时镜像、回环端口和虚构资料。报告单测及完整回归另需 Linux 的 prlimit 和 Poppler。Arch Linux 可用 `pacman -Q util-linux poppler` 核对。按锁文件同步依赖。报告演示无需仓库或模型凭据。

```sh
npm --prefix frontend run build
uv run --directory backend --frozen python local.py demo --delivery
```

1. 教师设置课程辅助策略。组长完成需求确认，在派发前编辑计划，选择一个无前置的 REPORT 任务，列明以顿号分隔的必交章节，分配给有容量的组员。可以将其他任务设为待认领。确认重审并派发。
2. 组员开始自己的任务。OFF 时无辅助入口，脚手架只给结构，FULL 可查本地样例和上一轮整改建议。辅助不会代为提交。上传 DOCX 或 PDF，最大 10 MiB，PDF 至多 120 页。DOCX 仅支持普通 OOXML 文档，不含外部关系、宏及嵌入对象。
3. 先传部分明确章节观察退回，再补齐章节重新送审。无法可靠定位、扫描件与语义判断交教师。任课教师查看检查编号、段落或页码，核对原件后填写理由，选择原件重试、退回或通过。版本记录按新到旧展示。组长在审转派须确认撤回。
4. 源码联调仅在另有明确授权后使用[步骤 3](#stage-3)的 `--github-fixture`，该模式也启用报告原件。项目 1 的组长先绑定。任务负责人开始时记录默认分支 SHA，送审时读取分支并确认完整 SHA。分支移动后重新确认，缺少精确约定路径或文件为空会退回。首版比较同绑定起始 SHA，重提比较同绑定前版。无法比较时显示差异不可用。重试与下载只读冻结快照，不执行其中的内容。
5. 关闭启动器会释放临时 MySQL、RustFS 和材料。此处为本机样例与规则审查，未接通收费审查模型、持久卷、生产级文件隔离或全项目集成验收。

<a id="stage-6"></a>
## P0 步骤 6 · 进度督导、统计和文档中心

按[步骤 5](#stage-5)构建前端，在根目录执行 `uv run --directory backend --frozen python local.py demo --delivery`。临时 MySQL 启动时迁移至 `0009_progress`，RustFS 使用独立私有桶。无需仓库或模型授权。仅启动普通演示时，Markdown 由 MySQL 正文直接提供，无法验证存储副本。

1. 组长在虚构项目确认需求、派发规划，保留硬前置。打开项目概览的“进度督导”。服务启动后每分钟检查是否有到期项目，开发阶段首次在下一次检查时巡检，以后每 30 分钟一次。任课教师可点“立即巡检”。对照风险编号和发现时间，事实不变时两者都保持不变。
2. 组长或教师选择“生成或查看本周周报”。课程默认按上海时间周一零点划周。每周首次请求冻结当时结果，同周再次请求打开原版。风险解释和规划咨询均为本地样例，建议由人决定是否采纳。周报没有自动外发。
3. 在“贡献统计”展开成员查看任务明细。对照转派前后和首次收到辅助前后的数字。截止输入按浏览器本地时间解释，留空按当前时点读取。时间轴可回放最近 100 条人和系统事件，包含文档入口。项目用量仅在查看当前统计时展示，管理员在大厅查看脱敏汇总。
4. 在“文档中心”按类型、当前版或历史版筛选。核对 SRS、架构、WBS 和周报。按步骤 5 产生审查意见及教师结论，分别对照提交号、轮次、版本和原始证据。教师决定不会覆盖先前发布的意见。导出报错时在线正文仍可阅读，恢复后重试所选版本。

完整回归沿用[后端验证](#backend-regression)及前端测试、构建。真实供应商督导、生产定时服务、持久卷配套恢复和项目验收报告不在本机演示内。

<a id="stage-7"></a>
## 步骤 7 · 验收与本机隔离演练

[验收接口](./14-api-guide.md#stage-7) · [交接记录](./11-work-plan.md#stage-7) · [恢复目标](./19-verification-ops.md)

步骤 5 的 `demo --delivery` 可验证纯报告项目。把规划任务改为 REPORT 并确认对应交付章节，完成送审和教师复核后由组长发起验收。教师逐项填写评价，退回时核对依赖预览与整改范围。重提复核后组长另建轮次。归档后核对原件、各轮记录和文档中心的验收报告。含源码时仍需步骤 3 的单独授权。常规回归仅用离线 Git 对象。

另有仅面向本机、虚构数据的 Compose 演练。需要本机 Docker、Compose、Python、uv、Node 24 和已准备的前端依赖。首次构建须能获取 Dockerfile 和 compose.yaml 中按摘要指定的镜像、Debian 容器软件包和 uv 锁定的 Python 依赖。在仓库根目录执行以下命令，后端变更后重新构建镜像。

```sh
python deploy/build.py
uv run --directory backend --frozen python rehearsal.py demo
uv run --directory backend --frozen python rehearsal.py upgrade
uv run --directory backend --frozen python rehearsal.py recovery
uv run --directory backend --frozen python rehearsal.py load
```

- 每个命令独立运行。demo 创建已送验的虚构报告项目，按终端输出的回环地址以教师身份打开对应项目，回车结束。其他演练自动退出。前端构建使用临时目录。每次使用随机项目名和凭据，只释放该次容器、网络和卷。不要在个人环境执行清卷操作。
- upgrade 在 0010 演示库模拟取件中断和模型已发出但未结算，升至 0013 后再重启，并在尚无选题的演示库回退至 0011 后重新升级。确认旧项目、过期租约、未知用量和两层预留。
- recovery 从空卷初始化，停 Web 和 API 后在内存按同一恢复点提取数据库与索引引用的原件。会话表仅备份结构，排除历史会话、导出副本与缓存。重启核对后停止整个源环境，再用备份恢复至新卷，确认重登前会话数为零。新卷恢复前检查空库，逐个核对证据长度与 SHA-256，重登并验证待决、派发重放、导出重建及故障阻断。演练中的故障注入只针对本次虚构数据，不能用于真实备份。
- load 经过同源代理，10 个虚构账号各有 20 任务的项目。预热后每轮每人 10 次读任务、领取预先发布的命题、样例追问和 SSE，重复 3 轮。P50/P95 取向上取整的顺序统计量，异常计错并按无穷大计时。首条有效事件从发出追问算到收到 NEEDS_HUMAN。真实模型首段、排队及全程需另行实测。

[Compose 定义](../../deploy/compose.yaml)仅开放 127.0.0.1 的 Web 端口。Nginx 关闭代理缓冲，API 内运行后台任务。MySQL 与 RustFS 通过内部网络使用独立卷。应用启动检查私有桶读写和匿名 403。容器演示用同一环境的数据库迁移与运行账号、桶初始化与运行凭据，仅处理虚构材料。禁止复用为标准部署。正式 TLS、密钥托管、迁移与运行最小权限分离、对象生命周期和外部集成另按[部署设计](./06-operations.md#deployment)验收。不要输出展开的 Compose 环境。

<a id="stage-8"></a>
## 步骤 8 · 平台扩展与实验

[接口](./14-api-guide.md#stage-8) · [实验包](./28-evaluation.md#offline) · [交接记录](./11-work-plan.md#stage-8)

- 使用步骤 5 的 `--delivery` 演示。组长进入开发阶段后提出 A2 提示修订，检查影响范围、旧版与新版本。负责人在被退回的提交上附补证，教师受理后核对新轮次，下载原件和独立补证。文档中心按版本下载可用的 Word 文件。
- 完整回归沿用 `uv run --directory backend --frozen python local.py check`。平台取件使用离线 Git 对象，推送使用临时随机密钥及服务端模拟身份映射。未注入 Hook 时关闭回调。Gitee 适配器要求可信核验器证明部署公钥、目标仓库、单仓和只读范围，证明有效期不超过五分钟。专用平台配置见[步骤 8 平台扩展](#stage-8-platform)。不要用真实地址或个人凭据替换测试夹具。
- 步骤 7 的构建与 Compose 现在使用 cpac-demo-api:0013-admin。先执行 `python deploy/build.py`，然后分别执行 `uv run --directory backend --frozen python rehearsal.py upgrade` 与 `uv run --directory backend --frozen python rehearsal.py recovery`。恢复覆盖换版、重审补证、配套备份、停机还原和 Markdown / Word 逐字节重建，演练后自动释放临时环境。
- `uv run --directory backend --frozen python -m pytest -q tests/unit/test_evaluation.py` 用合成输入验证离线实验工具。按[评测说明](./28-evaluation.md#offline)准备一份人工核验表。真实双平台联调、模型运行和按统一标准核验的结果须单独取证。

<a id="stage-8-1"></a>
### 8.1 · LangGraph 编排与恢复

[运行契约](./03-contracts.md) · [节点详情](./14-api-guide.md#stage-8-1) · [验证记录](./11-work-plan.md#stage-8-1-checks)

沿用 Python 3.12 和 backend 的 uv 锁文件。前端与容器仍按步骤 7 构建，依赖变更后需重建镜像。默认 SAMPLE 不请求模型。无需配置追踪服务或额外数据库。以下命令从仓库根目录执行。

```sh
uv lock --directory backend --check
uv run --directory backend --frozen python -m pytest -q tests/unit/test_workflow.py tests/unit/test_graph_events.py
uv run --directory backend --frozen python local.py check
```

容器无法访问 Python 包索引时，可在宿主机使用 Python 3.11 以上运行 `python deploy/build.py --wheelhouse "$WHEELHOUSE"`。先将 WHEELHOUSE 指向仓库外专用目录，放入与目标镜像 Python 3.12、Linux 架构和 glibc 兼容的全部生产 wheel。可用 `uv export --directory backend --frozen --no-dev --no-emit-project --no-header` 核对版本和摘要。脚本仅复制通过摘要检查的普通 wheel 文件，容器内 pip 禁用索引并再次按包名和哈希校验，缺包即失败。该模式只替代 pip 下载，基础镜像和系统包仍需可用缓存或网络。

- 前两条检查依赖及注入节点、SSE 的行为。完整回归需要本机 Docker 服务、MySQL 和 RustFS 镜像。模型请求由测试替身接管。跨进程用例仅允许在启动器创建的本机测试库运行。
- 现有虚构需求案例接入需求分析和架构复核。复核默认一批四项、串行，测试可在服务侧注入每批两项、最多两路并发。每次运行默认最多四次请求，预算或次数不足则停止，禁止用部分批次生成门禁。手工修改从复核开始，争议最多修订一次。既有本地规则样例保留。
- 恢复扫描与超时清算分开，每五秒扫描限定项目，单进程最多同时领取两次运行。领取后初始租约 15 秒，调用时延长为单次超时加 15 秒，仍受总截止时间约束。网络等待期间无数据库事务。重启后须等旧租约失效。等待人的决定只回读业务记录。
- 发送不明保持 UNKNOWN 和双层预留，已结算但缺少对应校验结果时停止，禁止用新请求掩盖中断。默认不重试。仅在服务端显式开启且传输确认 NOT_SENT 时允许重试一次，原预留释放，新尝试独立计数。无外发授权时只运行上述测试。

<a id="stage-8-2"></a>
### 8.2 · 课程命题、自拟选题与需求规划复核

[选题接口](./14-api-guide.md#stage-8-2) · [实测页面](./ui-v1/README.md#topics) · [开发自查](./11-work-plan.md#stage-8-2-checks)

1. 在仓库根目录执行 `npm --prefix frontend run build`、`uv run --directory backend --frozen python local.py demo --delivery`。保持 SAMPLE，使用虚构账号。以教师进入软件工程课的“发布与审核选题”，发布设备预约项目。填写未来截止时间、项目要求和两条标准，每行一条。
2. 退出后以组长进入同课“选题与立项”。确认领取，核对项目身份、初始阶段和来源 v1。教师修订同一题目后，原项目仍读 v1。切换到无许可的组员，确认不能立项。
3. 在同课另提自拟题。待审期间不能再领取。教师填写理由退回，组长在“我的提案”中修改重提。教师核对 v2 后通过，打开新项目，检查旧意见和新版记录。
4. 组长补答并确认需求，核对 C1、C2 只读。规划页试删一项标准的所有检查或将任务排到课程截止后，重审必须提示问题且不能派发。任务按 UTC 日末到期，课程不足一个 UTC 日末时须在立项前调整期限。核对修改稿、确认派发后可按步骤 7 验证纯报告归档。
5. 运行 `uv run --directory backend --frozen python local.py check`。测试使用临时 MySQL、RustFS 和注入模型响应。旧库升级、回退与备份恢复按步骤 7 验证。降级会丢失新选题记录，只在未写选题的隔离库演练。

默认真实需求授权 FICTIONAL_SRS 不包括规划。另获虚构项目的材料外发和费用授权后，才可在演示进程显式设定 `CPAC_MODEL_SCOPE=FICTIONAL_SRS_PLAN`，按步骤 1 启动 DeepSeek 演示。仍只允许固定种子项目 1。组长确认需求后可选择模型规划，发送前核对正式需求、组员编号、技能、容量、草案和反馈。每次运行默认最多四次调用，首稿最多修订复审一次。中断、超额或缺批时不派发，需人工处理。新选题不自动取得真实模型授权。

<a id="stage-8-3"></a>
### 8.3 · 报告审查、开发辅助与整改

[请求契约](./14-api-guide.md#stage-8-3) · [协作验收](./05-acceptance.md#agent-checks)

- 无需外发即可执行 `uv run --directory backend --frozen python -m pytest -q tests/unit/test_delivery_agents.py`。完整回归使用 `uv run --directory backend --frozen python local.py check`，模型只走注入响应。
- 取得虚构预约项目的报告片段、检查项、所选整改依据和费用授权后，在仓库根目录构建前端，再运行 `CPAC_MODEL_SCOPE=FICTIONAL_DELIVERY uv run --directory backend --frozen python local.py demo --deepseek --delivery`。使用已配置的服务端凭据。仅开放种子项目 1，需求和规划使用本地样例。启动命令不修改配置文件。
- 组长确认需求后编辑规划，保留可独立开展的报告任务，分给组员并确认派发。将验收条件中的单人预约和并发互斥分别映射到报告检查项。组员开始任务并上传虚构 DOCX 或 PDF。每个约定章节单独一行，标题后用中文冒号写必要的证据，避免任何身份信息。无关段落、原件、源码、申诉补证不发送。
- 组员在待复核的报告上主动请求审查。逐项核对定位和建议，教师回读原件后独立决定。缺章、无法可靠解析和已撤回的轮次不送模型。教师退回后由本人选择一项求助，FULL 才可调用，OFF 禁止辅助，脚手架只用固定模板。核查本人可见性、降权、重提、历史原件和时间轴。
- 核对项目与管理员用量，未知发送禁止自动重发。退出后仅清理本次临时实例。真实 Git 平台、课程材料、外部追踪均不在此范围。

<a id="stage-8-4"></a>
### 8.4 · 督导、规划咨询与教师验收

[请求契约](./14-api-guide.md#stage-8-4) · [联调记录](./11-work-plan.md#stage-8-4-live) · [协作验收](./05-acceptance.md#agent-checks)

1. 离线执行 `uv run --directory backend --frozen python -m pytest -q tests/unit/test_supervision.py`。完整回归执行 `uv run --directory backend --frozen python local.py check`，使用本机临时 MySQL、RustFS、本地 Git 对象与注入响应。无需配置真实供应商。
2. 仅在获准向 DeepSeek 发送虚构预约项目必要风险、任务检查项和验收证据引用并使用额度后，先构建前端，再运行 `CPAC_MODEL_SCOPE=FICTIONAL_SUPERVISION uv run --directory backend --frozen python local.py demo --deepseek --delivery`。配置只对该进程生效。种子项目 1 用本地需求和规划，保留两个有硬前置的报告任务，另留一项独立任务。
3. 教师立即巡检，组长在进度督导中主动请求解释。核对同一风险编号的意见和一次规划咨询，重扫后用量不变。生成周报并由另一身份打开同周原文。用任务看板改派后，旧建议应从当前风险中消失。定时巡检不自动调用供应商。
4. 责任人依次交付，教师逐项审查。组长发起纯报告验收，任课教师请求汇总，核对每项的任务、提交与证据编号。退回时包含硬依赖下游，独立任务保留。重提后新建轮次再核验。漏合并场景用[本地取件测试](../../backend/tests/integration/test_acceptance.py)验证，普通演示命令没有源码仓库授权。
5. 对照项目与管理员用量，分别核查本地规则、模型建议和人工决定。模型不可用仍按规则和原件复核。未知发送不重发。不得连接未经授权的 Git 平台或执行学生代码。

<a id="stage-8-5"></a>
### 8.5 · 五角色协作回放与验证

[联调记录](./11-work-plan.md#stage-8-5-live) · [接口](./14-api-guide.md#stage-8-5) · [脱敏记录](./evidence/stage-8-5.csv)

**离线复算。** 在仓库根目录执行以下命令。复算使用冻结的输入和输出单价，每百万 Token 分别为 2 元和 8 元，不联网、不读取服务端密钥。

~~~sh
uv run --directory backend --frozen python replay.py ../docs/development/evidence/stage-8-5.csv
uv run --directory backend --frozen python -m pytest -q tests/unit/test_replay.py
~~~

**业务回放。** 仅在五角色材料外发及费用均获准后，构建前端并运行 `CPAC_MODEL_SCOPE=FICTIONAL_REPLAY uv run --directory backend --frozen python local.py demo --deepseek --delivery`。只开放原始种子项目 1。保持同一个临时库，退出演示会销毁数据。原有独立授权范围继续有效。普通演示可用两个有硬依赖的报告任务，无真实 Git 许可时不可启用外部取件。

1. 按 8.2 用组长身份补答预约互斥规则，核对需求修订、规划复审和门禁。锁定需求后反查真实规划，主动漏掉 A2 再补齐，核对需人工处理和一次派发。
2. 按 8.4 触发阻塞、规划咨询和周报，组长核对前置后决定改派。按步骤 8 预览变更，分别取消和确认。按 8.3 交付虚构报告、教师退回、组员本人选一项整改求助，重提后再次核验。以教师身份进行项目验收和重验，核对历史版本与任务范围。
3. 项目和平台按尝试复算。只记录必要编号、摘要、状态、计量与耗时。遇到未知发送停止，未得到授权不得扩大样本。跨进程中断、撤权、漏批和本机 Git 取证由 `local.py check` 使用注入响应覆盖。

**独立批次对比。** 此项在第一步锁定需求之前进行。本次使用同库进程内应用客户端，每次在前一运行结束后重新创建应用，保留同一 MySQL 与 RustFS。用进程环境变量 `CPAC_REPLAY_WORKERS` 选 1 或 2，仅回放范围读取，勿写入 .env。不设置时沿用单批四项。对比时每批两项，先 F1、N1，再 A1、A2。只比较人工修订后的独立首轮复核，不并行起草、修订和人工决定。首稿和后续业务操作使用默认配置。

- 固定同一补答与两份完整候选稿，乙只在甲的 A1 中细化报告保留内容。按甲串、乙双、甲双、乙串、甲双、乙串、甲串、乙双顺序依次修订。每次从当前待决版本提交，不在两个配对请求之间添加驳回反馈。配对校验稿件和每批实际请求体的 SHA-256，不以配置相关的恢复摘要判定输入相同。
- 墙钟时间从发起修订请求前至读取终态详情后，使用单调时钟，每个运行只计一次。每批一行，按节点编号关联尝试和 checked_ids。按预先约定的配对数复算，默认四对。缺记录或配对不一致拒绝汇总。失败行保留 FAILED，UNKNOWN 用量留空单列。该表适用于每次两批各一次尝试的对比。若发生重试或追加修订，应另列完整运行和费用，不能删去额外尝试套用该表。

<a id="stage-8-platform"></a>
## 步骤 8 平台扩展与开发期换版

先按步骤 5 启动本机交付演示。开发阶段用组长账号进入需求变更，选择“增删需求、任务与依赖”。可在未启用真实 Git 的情况下使用报告任务。对照[换版接口](./14-api-guide.md#stage-8-platform)核对预览、撤销与确认，检查旧文档、已退役任务历史和新一轮教师验收。

默认不接入真实仓库。沿用步骤 3 的仓库、SSH 主机和单仓只读部署身份约束。GitHub 使用原有专属部署密钥探测，Gitee 同时检查仓库元数据、实时部署公钥及可信部署方的只读独占证明。只在取得指定虚构私有仓外联授权后，使用本机演示项目 1、组长 1 和仓库外的 UTF-8 JSON 专属配置。该模式与 --github-fixture、--deepseek 互斥。下面的变量只传递文件路径。

```sh
uv run --directory backend --frozen python local.py demo --platform-fixture "$PLATFORM_FILE"
```

- 配置文件、证明文件均为本用户独立普通文件，绝对路径，权限 400 或 600，最多 16 KiB。部署私钥路径仍走 CPAC_DEPLOY_IDENTITY，权限 600，不能使用个人密钥。配置不会自动读取其他工作树。不要在版本库、命令行或工单中写入凭据。
- 配置含 project、actor（均为整数 1）、platform（GITHUB 或 GITEE）、repository（owner/repo）、repository_id（平台数字编号）。Gitee 还需要 reader（服务端获准的只读 API 凭据）和 proof（独立证明文件的路径）。缺少 binding_version 时不注册推送入口。
- 证明由可信部署管理方核验后短时签发，包含 repository、repository_id、key_id、public_sha256（公钥类型、一个空格、Base64 公钥主体的 SHA-256 十六进制）、read_only 与 single_repository（必须均为 true）、expires_at（Unix 秒，未来最多 300 秒）。每次 refs 或 fetch 重新读取。不能从拉取成功或密钥列表自行推断单仓只读，平台查询与独立证明任何一侧失败均拒绝。若部署方没有独占控制能力就保持关闭。
- 接收推送时指定 binding_version 和本版独有的 hook_secret（至少 32 字节）。可选 accounts 为对象数组，每项含 member_id、platform_id 和经该成员授权的专用身份查询凭据 credential。两侧编号均不得重复。部署端负责核验站内成员关系和凭据归属，运行时调用平台本人接口验证平台数字编号，组内有效性在项目锁内再次核验。仅统计本版活动。换绑须轮换密钥并使用新版本配置，勿将演示服务整体暴露到公网。
- [Gitee API 规格](https://gitee.com/api/v5/swagger_doc.json)用于仓库、公钥、事件与本人查询，[GitHub 本人接口](https://docs.github.com/en/rest/users/users#get-the-authenticated-user)核验 GitHub 账号。固定 HTTPS 主机，只用请求头传递凭据，禁止重定向。若专属环境不支持 Bearer、限定权限或提供的事件字段不足，保留拒绝或未知结果，不降级为 URL 携带凭据。平台兼容性以真实专属环境的验证记录为准。

<a id="stage-9-backend"></a>
## 步骤 9 · 管理员后端

[后台接口](./14-api-guide.md#admin)覆盖师生、授权、学院专业班级、五角色配置、监控与用量、故障与操作审计。页面接入与操作见 [U13](#stage-9-ui)。标准与演示应用均注册管理接口，演示账号与正式师生隔离。仅用下列命令在仓库根目录复现开发自查。

~~~sh
uv run --directory backend --offline --frozen python local.py check
python deploy/build.py
uv run --directory backend --offline --frozen python rehearsal.py upgrade
uv run --directory backend --offline --frozen python rehearsal.py recovery
~~~

完整回归在临时库中使用虚构管理员和师生模拟标准 HTTPS 会话。演练使用本机镜像，前端在临时目录中重新构建。演示账号仅限本机独立的临时数据库。管理员可在演示环境新建禁用的虚构师生，这些账号不能通过演示快捷登录。标准环境未启用演示专用的模型调用和存储路由。

### 受控初始化

部署负责人先确认正式环境的 HTTPS 来源和独立数据库，核对账号本人。仅在初始化正式环境且已获授权时使用下列命令。第一条只用于预置首个管理员，第二条用于后台新建的禁用师生。请替换示例账号和显示名，口令由本人在终端按提示输入两次，长度 12～256 个字符。命令不支持重置、覆盖或在演示模式运行。

~~~sh
uv run --directory backend --frozen python -m app.modules.admin.credentials manager --bootstrap "平台管理员"
uv run --directory backend --frozen python -m app.modules.admin.credentials teacher01
~~~

师生初始化成功后仍为禁用。管理员刷新资料取得新 ETag，再单独启用。禁用、重新启用、切换角色和变更建课权会递增授权版本并撤销全部会话。已发送的模型请求仍结算，失效授权不能发布在途结果。个人辅助读取和重放也要复验授权代次。教师失去建课权仍可管理本人原有课程。

### 迁移与恢复

升级前停写、排空作业、备份并核对数据库和原件。迁移 0013_admin 清理旧会话，保留原教师建课权限，不猜测历史归属和运行版本。配置恢复须把旧参数重新发布成新版本。只有无新增平台数据的临时演练库允许执行结构回退。正式环境使用升级前备份和配套旧镜像，避免丢失新账号、审计或配置记录。

新镜像 cpac-demo-api:0013-admin 保留原演练隔离策略。恢复比对账号状态、角色配置、运行映射、审计和命令回执，复查重登与旧发布请求重放。旧会话行不纳入备份。

<a id="stage-9-ui"></a>
## 步骤 9 · U13 管理工作区

在仓库根目录运行前端测试、构建并启动隔离演示。使用同一版本的前后端，登录与恢复会话均需返回 user.can_create_course。默认不启用外部集成。

~~~sh
npm --prefix frontend test
npm --prefix frontend run build
uv run --directory backend --offline --frozen python local.py demo
~~~

访问 [本机演示](http://127.0.0.1:8010/)，选择管理员。管理员进入 `#admin/users`，不请求课程列表。教师和学生进入原有前台，直接输入后台地址显示无访问权限。教师仅在拥有建课权时看到建课表单，原课程管理独立判断。后台支持左右方向键以及 Home、End 切换页签，切换语言、主题和页签保留本会话未提交表单。

| 页签地址 | 复验动作 |
| --- | --- |
| `#admin/directory` | 依次新增学院、专业、班级。切换上级后子级选择清空。核对重码、在用资料停用、改名与恢复 |
| `#admin/users` | 先按账号、姓名、归属和状态查询，再新增师生。空演示库不列出演示账号。未初始化无法启用，完整启停用例见[隔离测试](../../backend/tests/integration/test_admin.py) |
| `#admin/access` | 选择账号，核对原身份、归属和建课权，再修改、填写原因并确认。切换角色清空不适用归属 |
| `#admin/agents` | 选择角色，修改范围内的上限，填写原因并核对差异。发布后载入旧值，再次发布生成新版本。不要启用真实模型 |
| `#admin/monitor` | 输入本地时间，查询时转为 UTC 左闭右开区间。角色和模型筛选只影响用量。无样本、未知和数值零分开显示 |
| `#admin/logs` | 按请求编号从审计查故障或反查，核对成功、拒绝、失败记录和版本。无修改、删除和下载原文按钮 |

两个管理员标签页同时编辑同一账号，先保存一页，另一页提交应收到版本冲突，点击刷新核对新值再操作。退出后所有同源页面清除后台内容。恢复焦点、后台请求和每 30 秒的会话检查均可发现权限变化。写入结果不明时保留原表单，使用相同内容与版本重试。正式账号初始化流程见[受控初始化](#受控初始化)，不在演示页面录入口令。
