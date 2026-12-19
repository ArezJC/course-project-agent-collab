# 13 MySQL 物理设计与迁移顺序

由数据与后端负责人维护。[04](./04-data-model.md) 定义业务语义。以下为 H1.1 + CR-002 + CR-003 目标字段方案，不能直接作为 DDL 执行。已存在的字段以 [schema_v1.py](../../backend/app/schema_v1.py) 为准。未提供的列、索引与约束需要后续新迁移和评审。

## 1. 主体关系

~~~mermaid
erDiagram
  users ||--o{ browser_sessions : owns
  users ||--o{ courses : teaches
  courses ||--o{ course_enrollments : admits
  users ||--o{ course_enrollments : joins
  courses ||--o{ course_agent_policies : controls
  agent_configs ||--o{ course_agent_policies : targets
  courses ||--o{ projects : contains
  projects ||--|{ project_members : has
  users ||--o{ project_members : belongs
  projects ||--o{ agent_runs : requests
  agent_configs ||--o{ agent_runs : configures
  agent_runs ||--o| workflow_gates : proposes
  agent_runs ||--o{ model_attempts : incurs
  agent_configs ||--o{ model_attempts : executes
  model_budgets }|--o{ model_attempts : constrains
  projects ||--o{ tasks : dispatches
  tasks ||--o{ task_submissions : versions
  task_submissions o|--o{ agent_runs : reviewed_by
  projects o|--o{ collaboration_logs : records
  users ||--o{ command_receipts : issues
  projects ||--o{ repo_push_events : receives
~~~

图示主关系。课程和平台事件可以没有项目。任务对当前提交的反向引用、跨项目复合外键和自依赖校验以下文为准。

## 2. 字段字典

MySQL 8.4、InnoDB、utf8mb4。简记 B 为 BIGINT，I 为 INT，T 为 DATETIME(6) UTC，F 为布尔且仅 0/1，Vn 为 VARCHAR(n)，Cn 为 CHAR(n)，J 为 JSON，E 为 ENUM。`?` 表示可空，缺省 NULL，其余非空。`=` 是初始化值，由写入服务显式提供。旧库无对应默认值时不假定存在数据库默认。`id` 单列主键为自增 B，其他业务标识由服务端生成。外部不透明 ID、摘要、代码、事件键使用大小写精确匹配，相关引用列同类型同排序规则。原有文本列若更改排序规则需先查重并同步外键。

### 账号、课程、团队与会话

~~~text
users
  id B PK, username V96 UNIQUE, real_name V120, account_kind E(ADMIN,TEACHER,STUDENT)
  password_hash V160, is_active F=1, skills_json J=[], weekly_hours I=0
  profile_version I=1, created_at T
courses
  id B PK, course_code V48, course_name V160, semester V40
  teacher_id B, timezone V64, created_at T
course_enrollments
  course_id B, user_id B, status E(ACTIVE,INACTIVE), can_create_project F=0
  granted_by B, row_version I=1, created_at T, updated_at T
  PK(course_id,user_id)
projects
  id B PK, course_id B, title V160, raw_requirement TEXT, current_stage V32=REQUIREMENT
  stage_version I=1, srs_locked_at T?, srs_content_json J?, architecture_json J?
  repo_provider V16?, repo_identity V255?, git_repo_url V512?, webhook_public_key V64?
  repo_binding_version I=1, created_at T, archived_at T?
project_members
  id B PK, project_id B, user_id B, project_role E(LEADER,MEMBER), is_active F=1
  active_leader_slot I? GENERATED, joined_at T, row_version I=1
browser_sessions
  token_hash V64 PK, user_id B, expires_at T, created_at T
~~~

- username 唯一，weekly_hours ≥ 0。教师、授权人、成员与会话用户引用 users.id。课程唯一键 (course_code,semester)，索引 (teacher_id,semester)。资格索引 (user_id,status)。课程引用 courses.id。
- 项目索引 (course_id,current_stage)，回调定位键唯一。成员唯一键 (project_id,user_id) 与 (project_id,active_leader_slot)，反查索引 (user_id,is_active)。活动组长槽为 1，其余 NULL。会话按 expires_at 建索引。原迁移中 token_hash 为 VARCHAR(64)，可沿用该类型，无需改列。
- 锁定时间与正文同时存在或同时为空。五个项目阶段值见 [12](./12-domain.md)，归档时必须填写 archived_at。新项目没有仓库，绑定时一并填写身份与定位字段。建议仓库平台值 GITHUB、GITEE。

### 智能体、策略与门禁

~~~text
agent_configs
  id B PK, agent_code V40 UNIQUE, role_name V80, sdlc_stage V80
  goal TEXT, backstory TEXT, system_prompt TEXT, is_active F, config_version I=1
  updated_by B?, updated_at T
course_agent_policies
  id B PK, course_id B, agent_code V40, access_mode E(OFF,SCAFFOLD_ONLY,FULL)
  policy_version I=1, updated_by B, updated_at T
agent_runs
  run_id V64 PK, project_id B, agent_code V40, requested_by B?, context_run_id V64?
  task_id B?, submission_id V64?, mode E(fixture,live), input_revision I?
  config_version I, output_schema_version V32, policy_version I?, status V32
  input_snapshot_json J, result_json J?, collaboration_json J?, checkpoint_sync_state V16
  checkpoint_revision I=0
  created_at T, updated_at T
workflow_gates
  gate_id V64 PK, project_id B, run_id V64, gate_kind E(SRS_LOCK,WBS_DISPATCH)
  draft_version I, draft_snapshot_json J, decision_status E(PENDING_CONFIRM,ACCEPTED,REJECTED)
  pending_slot I? GENERATED, accepted_slot I? GENERATED, decision_by B?, decision_at T?, decision_note V1000?
~~~

- 配置编码限定 [15](./15-agents.md) 的五项，课程策略只允许 dev_assistant，唯一键 (course_id,agent_code)。运行和策略引用稳定编码。配置初始化可无更新人，之后记录管理员；策略更新人必须是任课教师。未写策略时返回虚拟版本 0、OFF。
- 运行唯一键 (project_id,run_id)、(project_id,agent_code,input_revision)，索引 (project_id,status,updated_at)。前序运行必须同项目同角色。需求和规划输入版本必填，在项目锁内按角色取当前最大值加一，运行历史不可物理删除。定时督导可无 requested_by，快照注明触发来源。输入快照保存适用配置版本、内部配置快照、适用的冻结版本、审查轮次、检查编号映射、必要上下文引用和输入摘要，禁止保存密钥。图线程可由稳定运行 ID 派生。
- 真实调用尝试只在 model_attempts 记录，序号不可复用。`result_json` 存输出来源和授权交付快照，API 不返回内部尝试记录。检查点版本从 0 递增，按运行和版本条件确认。
- collaboration_json 为 [24](./24-context.md) 的受限版本化对象。协作运行受理时同事务写 PREPARING、round=0、last_seq=0、角色配置版本与绝对截止时刻，消息按 [23](./23-messages.md) 序号追加。按主键读取，无需对 JSON 全文检索。保护历史空值，禁止回填虚假同意。
- 门禁引用 (project_id,run_id)。唯一键 (run_id,gate_kind)、(project_id,gate_kind,draft_version)、(project_id,gate_kind,pending_slot)、(project_id,gate_kind,accepted_slot)。两槽分别仅在待决、采纳时为 1，其余 NULL，升级前核对 [04](./04-data-model.md) 冻结一致性。待决时无决定人和时间，人工操作必须两者齐备。系统取代时记录时间和来源。驳回意见与系统取代原因不得混计。

### 任务、交付、审计与回执

acceptance_json 保存 [18](./18-algorithms.md) 确认的 {acceptance_ids, checks, delivery_rules, rule_version}。规则和顺序不可通过改派或重提更新。审核使用同版规则，历史样本缺字段先隔离核实。

~~~text
tasks
  id B PK, project_id B, task_code V32, title V160, description TEXT
  acceptance_json J, assignee_id B?, estimated_hours DECIMAL(4,2)
  required_skills_json J, dependencies_json J=[], deliverable_kind E(REPORT,SOURCE)
  status E(TODO,IN_PROGRESS,PENDING_REVIEW,REJECTED,DONE), ai_assisted F=0
  due_at T?, current_submission_id V64?, done_at T?, state_version I=1, created_at T
task_submissions
  submission_id V64 PK, project_id B, task_id B, version_no I, submitted_by B
  file_key V160 UNIQUE, original_name V255, media_type V128, size_bytes B, sha256 C64
  submitted_at T, note V1000?, review_status E(QUEUED,PASS,FAIL,INCONCLUSIVE)
  review_revision I=1, review_evidence_json J?, reviewed_by B?, reviewed_at T?, due_at_snapshot T?
collaboration_logs
  id B PK, scope E(PLATFORM,COURSE,PROJECT), course_id B?, project_id B?, task_id B?
  actor_type E(HUMAN,AGENT), actor_user_id B?, actor_label V120, agent_code V40?
  action_type V64, stage V32?, event_key V64 UNIQUE, summary V200, payload_json J, created_at T
command_receipts
  actor_user_id B, action V40, target_scope V60, idempotency_key V64
  request_hash V64, response_json J, created_at T
  PK(actor_user_id,action,target_scope,idempotency_key)
repo_push_events
  id B PK, project_id B, provider V16, repo_binding_version I, delivery_key V128
  repo_identity V255, branch V255, occurred_at T, commit_count I, summary_json J
~~~

- 任务唯一键 (project_id,id)、(project_id,task_code)，索引 (project_id,status,due_at)、(assignee_id,project_id)。预估范围 2–8 小时。负责人以 (project_id,assignee_id) 引用成员关系并在事务内查有效性。依赖数组存唯一任务编号，派发前检图。验收快照含验收编号、交付类型和已确认的章节或依赖清单规则。
- 提交唯一键 (task_id,version_no)、(project_id,task_id,submission_id)。任务、运行和提交按 [04 的复合引用](./04-data-model.md#entities) 落地。当前提交外键最后添加。人工复核写 reviewed_by，自动审查用运行标识追踪。旧轮证据在审计中留快照，旧文件键不可复用。
- 所有非空项目、课程、任务、用户及配置引用必须有父记录。事件按 (project_id,created_at,id)、(course_id,created_at,id) 建索引。人类事件必须有账号，智能体事件保留角色编码。定时触发、系统取代和仓库投递在对应运行或事件载荷中区分来源，不伪造人类操作；原始推送只入收件表。回执键存摘要，不能把用户原键或会话值写进日志。 项目内命令的 target_scope 用 project 加分隔符及项目数字 ID，门禁和提交等完整 ID 参与请求摘要，不截断存进 V60。
- 仓库事件唯一键 (project_id,provider,repo_binding_version,delivery_key)，索引 (project_id,occurred_at)，提交数非负。业务关系默认限制删除，归档、停用和软删除保留追溯历史。会话失效单独清理。

### 模型预算和调用明细

~~~text
model_budgets
  budget_id B PK, scope E(LAB,COURSE,PROJECT,USER,ROLE,RUN), scope_key V128
  period_start T, period_end T?, policy_version I, frozen F=0
  token_limit B, used_tokens B=0, held_tokens B=0
  micro_limit B, used_micro B=0, held_micro B=0, alerts_json J=[]
model_attempts
  run_id V64, attempt_no I, agent_code V40, step V40, round_no I, request_seq I?
  lab_id B, course_budget_id B, project_budget_id B, user_budget_id B, role_budget_id B, run_budget_id B
  provider V40, account_alias V64, model V128, request_ref V128?
  route_snapshot_json J, rate_snapshot_json J, limit_snapshot_json J
  status E(RESERVED,UNKNOWN,SETTLED,VOID), reserved_tokens B, reserved_micro B
  input_tokens B?, cached_input_tokens B?, output_tokens B?, reasoning_tokens B?, charged_micro B?
  outcome V40?, intent_at T, dispatch_at T?, resolved_at T?, latency_ms B?, reconciliation_json J=[]
  PK(run_id,attempt_no)
~~~

- budget_id 为自增主键。范围键由服务编码，LAB 使用试验编号，COURSE 与 PROJECT 用对应主键，USER 和 ROLE 用课程编号加主体或角色编码，RUN 用主运行编号。按 (scope,scope_key,period_start) 唯一，周期变更时锁同一上级对象并检查重叠。仅 RUN 可无结束时间，按范围和主运行唯一。限额、已用和预留为非负整数，实际超出时冻结并保留差额。alerts_json 条目按周期内档位唯一，记录时间与当时占用。
- run_id 和 agent_code 分别外键指向运行和实际执行角色，六个额度 ID 均外键指向 model_budgets.budget_id。按 [29](./29-token-governance.md) 锁定并验证范围、主体、项目、周期与版本。每次分配新尝试号。快照固定策略与原因、供应商区域和模型实际版、计价区间和费率、输入输出上界及六项额度版本。不得写入模板正文、凭据或请求原文。
- 唯一 (provider,account_alias,request_ref)。索引 (status,intent_at)、(intent_at,agent_code,provider,model)。UNKNOWN 允许实耗为空，SETTLED 必须有可靠总量和金额，VOID 必须有确证未发或零用量且零费用的依据。dispatch_at 只能从空变为首次获准发送的时间，不作为已计费依据。已确认用量但费用为零仍按 SETTLED 记录。核账记录按更正编号在行锁内去重，追加证据引用及更正前后值，保留原始结算。旧版方案的运行内尝试字段不作为另一份账本。

## 3. 迁移与验收

| 顺序 | 前置、迁移内容 | 拒绝或回退条件 |
| --- | --- | --- |
| 初始 | 核对 0001 的 8 张表、字符集、版本号、虚构项目与组长计数 | 存在缺表、半次 DDL 或来源不明数据时先核对，不盖章跳版本 |
| 需求 | 加配置、运行、门禁、冻结正文及必要审计扩展。任务与提交未存在时推迟外键 | 既有锁定时间无正文则需真实来源补齐，禁止虚构。历史 PROJECT_CREATED 须原样可查 |
| P0 协作 | 在已有运行记录增加可空 collaboration_json，旧单角色样例与协作验收库分离 | 恢复时验证消息与候选绑定。存在协作历史不得直接删除字段或用旧程序继续裁决 |
| 团队与规划 | 加画像与关系版本、任务、成员约束、分配索引 | 既有成员和工时异常先处理，不能从接过任务反推资格 |
| 真实外呼前 | 先建立预算表及六类额度，再建立调用明细及索引。RUN 行随新运行生成。预演重复回报和并发预留 | 未核平或无有效限额则保持外呼关闭。回退先停发并对账，保留明细和历史配置，禁止直接删账 |
| 治理和交付 | 策略、提交、审查轮次及复合引用，最后加当前提交外键 | 验证跨组关联失败、同任务新旧版本可查、无孤立文件 |
| 仓库与督导 | 仓库身份、绑定版本、推送去重和风险查询索引 | 绑定变化不可让旧投递计入新绑定 |

每步分别演练空库和上一版本虚构库，比较行数、主键、孤立关系、历史回执、查询计划及回滚后的完整性。数据回填先允许空值、核实后收紧约束。DDL 失败不依赖事务撤销，按 [19](./19-verification-ops.md) 的恢复点还原。
