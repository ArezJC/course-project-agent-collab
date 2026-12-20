# 课程项目智能体协作台

毕设：《基于角色分工的课程项目智能体协作管理系统》。**DEV-010 阶段源码**覆盖登录、按权限查看课程与项目、具有资格的学生立项并成为组长。只用于隔离的开发和演示，不是已验收版本或可公网部署的服务。

## 拉取后本地开发

在本地 Codex 打开自己的工作树目录，入口为 [AGENTS.md](./AGENTS.md) 和 [开发入口](./docs/development/README.md)。先看[技术选型和工程约定](./docs/development/10-engineering.md)及[开发顺序与交接](./docs/development/11-work-plan.md)，再按环境选下面一条路径。

从空目录开始：

~~~sh
git clone https://github.com/ArezJC/course-project-agent-collab.git
cd course-project-agent-collab
~~~

### Windows 日常开发 · WSL 2 + Podman

按[本机手册](./docs/development/podman-wsl.md)首次安装依赖并初始化一次开发卷，随后在独立工作树根目录运行下列命令。应用使用 Windows 的 Node 24 和 Python 3.12，数据库使用 WSL 本机的 MySQL 8.4 镜像。无需个人数据库的口令。

~~~powershell
node scripts/podman.mjs dev
~~~

按输出地址打开页面。独立集成测试用 `node scripts/podman.mjs test`，跨端烟测用 `node scripts/podman.mjs smoke`，均使用独立临时库。停止 dev 后保留该工作树的开发卷。

### Docker Compose 整栈验证

按[本地开发与并行隔离](./docs/development/local-development.md)准备 Docker Compose v2 和 Node.js 24。以下为首次空库流程，再次启动跳过初始化和 seed。如同机已有其他实例，选不同项目名与未占用的回环端口。

~~~sh
node scripts/init-local-env.mjs --project cpac-workbench --port 8080
node scripts/dev.mjs config
node scripts/dev.mjs up
node scripts/dev.mjs status
node scripts/dev.mjs seed
node scripts/dev.mjs smoke
~~~

以对应端口打开 `http://127.0.0.1:8080`（示例使用 8080）。登录账号 `demo_leader`，密码是本工作树 `.env.local` 的 `DEMO_PASSWORD` 值。该文件不提交、不复制进日志。选 DEMO-A，填项目题目与原始需求，立项后查看组长身份和需求分析阶段。前端主题与中英界面可独立切换，作品文字不自动翻译。HTTP smoke 会在虚构数据库创建一个示例项目，不清空数据。

`node scripts/dev.mjs down` 只停止本工作树的 Compose 项目并保留卷。不要把开发服务、数据库或演示账号对外开放。

## 开发资料

[同仓需求、设计、验收和运维基线](./docs/development/README.md)按 Docs-as-Code 维护。

- [开发前准备清单与待决项](./docs/development/20-readiness.md)
- [五类业务智能体设计](./docs/development/15-agents.md) · [AI 协作开发规范](./docs/development/16-ai-collaboration.md)
- [P0 多智能体协作设计与七篇文档索引](./docs/development/22-collaboration.md) · [评测与用例](./docs/development/28-evaluation.md)
- [Token 成本治理](./docs/development/29-token-governance.md) · [混合模型路由](./docs/development/30-model-routing.md) · [多供应商接入](./docs/development/31-provider-integration.md) · [离线算例](./docs/development/32-cost-evaluation.md)
- [UI 设计规范 v1.0](./docs/development/08-ui-style.md) · [14 页交互说明](./docs/development/17-pages.md) · [30 张高保真效果图](./docs/development/ui-v1/README.md) · [离线图册](./docs/development/ui-v1/index.html) · [早期流程原型](./docs/development/prototype.html)
- [首版复核：原稿差异、待决项与开发顺序](./docs/development/07-baseline-review.md)
- [DEV-010 架构与接口](./docs/development/architecture.md)
- [验收与未验证项](./docs/development/acceptance.md)
- [需求变更与合并规则](./docs/development/change-management.md)

阶段源码不能替代部署或验收结果。真实 npm/Vue 构建、Compose/MySQL、浏览器及多实例并启的验证状态以验收记录为准。前端使用 `npm ci`，Python 运行与测试依赖分别锁定并校验哈希。镜像系列标签尚未固定摘要。
