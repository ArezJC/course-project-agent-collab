# 基于角色分工的课程项目智能体协作系统设计与实现

**H2.0 · P0 步骤 0** 已实现登录、课程与项目大厅、创建项目、项目概览及成员读取。可在隔离 MySQL 上体验不同身份的权限边界。请按[本地运行与验证](./docs/development/local-development.md#stage-0)安装依赖、构建前端并启动演示。演示数据仅在本次运行期间保留。

后续计划由需求分析、架构与规划、开发辅助、质量与文档审查、进度督导五个智能体协作。小组通过 GitHub 或 Gitee 绑定仓库，按提交版本送审源码，报告支持 DOCX 与 PDF。教师结合任务证据与集成结果进行项目验收。

[H2.1 设计变更](./docs/development/00-decisions.md#cr-009)将系统管理后台纳入 P1。教师和学生使用前台。仅系统管理员可维护师生账号、平台权限、院系资料与智能体配置，查看监控、用量、系统日志和操作审计。该后台尚未实现。

[H2.3 文件存储设计](./docs/development/00-decisions.md#cr-011)在 P0 引入 RustFS，保存报告原件、送审与验收快照和文档导出文件。MySQL 管理业务状态、版本与证据索引。步骤 0 的本地演示仍只需 MySQL。

## 阅读入口

| 目的 | 资料 |
| --- | --- |
| 开始协作 | [仓库规则](./AGENTS.md) · [开发入口](./docs/development/README.md) · [领域词汇](./GLOSSARY.md) |
| 确认系统范围 | [需求规格](./docs/development/01-srs.md) · [架构](./docs/development/02-architecture.md) · [开发计划](./docs/development/11-work-plan.md) |
| 了解协作过程 | [五类角色](./docs/development/15-agents.md) · [协作机制](./docs/development/22-collaboration.md) · [设备预约案例](./docs/development/26-sequences.md) |
| 浏览界面 | [逐页设计](./docs/development/17-pages.md) · [15 个页面、34 张明暗效果图](./docs/development/ui-v1/README.md) |
| 验证设计 | [验收矩阵](./docs/development/05-acceptance.md) · [协作对照实验](./docs/development/28-evaluation.md) |

下载完整的 [ui-v1 目录](./docs/development/ui-v1/)，用浏览器打开其中的 [index.html](./docs/development/ui-v1/index.html) 即可离线浏览图册。图中数据均为虚构示例。
