# 13 MySQL 物理设计与迁移顺序

[04](./04-data-model.md) 定义归属与事务。本表是目标字典，字段列出关键数据与约束，非建表脚本。使用 InnoDB、utf8mb4。业务标识沿用所在父表类型，时间点 UTC，版本正整数，大小和用量非负，金额用定点数，摘要与 SHA 用区分大小写的 ASCII 字段。可查询关系使用外键，JSON 仅保存小型结构化内容。

| 实体 | 关键数据 | 约束与查询路径 |
| --- | --- | --- |
| users、courses、course_enrollments、project_members | 技能、周容量、课程时区、资格、组内身份、版本 | 建立主键与活动组长唯一约束。按用户查有效关系 |
| course_topics | 课程、命题号、版本、题目、要求、截止时间、标准清单、发布人和时间 | 同课同题版本唯一，只允许领取当前有效版 |
| topic_proposals | 课程、申请人、提案号、版本、题目与要求、期限、标准、状态、审核人、意见与时间 | 同提案版本唯一，同课程同申请人最多一个待审版本，保留每轮意见 |
| project_origins | 项目、课程、来源类型、命题或提案版本引用、立项时的要求与标准快照 | 项目唯一，来源互斥，同课外键约束，批准提案引用唯一，命题引用可重复 |
| leadership_transfers | 项目、原组长、拟任者、发起者、决定时间、状态与原因 | 每个项目最多一个待接受请求。完成时核对原身份与成员资格 |
| projects、course_agent_policies | 阶段、阶段版本、当前需求和计划引用、策略与版本 | 按课程查项目，每课一个有效策略，未建时 OFF、版本 0 |
| agent_runs | project_id、发起人、角色、输入及前序运行、候选引用、配置版本、模式、状态、步骤、分批结果、仲裁理由、租约 | 项目和角色按时间倒序，状态与租约供领取，正式结果按运行唯一 |
| workflow_gates | 类型、草案版本、来源运行、复核结果、内容、决定人及理由 | 来源运行唯一。按项目、种类和可空活动槽唯一，仅待决占槽 |
| requirement_versions、requirement_items | 项目、版号、前版、来源、条目编号、类型、正文、关联验收项 | 项目内版号唯一，版内编号唯一。仅确认生成正式版 |
| tasks、task_dependencies | 任务号、计划版本、初始比较基线、责任人、状态与版本、交付规则、估时、截止、有效标志。边含前置、后置、类型、契约引用 | 项目内任务号唯一，按项目和状态、责任人和期限索引。任务对唯一，双向可查 |
| task_requirements | 任务、需求版本、验收条目、局部检查编号、贡献说明 | 联合唯一，按条目反查任务。历史映射不覆盖 |
| repo_bindings、capture_jobs | 平台、仓库标识、只读授权引用、绑定版本。作业记录目标、基线、分支、期望 SHA、租约与领取代次 | 绑定按项目和版本唯一，至多一个活动绑定。作业按目标唯一占用在途槽 |
| delivery_artifacts | 项目、来源、类型、RustFS 对象键、SHA-256、字节数、文件清单、绑定与实际 SHA | 对象键在桶内唯一。按项目和材料编号查询。来源作业和用途唯一，报告上传不依赖取件作业 |
| task_submissions、reviews | 任务、序号、负责人、提交人、材料。审查轮次、规则结果、定位、结论、理由、决定者 | 任务内提交序号唯一，提交内轮次唯一。任务只指向当前提交 |
| acceptance_rounds | 轮次、需求及计划版本、集成快照、使用的审查与证据清单、逐项结论和评价 | 项目内轮次唯一，纯报告可无集成引用 |
| documents | 项目、类型、业务来源及版本、题名、正文引用、生成时间、确认信息 | 来源版本和文档类型联合唯一。按项目、类型、时间查询。导出副本按项目、文档编号、文档版本、格式及模板版本定位，不另建业务版本 |
| risk_events | 任务、类型、开始与解除时间、来源版本 | 每任务每类一个活动期，按时间窗查询 |
| model_budgets、model_attempts | 额度范围、周期、上限、已用与预留。尝试记录执行角色、模型、计量、估费、状态、耗时 | 范围和周期唯一。运行内尝试号唯一，状态条件更新防重结 |
| collaboration_logs、command_receipts | 项目、动作、主体类型、主体标识、前后版本和变更摘要。回执含作用域、操作者、键、摘要和结果引用 | 按时间及主键回放。回执按作用域、操作者和键唯一。browser_sessions 管理会话 |

### 0012_topics · 本机迁移

[迁移](../../backend/migrations/versions/0012_topics.py)从 0011 追加三表。来源用同课复合外键，topic_id 与 proposal_id 恰有一个非空。命题按课程、命题号与申请人防重，重发新版也不重复建组。提案通过可空生成列 pending 保证每名学生每课只有一个待审版本。立项快照内 C1～C32 的编号在项目内固定，沿 requirement_items、task_requirements、acceptance_rounds 反查。操作记录和回执复用 team_events、team_receipts。

旧项目不回填。降级会移除三表，只在无选题数据的隔离旧库验证可逆结构。已有业务数据按[停写备份和恢复](./local-development.md#stage-7)操作，不能用降级代替恢复。

## 平台后台字典（P1）

| 实体 | 关键字段与约束 |
| --- | --- |
| colleges、majors、classes | id、code、name、active、version。专业必填 college_id，班级必填 major_id。学院编码全局唯一，其他编码与父 ID 联合唯一。父级外键限制删除，按父级和状态查询 |
| users | 沿用 username、display_name、role、active。新增 version、auth_version、credential_ready、can_create_course、college_id、class_id。已有有效凭据标为就绪，未就绪账号不得启用。教师只关联学院，学生只关联班级，非教师无建课权。按角色、状态、归属和 id 分页 |
| agent_config_versions、agent_config_heads | 配置按 (role_code, version) 唯一，含说明版本、模型、输入输出上限、超时、发布人和时间。每角色一条当前指针，以复合外键指向同角色版本。历史不可覆盖 |
| agent_runs、run_agent_configs | 运行保留发起人授权版本，系统任务另标来源。映射按 (run_id, role_code) 唯一，复合外键引用角色版本，重试及复核沿用原映射 |
| admin_audit_events | id、occurred_at、actor_id、action、target_type、target_id、request_id、result、reason_code、before_version、after_version。仅追加。按请求编号或时间与 id 检索，未认证时主体可空 |
| system_faults | 按请求编号和时间记录组件、级别和错误码，仅保存可公开的技术故障摘要 |
| admin_command_receipts | 按管理员、动作和请求键唯一，保存规范化摘要及对象或版本引用。独立于步骤 0 的立项回执，无课程外键 |

新增迁移按基础资料、账号扩展、审计与回执、配置及运行引用顺序实施。既有账号保留身份和启停状态，授权与记录版本从 1 起，原教师保留建课权。归属依据可信资料回填，既有运行只关联可核实的配置，缺失标未知。首版指针来自已批准的部署配置。升级切换时清理旧会话并排空旧作业，防止用新版本补写历史。

## 迁移与扩展

步骤 0 的[初始迁移](../../backend/migrations/versions/0001_foundation.py)建立 users、browser_sessions、courses、course_enrollments、projects、project_members、collaboration_logs 和 command_receipts。项目创建时间按 UTC 写入，项目内的活动组长由可空生成列 leader_slot 的唯一约束限制。立项回执按课程、用户、动作、请求键唯一，保存规范化摘要与项目引用。未进入本步骤的画像、策略、需求版本和后续动作字段随新增迁移实现。

步骤 1 的[增量迁移](../../backend/migrations/versions/0002_requirement_runs.py)从 0001 新建 agent_runs。演示运行按项目、角色和 input_revision 唯一。前序引用使用项目和运行编号的联合外键。运行行同时保存不可变的命令回执，按项目、操作者、动作和请求键唯一。每轮保存当轮输入、累计回答和剩余问题，运行与用户事件同事务写入。回退此迁移会移除运行表，保留样例数据时应先备份，禁止对正在使用的库直接回退。

[0003_srs](../../backend/migrations/versions/0003_srs.py) 只新增四张表。workflow_gates 按项目、类型和草案号唯一，来源运行唯一，活动槽仅供待确认版本占用。每版保存服务端生成的条目、修改前内容、复核轮次及正文摘要。裁决回执按项目、操作者和请求键唯一。锁定时在同一事务写入 requirement_versions、requirement_items、documents，保存确认人、时间、版本、条目关联和 Markdown 正文，同时推进项目阶段、登记事件和回执。样例只支持首次确认，正式版号 1 独立于草案号。降级会移除这四张表且不还原项目阶段，禁止对有确认记录的库直接降级。

1. 先建立身份、会话、课程、项目、成员、审计与回执表。再建立运行、用量、待决、条目、文档和审计主体，再加入任务、映射和交付。循环引用先建表后加可空指针，绑定跨项目父子时用项目与对象组合键。
2. P1 增加 requirement_changes（旧版、差异、影响、决定）、review_appeals（提交、理由、补证、处理轮次）、git_identities（平台与验证账号）、repo_push_events（绑定版本、投递号、推送摘要）。活动变更按项目唯一，投递按平台、绑定、投递号去重。
3. 数据变更遵循[升级与还原](./19-verification-ops.md)。验收时检查跨组外键、唯一冲突、撤权、两人并发、重启后租约接管和孤立文件。日志仅保留统计需要的责任、截止、估时与版本快照。

[0004_model_usage](../../backend/migrations/versions/0004_model_usage.py) 新增 model_jobs、model_budgets 和 model_attempts。作业绑定同项目的 agent_runs，保存服务配置摘要、模型名、阶段版本、截止时间、业务上下文和失败码。预算主键为 UTC 月首日期和范围编号，全局编号 0，项目取项目主键。按全局、项目顺序同事务预留。每个运行的尝试号唯一，结算锁定原尝试，未知用量保留额度，迟到用量归原周期。模型密钥、完整请求和供应商原始响应均不入库。降级会丢失计量与作业信息，不应对保留真实运行的数据库直接降级。

### 0005_planning · 步骤 2 演示落库

保留 0001～0004。project_members 增加 weekly_hours（项目内周容量，默认 8）、skills（技能数组，空值按无标签处理）。agent_runs 以 arch_planner 单独递增 input_revision，result 保留人员快照、阶段版本、需求版本、候选、各轮意见与阻断原因。workflow_gates 新增 PLAN 类型实例，沿用活动槽和裁决回执。

plan_versions 以项目及候选版本为主键，同项目同一需求版最多一批。tasks 保存初始快照、任务号、期限（UTC 截止日末）、工时、可空成员及 TODO 状态。task_dependencies 对项目内两个任务建复合外键，SOFT 引用本次接口。task_requirements 以局部检查编号绑定冻结条目与贡献。documents.version 沿用所属需求版本，新增 plan_version 关联计划，查询架构和 WBS 时返回实际计划版本。派发与以上写入、阶段变化、审计、回执使用同一事务。

## 0006_snapshots · 本地验证材料

在 0005_planning 后增加四表。repository_grants 将短时授权关联到项目、申请人、仓库和成员版本。repository_bindings 以项目和递增版本保存不可覆盖的授权及解绑历史。snapshot_jobs 按项目、发起人和请求键唯一去重，生成列限制每项目一个在途验证作业，保留版本、SHA、租期与领取代次。verification_snapshots 用项目和作业复合外键登记私有对象、长度及 SHA-256。材料登记、成功状态和协作日志在同一事务提交。正式提交和验收轮次另按后续步骤实现。

## 0007_collaboration · 协作记录

保留 0001～0006。课程新增三档策略及版本，账号新增技能、周容量和画像版本。修改画像同步未归档活动成员的规划输入，新成员从账号继承。既有项目级数据在迁移时不覆盖。leadership_transfers 用可空唯一槽限制每组一个待接受请求，接受时锁项目并复核两人。任务增加 start_sha 和 start_binding，复合外键指向同项目的历史绑定。转派不改原始计划基线。team_events 追加记录操作人、项目或课程、动作、时间和业务字段。team_receipts 以操作人、操作范围、命令键唯一去重。

## 0008_delivery · 正式提交和审查

在 0007 上新增 snapshot_jobs.task_id、task_version。项目验证使用 active_slot，任务取件按项目和 active_task 限制同一任务的在途作业。正式命令通过 team_receipts 校验目标和内容。submissions 在项目与任务内递增版本，保存送审人、任务版本、可选作业、比较结果、格式、私有对象引用、大小、摘要和撤回标记。对外使用提交编号寻址原件。review_rounds 按项目、提交和轮次唯一，记录证据、判定、理由及教师。重试保留上轮，整改新建提交，撤回保留历史。验证快照不会出现在正式提交里。

## 步骤 6 · 0009_progress

- courses.time_zone 默认为 Asia/Shanghai。agent_runs.role_versions 保留运行引用的角色版本，既有运行不虚构版本。
- inspections 按项目记录上次成功及失败时点。risk_periods 通过活动槽限制同一项目、任务和风险类型的活动期。risk_events 追加 OPEN、CHANGE、CLOSE 与事实、解释和版本。
- documents.version 继续关联正式需求，plan_version 关联规划。source_ref 区分各提交轮次的意见或统计周，revision 为相应展示版本。旧轮次只迁移仍存在的已决定意见。新增正式报告后拒绝直接降级，需从配套备份还原。
