# 《基于角色分工的课程项目智能体协作系统设计与实现》数据库设计说明书

**H2.3 目标设计** · [CR-011](./00-decisions.md#cr-011) · [CR-014 选题修订](./00-decisions.md#cr-014)。功能、用例与示例均按计划描述，需在实现阶段验证。

## Entities

先建立用户、课程、选课资格、会话、项目、成员、审计和命令回执。审计区分人、系统与业务智能体。项目按版本引用正式需求和计划，不能仅用锁定时间代表需求正文。

~~~mermaid
erDiagram
  colleges ||--o{ majors : contains
  majors ||--o{ classes : contains
  colleges o|--o{ users : teacher_affiliation
  classes o|--o{ users : student_affiliation
  users ||--o{ browser_sessions : signs_in
  users o|--o{ admin_audit_events : acts
  agent_config_versions ||--o{ run_agent_configs : pins
  agent_runs ||--|{ run_agent_configs : captures
  courses ||--o{ course_topics : publishes
  courses ||--o{ topic_proposals : receives
  users ||--o{ topic_proposals : submits
  projects ||--o| project_origins : records
  course_topics o|--o{ project_origins : selected
  topic_proposals o|--o| project_origins : approved
  projects ||--o{ requirement_versions : owns
  requirement_versions ||--|{ requirement_items : includes
  requirement_items ||--o{ task_requirements : traced
  tasks ||--o{ task_requirements : contributes
  projects ||--o{ tasks : assigns
  tasks ||--o{ task_submissions : delivers
  task_submissions ||--o{ reviews : receives
  projects ||--o{ delivery_artifacts : owns
  task_submissions |o--|{ delivery_artifacts : includes
  acceptance_rounds |o--o| delivery_artifacts : integration_snapshot
  projects ||--o{ acceptance_rounds : verifies
  projects ||--o{ agent_runs : initiates
  agent_runs ||--o{ model_attempts : uses
  agent_runs ||--o| workflow_gates : proposes
  projects ||--o{ documents : publishes
~~~

### P1 立项来源

课程命题与自拟提案分别按版本保存。新项目必须有一个来源快照，关联同课命题版本或已批准的提案版本，二者互斥。命题可复用，批准的提案只能产生一个项目。旧项目允许无来源，保留原始需求，不补造审核记录。快照内的验收标准按稳定编号关联后续需求和交付证据。详见[物理设计](./13-physical-model.md)。

## Integrity

1. 所有项目内引用校验相同 project_id。任务映射连接精确需求版本、验收项和局部检查项。一个条目可以由多个任务共同提供证据。结构约束、唯一键和索引见 [13](./13-physical-model.md)。
2. 草稿与正式版本分离。一个项目同类最多有一条待决。组长确认后按来源生成不可变正式版本并改变当前指针。重新渲染和下载不产生新业务版本。
3. 任务送审记录实际提交人、当时负责人、绑定版本或报告摘要。每次新交付追加，补证和重审追加轮次。项目验收另存集成快照与当轮证据清单。历史内容不随分支移动、人员移交或条目修订而改变。
4. 并发命令先复验身份和回执，按项目、待决或任务、提交及轮次顺序加锁，同类多行按主键升序。模型用量短事务独立，先全局后项目。慢操作退出事务再执行。
5. MySQL 的 delivery_artifacts 保存项目、证据编号、RustFS 对象键、字节数与 SHA-256。报告原件、补证及任务快照归属相应提交，集成快照归属验收轮次，二者互斥。对象键由服务端生成，重提使用新键。引用前须验证内容可读且摘要匹配，缺失需标出并阻止据此通过。

   文档正文和来源版本由 MySQL 管理。RustFS 中可重建的导出副本与原始证据分开存放，不作为交付证据或新文档版本。
6. 同一运行只发布一次。保留状态、已完成步骤、下一步、结果和租约，无第二套审批存储。先检查既有结果再恢复。历史引用受当前权限控制。

## 平台数据（P1）

师生账号保持单一平台身份。教师关联学院，学生关联班级并由班级推导专业和学院。缺少归属的存量账号可暂留空，新建与换角时校验对应归属。人员归属、课程资格和项目成员关系分别维护，不作级联授权。禁用不删除账号或改写历史署名。

运行受理时保存发起人的授权版本，并一次性固定本次所需的主责和咨询角色配置。平台审计独立于项目时间轴，后台命令回执不借用课程编号。系统日志通过受限查询读取，运行指标从状态和尝试明细汇总，不复制项目内容。

## 数据演进

按[开发顺序](./11-work-plan.md)新增迁移，先允许旧记录为空，再按真实数据回填校验，最后添加约束。不得给旧项目伪造需求、提交或验收。按 [19](./19-verification-ops.md) 验证空库、升级与恢复。
