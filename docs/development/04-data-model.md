# 《基于角色分工的课程项目智能体协作系统设计与实现》数据库设计说明书

**H2.0 目标设计** · [CR-008](./00-decisions.md#cr-008)。功能、用例与示例均按计划描述，需在实现阶段验证。

## Entities

先建立用户、课程、选课资格、会话、项目、成员、审计和命令回执。审计区分人、系统与业务智能体。项目按版本引用正式需求和计划，不能仅用锁定时间代表需求正文。

~~~mermaid
erDiagram
  projects ||--o{ requirement_versions : owns
  requirement_versions ||--|{ requirement_items : includes
  requirement_items ||--o{ task_requirements : traced
  tasks ||--o{ task_requirements : contributes
  projects ||--o{ tasks : assigns
  tasks ||--o{ task_submissions : delivers
  task_submissions ||--o{ reviews : receives
  projects ||--o{ acceptance_rounds : verifies
  projects ||--o{ agent_runs : initiates
  agent_runs ||--o{ model_attempts : uses
  agent_runs ||--o| workflow_gates : proposes
  projects ||--o{ documents : publishes
~~~

## Integrity

1. 所有项目内引用校验相同 project_id。任务映射连接精确需求版本、验收项和局部检查项。一个条目可以由多个任务共同提供证据。结构约束、唯一键和索引见 [13](./13-physical-model.md)。
2. 草稿与正式版本分离。一个项目同类最多有一条待决。组长确认后按来源生成不可变正式版本并改变当前指针。重新渲染和下载不产生新业务版本。
3. 任务送审记录实际提交人、当时负责人、绑定版本或报告摘要。每次新交付追加，补证和重审追加轮次。项目验收另存集成快照与当轮证据清单。历史内容不随分支移动、人员移交或条目修订而改变。
4. 并发命令先复验身份和回执，按项目、待决或任务、提交及轮次顺序加锁，同类多行按主键升序。模型用量短事务独立，先全局后项目。慢操作退出事务再执行。
5. 数据库记录证据标识、摘要、大小和私有存储键。原件、任务快照和集成快照保存在私有卷，可重建缓存另放。必须验证内容可读且摘要匹配才接纳引用，缺失需标出并阻止据此通过。
6. 同一运行只发布一次。保留状态、已完成步骤、下一步、结果和租约，无第二套审批存储。先检查既有结果再恢复。历史引用受当前权限控制。

## 数据演进

按[开发顺序](./11-work-plan.md)新增迁移，先允许旧记录为空，再按真实数据回填校验，最后添加约束。不得给旧项目伪造需求、提交或验收。按 [19](./19-verification-ops.md) 验证空库、升级与恢复。
