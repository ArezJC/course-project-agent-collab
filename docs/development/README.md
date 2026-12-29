# 开发入口

## 开发进度

**已验收 8/10（80%）** · P0 核心流程 **8/8** · P1 毕业设计补齐项 **0/2**

步骤 7 已在本机隔离演示范围内通过验收，覆盖项目退回重验、归档、Compose 部署、纯报告项目配套恢复和样例压测。真实外联和生产部署未纳入本次验收。下一步是 P1 步骤 8 平台扩展与实验。

| 阶段 | 步骤 | 开发事项 | 状态 | 开发与验证 |
| --- | --- | --- | --- | --- |
| P0 | 00 | 基础与立项 | ✅ 已验收 | [运行](./local-development.md#stage-0) |
| P0 | 01 | 需求分析与确认 | ✅ 已验收 | [样例接口](./14-api-guide.md#stage-1-sample) · [验收](./11-work-plan.md#stage-1-checks) |
| P0 | 02 | 规划与派发 | ✅ 已验收 | [运行](./local-development.md#stage-2) · [接口](./14-api-guide.md#stage-2) · [验证记录](./11-work-plan.md#stage-2) |
| P0 | 03 | Git 与 RustFS | ✅ 已验收 | [运行](./local-development.md#stage-3) · [接口](./14-api-guide.md#stage-3) · [验证记录](./11-work-plan.md#stage-3) |
| P0 | 04 | 团队协作 | ✅ 已验收 | [运行](./local-development.md#stage-4) · [接口](./14-api-guide.md#stage-4) · [验证记录](./11-work-plan.md#stage-4) |
| P0 | 05 | 开发与交付审查 | ✅ 已验收 | [运行](./local-development.md#stage-5) · [接口](./14-api-guide.md#stage-5) · [验证记录](./11-work-plan.md#stage-5) |
| P0 | 06 | 督导与统计 | ✅ 已验收 | [运行](./local-development.md#stage-6) · [接口](./14-api-guide.md#stage-6) · [验证记录](./11-work-plan.md#stage-6) |
| P0 | 07 | 项目验收与部署 | ✅ 已验收 | [运行](./local-development.md#stage-7) · [接口](./14-api-guide.md#stage-7) · [验证记录](./11-work-plan.md#stage-7-checks) |
| P1 | 08 | 平台扩展与实验 | 待开始 | — |
| P1 | 09 | 管理员后台 | 待开始 | — |

各步骤的验收范围、独立复验结果和跳过项见[工作计划与交接记录](./11-work-plan.md)。验收标准见[验收矩阵](./05-acceptance.md)。

## 实现与运行说明

- 步骤 0 覆盖会话、授权、课程和项目读取、立项及审计回执。
- 步骤 1 的[本地样例追问、规则复核与需求锁定](./11-work-plan.md#stage-1-sample)仅在演示模式开放。[DeepSeek 演示接入](./local-development.md#deepseek)支持两级额度计量，详见[真实追问、修订复审与用量复算](./11-work-plan.md#deepseek-live)。
- 步骤 2 使用本地规则规划与派发，基于正式需求反查贡献，组长编辑后重审。
- 步骤 3 支持单仓只读取件与 RustFS 快照。步骤 4 覆盖课程管理、成员交接与任务看板。
- 步骤 5 支持任务辅助、报告原件、源码送审及教师复核。步骤 6 覆盖进度督导、贡献统计与文档中心。

维护 Python 后端时，从 [应用工厂](../../backend/app/main.py) 查路由注册，再按[模块职责和事务边界](./10-engineering.md#backend-layout)定位代码。运行[后端单元测试与完整回归](./local-development.md#backend-regression)前先核对隔离环境。

**现行设计为 [H2.3 · CR-011](./00-decisions.md#cr-011)**。按[需求](./01-srs.md)和[架构](./02-architecture.md)实施。P0 打通五个角色、一个真实 Git 平台、按 SHA 送审、DOCX/PDF 报告、[RustFS 对象存储](./06-operations.md#deployment)、文档中心和教师验收。P1 完成双平台实测、身份与推送、需求变更、申诉、Word 导出、三组评测和[管理员后台](./17-pages.md#u13)。P2 为扩展。

## 开工前

1. 阅读[仓库规则](../../AGENTS.md)和[本地开发与环境隔离](./local-development.md)，核对实际分支、提交与未提交改动。
2. 按[准备清单](./20-readiness.md)和[实施顺序](./11-work-plan.md)确定工作范围，记录负责人、文件边界与 FR/TC。首批先建立会话、权限和立项基础。
3. 按[工程约定](./10-engineering.md)和[工作卡](./work-card-template.md)交接。业务开发、独立复验、审核分别记录。计划不构成实施授权。

## 上游文档

1. [需求规格](./01-srs.md#requirements)确定产品范围、角色和验收口径。
2. [02 总体设计](./02-architecture.md)、[03 详细设计和接口](./03-contracts.md#api)、[04 数据模型](./04-data-model.md#entities)、[UI 规范](./08-ui-style.md)：承接需求，不独立定义业务权限。
3. [05 验收规范和追溯矩阵](./05-acceptance.md#traceability)、[06 部署和操作](./06-operations.md#deployment)：引用需求与设计；目标部署与本地实操分开。
4. [决策登记](./00-decisions.md) · [变更管理](./change-management.md) · [PR 核对单](./09-change-review.md)。

## 设计细化与维护人

| 负责人 | 按工作项选读 |
| --- | --- |
| 需求和架构 | [领域词汇](../../GLOSSARY.md)、[12 权限矩阵与状态机](./12-domain.md) |
| 数据与契约 | [13 物理字典与迁移](./13-physical-model.md)、[14 API 与请求响应](./14-api-guide.md) |
| 智能体与业务服务 | [15 五类角色、提示词与输出结构](./15-agents.md)、[意见样例](./23-messages.md) |
| 多智能体协作 | [22 架构](./22-collaboration.md) · [23 消息](./23-messages.md) · [24 上下文](./24-context.md) · [25 仲裁](./25-negotiation.md) · [26 时序](./26-sequences.md) · [27 安全与预算](./27-guardrails.md) · [28 评测](./28-evaluation.md)。各篇维护人见 22 |
| 模型治理与集成 | [29 Token 与额度](./29-token-governance.md) · [30 配置与裁剪](./30-model-routing.md) · [31 供应商接入](./31-provider-integration.md) · [32 用量复算](./32-cost-evaluation.md)。分工见 22 |
| 项目与集成 | [16 AI 协作规范](./16-ai-collaboration.md)、[任务交接模板](./work-card-template.md)、[20 准备清单](./20-readiness.md) |
| 前端与交互 | [08 UI v1.0](./08-ui-style.md)、[17 页面清单和导航](./17-pages.md)、[H2.0 高保真图册](./ui-v1/README.md)、[离线浏览](./ui-v1/index.html)。前端负责人同步维护逐页说明、图册和主题变量 |
| 规划、审查与报表模块 | [18 分配、审查、风险与考核算法](./18-algorithms.md) |
| QA 与集成 | [19 测试数据、持续集成和恢复演练](./19-verification-ops.md) |
