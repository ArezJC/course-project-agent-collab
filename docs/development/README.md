# 开发入口

本仓库是前后端分离的开发仓库。稳定业务起点为 DEV-010 `1523655e6dbd6000f38ec57cbd1019ddb25f68a9`：登录、课程/项目可见范围、立项、审计和请求幂等。这个提交是可查的代码基线，不等于测试通过或部署上线。开工再读 `origin/main` 的实际最新提交；不要用旧基线覆盖新改动。

## 拉取后做什么

首次规划从[开发准备清单](./20-readiness.md)查看设计覆盖和待决事项。接手已有任务时，优先读取对应[工作卡](./work-card-template.md)，核对授权与候选版本。产品目标、设计样例、实施证据分别维护。 [CR-002](./00-decisions.md#cr-002) 已将跨角色复核列入 P0，DEV-020a 是前置切片。

1. 按[工作树隔离](./local-development.md)建立独立分支和工作树，从[仓库根规则](../../AGENTS.md)开始。Windows 日常开发优先用 [WSL + Podman 手册](./podman-wsl.md)，Docker Compose 整栈验收单独运行。
2. 确认当前工作项、负责文件与对应 FR/TC。先读 [DEV-010 架构与接口](./architecture.md) 和 [验收记录](./acceptance.md)；涉及变更时查 [合并规则](./change-management.md)。
3. 对照 [10 技术选型与工程约定](./10-engineering.md)及 [11 开发顺序与交接](./11-work-plan.md)。下一既定业务切片为 DEV-020a，以 11 第 2 节界定的需求草案、驳回与组长锁定子集为准，按授权任务开始。WBS 派发、真实模型和更后阶段另列。

集成负责人维护 10 和两条环境手册，项目负责人维护 11 的范围与依赖。模块负责人随实现同步细节和测试，QA 独立复验。

| 分工 | 留下什么 |
| --- | --- |
| 前端与后端开发 | 约定接口与文件边界；在自己的分支提交代码和受影响的文档、测试。 |
| 集成 | 登记使用的基线与分支；检查跨端和同机双实例，只整合经审核的变更。 |
| 独立测试 | 分开记录 mock、实际进程、数据库与浏览器；发现问题交给开发修，独立复验。 |
| 审核 | 对照批准范围、差异和验收证据；缺项不合并。阶段提交不能替代最终验收。 |

## Docs-as-Code：目标基线与实际证据

1. [01 需求规格](./01-srs.md#requirements)：功能、约束、权限与验收口径的上游来源。首次接手先看 [07 首版复核](./07-baseline-review.md)，由集成负责人维护该次核对记录，后续决策另记入决策登记。
2. [02 总体设计](./02-architecture.md)、[03 详细设计和接口](./03-contracts.md#api)、[04 数据模型](./04-data-model.md#entities)、[UI 规范](./08-ui-style.md)：承接需求，不独立定义业务权限。
3. [05 验收规范和追溯矩阵](./05-acceptance.md#traceability)、[06 部署和操作](./06-operations.md#deployment)：引用需求与设计；目标部署与本地实操分开。
4. [决策](./00-decisions.md)、[维护门禁](./change-management.md)、[PR 核对单](./09-change-review.md)。历史证据保留在 [DEV-010 架构快照](./architecture.md) 和 [DEV-010 验收记录](./acceptance.md)，不作目标规格。

## 设计细化与维护人

| 负责人 | 按工作项选读 |
| --- | --- |
| 需求和架构 | [领域词汇](../../GLOSSARY.md)、[12 权限矩阵与状态机](./12-domain.md) |
| 数据与契约 | [13 物理字典与 ER 图](./13-physical-model.md)、[14 API 与请求响应](./14-api-guide.md) |
| 智能体与业务服务 | [15 五类角色、提示词、图与恢复](./15-agents.md)、[输出结构](./contracts/agent-output.v1.schema.json)、[正反例](./contracts/agent-examples.v1.json) |
| P0 多智能体协作 | [22 架构](./22-collaboration.md) · [23 消息](./23-messages.md) · [24 上下文](./24-context.md) · [25 仲裁](./25-negotiation.md) · [26 时序](./26-sequences.md) · [27 安全与预算](./27-guardrails.md) · [28 评测](./28-evaluation.md)。各篇维护人见 22 |
| 模型治理与集成 | [29 Token 与预算](./29-token-governance.md) · [30 混合路由](./30-model-routing.md) · [31 多供应商](./31-provider-integration.md) · [32 用量与质量对照](./32-cost-evaluation.md) · [离线算例](./contracts/cost-examples.v1.json)。各篇首段列维护人 |
| 项目与集成 | [16 AI 协作规范](./16-ai-collaboration.md)、[任务交接模板](./work-card-template.md)、[20 准备清单](./20-readiness.md)、[21 首轮设计评审](./21-design-review.md)、[33 全局复审与开工条件](./33-global-review.md) |
| 前端与交互 | [08 UI v1.0](./08-ui-style.md)、[17 页面清单和导航](./17-pages.md)、[高保真图册](./ui-v1/README.md)、[离线浏览](./ui-v1/index.html)、[早期流程原型](./prototype.html)。前端负责人同步维护逐页说明、图册和主题变量 |
| 规划、审查与报表模块 | [18 分配、审查、风险与考核算法](./18-algorithms.md) |
| QA 与集成 | [19 测试数据、持续集成和恢复演练](./19-verification-ops.md) |
