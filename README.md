# 基于角色分工的课程项目智能体协作系统设计与实现

**P1 步骤 8.2 · 课程选题**　教师可发布命题、退回或批准提案。学生领取命题或自拟选题，立项后按固定版本的课程要求、期限和验收标准拆解任务。[演示与双向复核](./docs/development/local-development.md#stage-8-2)默认不调用外部模型。

**H2.0 · P0 步骤 0** 已实现登录、课程与项目大厅、创建项目、项目概览及成员读取。可在隔离 MySQL 上体验不同身份的权限边界。请按[本地运行与验证](./docs/development/local-development.md#stage-0)安装依赖、构建前端并启动演示。演示数据仅在本次运行期间保留。

**P0 步骤 1 · 本地样例** 以组长身份打开“实验室设备预约系统”，在项目概览点击“开始需求追问”。补答后可查看带编号的需求草案和规划角色的规则复核意见，驳回、修改并重新复核。确认锁定后生成正式需求规格说明书 v1，项目进入架构与规划。成员和任课教师可阅读并下载 Markdown。样例不调用外部模型，不派发任务。演示结束后数据随临时库释放。

**P0 步骤 1 · DeepSeek** 可在演示库对虚构的设备预约案例[显式启用 deepseek-flash](./docs/development/local-development.md#deepseek)。组长提交后，模型负责追问、编写草案和独立复核，服务端检查条目覆盖并记录用量。默认使用本地样例。真实模式遇到失败会停止，锁定仍由组长决定。

在仓库根目录运行 `uv run --directory backend --frozen python local.py set-key`，按提示将密钥保存到不纳入 Git 的 `backend/.env`。使用 `key-status` 检查保存状态。演示启动时加 `--deepseek` 才按默认配置使用真实服务。

**P0 步骤 2 · 本地规则规划** 锁定后点击“生成规划”，查看逐批反查、人员周容量与依赖。编辑后须重新复核，只有组长确认才一次创建任务并进入开发。成员可读正式规划并下载 Markdown。见[运行说明](./docs/development/local-development.md#stage-2)。

**P0 步骤 6 · 督导与统计** 在项目概览查看风险、按需生成周报、按截止时间回放贡献和双轨时间轴。文档中心可读正式版本并下载 Markdown。[本机演示](./docs/development/local-development.md#stage-6)使用规则样例，启用 `--delivery` 可验证 RustFS 导出副本。

[步骤 8](./docs/development/11-work-plan.md#stage-8-agents)使用 LangGraph 编排五类智能体。虚构预约案例已分别验证[需求和规划](./docs/development/11-work-plan.md#stage-8-2-live)、[审查和开发辅助](./docs/development/11-work-plan.md#stage-8-3-live)、[督导、规划咨询与教师验收](./docs/development/11-work-plan.md#stage-8-4-live)。[五角色协作回放](./docs/development/11-work-plan.md#stage-8-5-live)已在同一虚构项目完成开发自查。[对照实验](./docs/development/11-work-plan.md#stage-8-6-complete)已完成真实采集，人工核验留至论文阶段。[开发期变更](./docs/development/14-api-guide.md#stage-8-platform)可预览需求及任务增删、重验范围和排期影响。小组通过 GitHub 或 Gitee 绑定仓库，按提交版本送审源码，报告支持 DOCX 与 PDF。教师结合任务证据与集成结果进行验收。

[H2.1 设计变更](./docs/development/00-decisions.md#cr-009)将系统管理后台纳入 P1。教师和学生使用前台。仅系统管理员可维护师生账号、平台权限、院系资料与智能体配置，查看监控、用量、系统日志和操作审计。[管理员后端](./docs/development/14-api-guide.md#admin)已提供六类管理接口，[本地验证与凭据初始化](./docs/development/local-development.md#stage-9-backend)使用隔离环境。[U13 管理工作区](./docs/development/local-development.md#stage-9-ui)按会话身份分流，包含账号、授权、基础资料、智能体配置、监控和审计六个页签。

[H2.3 文件存储设计](./docs/development/00-decisions.md#cr-011)在 P0 引入 RustFS，保存报告原件、送审与验收快照和文档导出文件。MySQL 管理业务状态、版本与证据索引。步骤 0 的本地演示仍只需 MySQL。

## 阅读入口

| 目的 | 资料 |
| --- | --- |
| 开始协作 | [仓库规则](./AGENTS.md) · [开发入口](./docs/development/README.md) · [领域词汇](./GLOSSARY.md) |
| 确认系统范围 | [需求规格](./docs/development/01-srs.md) · [架构](./docs/development/02-architecture.md) · [开发计划](./docs/development/11-work-plan.md) |
| 了解协作过程 | [五类角色](./docs/development/15-agents.md) · [协作机制](./docs/development/22-collaboration.md) · [设备预约案例](./docs/development/26-sequences.md) |
| 浏览界面 | [逐页设计](./docs/development/17-pages.md) · [15 个页面、34 张效果图与 6 张选题实测截图](./docs/development/ui-v1/README.md) |
| 验证设计 | [验收矩阵](./docs/development/05-acceptance.md) · [协作对照实验](./docs/development/28-evaluation.md) |

下载完整的 [ui-v1 目录](./docs/development/ui-v1/)，用浏览器打开其中的 [index.html](./docs/development/ui-v1/index.html) 即可离线浏览图册。图中数据均为虚构示例。
