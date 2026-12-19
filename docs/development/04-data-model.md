# 《基于角色分工的课程项目智能体协作管理系统》数据库设计说明书

**目标基线 H1.1 + [CR-002](./00-decisions.md#cr-002) + [CR-003](./00-decisions.md#cr-003)。** 本文描述规划目标，不代表已实现、部署或通过验收。实施证据见 [DEV-010 验收记录](./acceptance.md)；维护顺序见 [变更规则](./change-management.md)。

[动作与写入边界](./03-contracts.md#write-rules) · [验收用例](./05-acceptance.md#traceability) · [存储和部署](./06-operations.md)

## 1. 存储和类型约定

采用 InnoDB、utf8mb4，业务时间存 UTC 的 DATETIME(6)，课程设置 IANA 时区用于截止时间展示和周报。业务主键用 BIGINT，外键列与被引用列类型一致；外部可见的运行、交付、回调标识采用不透明独立标识。列名使用蛇形命名，JSON 字段用 `_json` 后缀；受约束的枚举在数据库与 API 层双重验证。密码仅存哈希；API Key、签名密钥与会话签名材料放服务端密钥配置，不进业务表。

**目标规模为 8 张核心表、8 张业务配套表和 1 张会话表**，共 17 张应用表，另计 Alembic 自管的版本表。核心表保留原七类实体，并加入 `project_members`，避免用领任务情况反推项目成员。单独 SQLite 文件仅存 LangGraph 检查点，无权作为业务事实源。私有附件保存在实际文件卷，业务库记录不可猜测的文件键和内容摘要。

### DEV-010

当前 [0001_dev010](../../backend/alembic/versions/0001_dev010.py) 按[冻结定义](../../backend/app/schema_v1.py)生成 **8 张应用表**。这是迁移脚本的范围，实际数据库版本还需在目标实例查验。

| 类别 | 已建模 | 目标新增 |
| --- | --- | --- |
| 核心 | `users`、`courses`、`projects`、`project_members`、`collaboration_logs` | `course_agent_policies`、`tasks`、`agent_configs` |
| 业务配套 | `course_enrollments`、`command_receipts` | `agent_runs`、`workflow_gates`、`task_submissions`、`repo_push_events`、`model_budgets`、`model_attempts` |
| 认证 | `browser_sessions` | 沿用 |

已有表也只有阶段字段。例如 `projects` 已有 `srs_locked_at` 和 `stage_version`，尚无冻结正文。审计表目前仅允许 PROJECT、HUMAN 且操作者非空。后续迁移需先补正文、运行、门禁及审计主体约束，再允许写智能体事件。未建任务和提交表前，不提前创建指向它们的外键。历史版本保持不动，新迁移分别验证空库安装和已有立项数据升级。

## 2. 概念关系

- `users`（任课教师）1:N `courses`，`users`（学生）与 `courses` 通过 `course_enrollments` N:M。

- `courses` 1:N `projects` 和 `course_agent_policies`。`projects` 与 `users` 通过 `project_members` N:M；有效组长唯一，其他成员即使无任务也可按授权访问本组。

- `projects` 1:N `tasks`、`agent_runs`、`workflow_gates` 和推送事件；`tasks` 1:N `task_submissions`。

- `agent_configs` 按稳定角色编码为运行提供有版本的定义；`collaboration_logs` 记录平台级、课程级或项目级事件。项目视图只查询本项目事件；课程政策更改保留课程事件，调用时的策略结果另记于对应项目。

- 主运行 1:N model_attempts。每次付费尝试指向 [29](./29-token-governance.md) 的六条预算记录。按次明细是用量与费用依据，预算行保存限额、已用和在途计数。用量与业务裁决分开，平台趋势只从实际尝试汇总，不合计各维度余额。

## Entities

**3. 核心表数据字典。**

| 表 | 主字段与约束 | 索引及关联 |
| --- | --- | --- |
| `users` | `id`、`username`、`real_name`、`account_kind`（ADMIN/TEACHER/STUDENT）、`password_hash`、`is_active`、`skills_json`（标签数组）、`weekly_hours`（非负）、`created_at`。项目组长不是全局账号类型。 | 唯一 `username`。仅后端认证访问密码哈希；前端用户 DTO 不含私有字段。 |
| `courses` | `id`、`course_code`、`course_name`、`semester`、`teacher_id`、`timezone`、`created_at`。 | FK `teacher_id → users`；同学期课程代码唯一；索引 `(teacher_id, semester)`。 |
| `course_agent_policies` | `id`、`course_id`、`agent_code`、`access_mode`（OFF/SCAFFOLD_ONLY/FULL）、`policy_version`（从 1 起）、`updated_by`、`updated_at`。缺失政策等同 OFF、版本 0；不保留独立 `is_enabled`。 | FK 指向课程、更新人和角色编码；唯一 `(course_id, agent_code)`。应用只开放 `dev_assistant` 课程写入口，服务端核对任课关系。 |
| `projects` | `id`、`course_id`、`title`、`raw_requirement`、`current_stage`、`stage_version`、`srs_content_json`、`srs_locked_at`、`architecture_json`、`repo_provider`、`repo_identity`、`git_repo_url`、`webhook_public_key`、`repo_binding_version`、`created_at`、`archived_at`。有写入时冻结字段；不另存会与冻结时间矛盾的锁定布尔值。 | FK 课程；索引 `(course_id, current_stage)`；回调定位用唯一 `webhook_public_key`，公开定位键不是签名密钥。 |
| `project_members` | `id`、`project_id`、`user_id`、`project_role`（LEADER/MEMBER）、`is_active`、`joined_at`。组长创建项目时同事务写入，首版不支持转移或移除组长。 | 唯一 `(project_id, user_id)`，反向索引 `(user_id, is_active)`；可用活动组长槽唯一约束防重复，再由业务事务保证每个项目始终有组长。 |
| `tasks` | `id`、`project_id`、`task_code`、`title`、`description`、`acceptance_json`、`assignee_id`、`estimated_hours`、`required_skills_json`、`dependencies_json`、`deliverable_kind`、`status`、`ai_assisted`、`due_at`、`current_submission_id`、`done_at`、`state_version`、`created_at`。JSON 仅存同项目任务编号、准入条目和小体量结构；提交历史单独存。 | 唯一 `(project_id, task_code)`；索引 `(project_id,status,due_at)`、`(assignee_id,project_id)`。指派和开始时负责人必须是本组有效成员，保留已完成或强制撤权前的历史归属，当前提交必须属于该任务；批量派发时验证依赖图。 |
| `agent_configs` | `id`、`agent_code`、`role_name`、`sdlc_stage`（展示描述）、`goal`、`backstory`、`system_prompt`、`is_active`、`config_version`、`updated_by`、`updated_at`。 | 唯一 `agent_code`；固定五编码。运行保存所用版本和内部快照，配置更新不改历史运行。 |
| `collaboration_logs` | `id`、`scope`（PLATFORM/COURSE/PROJECT）、`course_id`、`project_id`、`task_id`、`actor_type`（HUMAN/AGENT）、`actor_user_id`、`actor_label`、`agent_code`、`action_type`、`stage`、`event_key`、`summary`、`payload_json`、`created_at`。系统/提供方发出的自动事件注明来源，不混作模型帮助。 | `event_key` 唯一；索引 `(project_id,created_at,id)`、`(course_id,created_at,id)`。关联与作用域一致；人类事件必须有稳定用户 ID，显示名非统计键。追加写，不更新已保存裁决事件。 |

## 4. 配套表数据字典

| 表 | 字段 / 业务约束 | 唯一约束 |
| --- | --- | --- |
| `course_enrollments` | `course_id`、`user_id`、`status`、`can_create_project`、`granted_by`、`created_at`、`updated_at`。教师授予有效课程资格，演示环境预置。停用必须先解决活跃小组中的组长或已指派任务等约束。 | `(course_id,user_id)` |
| `agent_runs` | `run_id`、`project_id`、`agent_code`、`requested_by`、`context_run_id`、可空 `task_id` / `submission_id`、`mode`、`input_revision`、`config_version`、`output_schema_version`、可空 `policy_version`、`status`、`input_snapshot_json`、`result_json`、`collaboration_json`、`checkpoint_sync_state`、`checkpoint_revision`、`created_at`、`updated_at`。需求与规划分别在项目锁内按角色递增输入版本，运行快照固化适用的冻结版本或审查轮次，重放沿用原记录。 | 主键 `run_id`，唯一 `(project_id,agent_code,input_revision)`，其他无需版本的运行可为空。索引 `(project_id,status,updated_at)` |
| `workflow_gates` | `gate_id`、`project_id`、`run_id`、`gate_kind`（SRS_LOCK/WBS_DISPATCH）、`draft_version`、`draft_snapshot_json`、`decision_status`、`decision_by`、`decision_at`、`decision_note`。被取代的候选记 REJECTED 并标明系统取代，不伪造人工裁决。 | 主键 `gate_id`，唯一 `(project_id,gate_kind,draft_version)` 和 `(run_id,gate_kind)`。另以待决槽保证同项目同类至多一件待决。 |
| `task_submissions` | `submission_id`、`project_id`、`task_id`、`version_no`、`submitted_by`、`file_key`、`original_name`、`media_type`、`size_bytes`、`sha256`、`submitted_at`、`note`、`review_status`、`review_revision`、`review_evidence_json`、`reviewed_by`、`reviewed_at`、`due_at_snapshot`。正文和附件元数据不可覆盖；每次复核或打回保留事件快照。 | `(task_id,version_no)` 与 `file_key`；审查更新要求匹配当前提交和审查轮次 |
| `command_receipts` | `actor_user_id`、`action`、`target_scope`、`idempotency_key`、`request_hash`、`response_json`、`created_at`。相同请求重放只返本条结果；附件请求摘要含文件哈希。 | `(actor_user_id,action,target_scope,idempotency_key)` |
| `repo_push_events` | `id`、`project_id`、`provider`、`repo_binding_version`、`delivery_key`、`repo_identity`、`branch`、`occurred_at`、`commit_count`、`summary_json`。不保留整份推送请求体或密钥。 | `(project_id,provider,repo_binding_version,delivery_key)`；索引 `(project_id,occurred_at)` |
| `model_budgets` | budget_id、范围、对象、周期、限额版、Token 与微元上限、两类已用与预留、告警、冻结标记。服务端决定范围，禁止客户端传入 | (scope,scope_key,period_start)，同范围同对象禁止周期重叠 |
| `model_attempts` | 主运行、序号、执行角色、步骤、供应商和模型、策略与费率快照、额度外键、发送意图、预留、实耗及核账状态。禁止保存密钥和正文 | (run_id,attempt_no)，供应商账号内非空请求号唯一 |

**会话表** `browser_sessions` 以 `token_hash` 为主键，`user_id` 引用账号，记录 `created_at` 与带索引的 `expires_at`。只保存会话摘要。读取时要求未过期且账号有效，注销删除当前记录。课程与项目权限在请求时另查。 目标设计中账号禁用与签发会话先锁同一用户行。禁用事务将账号置为无效并按 user_id 注销全部会话，任一步失败整体回滚。签发前重查账号有效性，原会话恢复或刷新须重查对应会话记录。恢复账号不恢复已注销会话。

**门禁并发**：参照现有活动组长唯一约束，待决槽在 PENDING_CONFIRM 时为 1，其他状态为空，唯一键为 `(project_id,gate_kind,pending_slot)`。同事务先关闭旧候选再插入新版。需求与规划草案各用对应运行的输入版本，允许追问使版本号不连续。人工裁决要求操作者与时间，系统取代保留来源与时间，排除在个人协作计数之外。 有图时门禁变化按 [15](./15-agents.md) 更新对应运行的同步版本与待同步标记。

**冻结读回**。项目锁内禁止同项目同 gate_kind 二次采纳。采用与待决槽同形的 accepted_slot，仅 ACCEPTED 取 1，唯一键 (project_id,gate_kind,accepted_slot)。同一读快照中从已采纳 SRS_LOCK 取 draft_version，从 projects.srs_content_json 取正文，比对门禁快照、锁定时间与阶段。无锁且未采纳返回 null。矛盾时中止相关读写，报 500 BASELINE_INCONSISTENT 并告警，禁止按最新运行修补。WBS_DISPATCH 同理绑定已派发契约和任务集合。

**派发与证据**。规划运行的 input_snapshot_json 存成员代号与用户、资格版本、成员版本、画像版本的对应表及容量依据，仅服务端可读原表。tasks.acceptance_json 固化 acceptance_ids、checks、delivery_rules 与规则版本。按 [18](./18-algorithms.md) 从全批映射和当前提交推导项目覆盖，不另存可漂移的百分比。

**协作一致性**。协作消息复用 agent_runs，计费单独使用上述两张配套表。见 [24 的有界记录](./24-context.md)。主责角色及输入版本唯一，咨询不另占输入序号。按运行加锁并条件追加，(run_id, seq) 为文档内逻辑唯一键，由服务验证。协作启用后的门禁快照保留最终 candidate_id。发布事务核对 AGREED、轮次、候选与绑定业务版本，并同时提交门禁、运行终态、事件和待同步标记。恢复不能从咨询消息推导出已采纳。

**跨表外键**：所有非空 `project_id` 引用 `projects.id`，课程资格的用户、授权人引用 `users.id`。对 `tasks` 与 `agent_runs` 分别建立 `(project_id,id)`、`(project_id,run_id)` 唯一键，供草案、交付与运行使用同项目的复合外键。`task_submissions` 以 `submission_id` 为主键，另须建立 `(project_id,task_id,submission_id)` 唯一键供复合引用。`workflow_gates(project_id,run_id)` 对应本项目运行，`task_submissions(project_id,task_id)` 对应本项目任务。`agent_runs` 的任务、提交和前序运行引用可空，但非空必须匹配同一项目，提交非空时任务必填并与提交匹配。`tasks.current_submission_id` 保持可空，在创建提交表后以 `(project_id,id,current_submission_id)` 添加指向交付 `(project_id,task_id,submission_id)` 的复合外键。写入顺序为先有任务、再新增提交、最后更新当前提交指针。范围权限在查询层仍需独立复核。

**H1.1 目标写入版本**按[写入规则](./03-contracts.md#write-rules)设计。学生画像补 `profile_version`，课程资格与项目成员表各补 `row_version`，策略、任务分配、仓库绑定、模板配置复用 `policy_version`、`state_version`、`repo_binding_version`、`config_version`。已有记录的版本从 1 起并随实际变更单调增加。隐式默认策略提供版本 0 的视图并在首次持久化后升为 1。新成员和资格的不存在条件不占用数据库版本，写入后从 1 开始。现有库升级前需核对实际结构并评审迁移。

## Integrity

**5. 一致性、迁移与删除策略。**

1. **确认与派发。** 锁定项目和门禁，重校验角色、阶段和版本；确认后同事务写冻结基线或整批任务、门禁、审计、回执与图恢复标记。事务失败不能留下半批任务。重放先按当前作用域检查授权，不能绕过已撤销的访问权。

2. **任务与附件。** 文件首先完成私有落盘，随后在业务事务登记新版本、更新当前提交 ID、待审状态、首轮审查运行、日志及回执。失败后以标记清理未被任何提交引用的临时文件，不能误删历史版本。异步审查通过“任务当前提交 ID + review_revision + 任务 PENDING_REVIEW + 提交 QUEUED”比对，拒绝迟到结果覆盖。归档与重开写事件，不物理删除历史。

3. **策略与日志。** 教师策略更新提升 `policy_version` 并写课程审计；成功释放辅助结果时重读版本。政策拦截事件不更改任务标志。日志快照去标识和避免原文泄漏，只保留必要业务字段。统计重算使用事件和版本，而非可变姓名。

4. **迁移与种子。** 文档交付不假定存在旧库。如已有 v1.0 数据，先新增表并从有依据的课程/名单原始来源确认成员，不从领任务情况自动授权；清洗策略双字段后迁为单字段，旧交付仅在可确认内容及归属后导入，不伪造审批或历史。应用使用 Alembic 按版本迁移。历史项目正式停用或删除依平台保留政策，首版界面只实现归档和关系停用。

## 6. 统计数据来源

承接、重分配、认领、提交、接受和重新打开任务均追加事件，含成员与任务稳定 ID、当时任务预估和必要版本。按时验收用统计截止时点有效通过的提交版本与该轮截止快照。站内 AI 占比只统计存在 `AI_HELP_DELIVERED` 的成员–任务对；教师禁用拦截不算辅助。报表按查询截止时刻给出结果并说明数据口径，不将估算工时解释为学生实际投入。
