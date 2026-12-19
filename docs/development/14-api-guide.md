# 14 API 开发与联调约定

由前后端契约负责人共同评审，指定一人维护。本页细化 [03](./03-contracts.md#api)。第 1 节按 DEV-010 源码记录；其余未落地字段、枚举、分页上限属目标设计，进入实现前随对应工作卡固定版本。已有接口若需不兼容改变先走 CR。

## 1. 当前可用接口

同源 JSON，字段使用 snake_case，主键在当前客户端安全整数范围内。时间点传含时区的 ISO 8601 字符串，后端存 UTC。登录及所有写请求检查准确 Origin。登录成功由服务端设置会话 Cookie，此后写请求带 X-CSRF-Token。立项还须带 Idempotency-Key，当前长度 1–128，字符限 ASCII 字母数字及 `._:-`。示例省略所有凭据。服务端注入 X-Request-ID，响应禁止缓存。

| 方法与路径 | 输入 | 成功响应 |
| --- | --- | --- |
| GET /health/ready | 无 | 200，status=ready，代表可读部分表 |
| POST /api/auth/login | username、password | 200，User 与会话 Cookie |
| GET /api/auth/me | 当前会话 | 200，User |
| POST /api/auth/logout | 当前会话与 CSRF | 204，无正文 |
| GET /api/courses | 当前会话 | 200，Course 数组 |
| GET /api/projects | 当前会话 | 200，Project 数组 |
| GET /api/projects/{project_id} | 项目 ID | 200，Project |
| POST /api/projects | course_id 正整数、title 去空白后 1–160 字符、raw_requirement 选填且最多 12000 字符 | 201，Project；原键同内容也返回 201 |

User 包含 id、username、display_name、role、csrf_token。Course 包含 id、course_code、course_name、semester、can_create_project。现有列表使用裸数组，不能擅自改分页结构。Project 的完整样例为：

~~~json
{"id":41,"course_id":3,"title":"实验室预约","raw_requirement":"学生预约设备","current_stage":"REQUIREMENT","stage_version":1,"my_role":"LEADER","srs_locked":false}
~~~

## 2. 新接口一致性

- 路径使用复数资源和明确动作。`P` 代表 `/api/projects/{project_id}`，`C` 代表 `/api/courses/{course_id}`。业务请求禁止额外身份、阶段、模式或越权字段。Webhook 使用独立提供方认证，不能把浏览器 Cookie 当成签名。
- 新建资源 201，异步受理 202，读取或同步更新 200，无正文 204。数字 ID 与外部不透明标识分别校验。新接口中的 run_id、gate_id、submission_id 由后端生成，均不授予访问权。
- 新的长列表默认 limit=20，建议上限 100，cursor 不透明，绑定过滤条件、资源范围、排序与首次查询快照。按 created_at、id 降序稳定翻页。后页重新鉴权，末页 next_cursor 为 null。统计另带 as_of，成员 ID 作稳定次序。无效游标返回 422，不能自动改成第一页。
- 关键 POST 在用户、动作和目标范围内比较规范化摘要。相同命令重试沿用原键，用户修改输入后新建键。业务回执只含获准重放的最小结果。运行受理回执只返回原受理标识，最新内容通过 GET 查看。HTTP 失联不能认定失败，先读服务端状态。
- 已有记录条件更新用读取到的强 ETag 和 If-Match。新建确实不存在的资格或成员用 If-None-Match: *，已停用关系恢复属于更新。GET 子项给 resource_etag。隐式 OFF 策略用版本 0 的标签。门禁用 draft_version，任务提交比对任务版本和提交轮次。详情见 [Write Rules](./03-contracts.md#write-rules)。

### 目标数据形状

`[]` 表示数组，`?` 表示可空或按动作省略。下表定义联调可见字段，角色受限字段按 [12](./12-domain.md) 过滤。不得直出数据库行。

| 数据对象 | 返回字段 |
| --- | --- |
| Profile、Enrollment、Member | Profile 含 skills[]、weekly_hours、resource_etag。Enrollment 含 user_id、status、can_create_project、resource_etag。Member 含 user_id、display_name、project_role、is_active、resource_etag |
| Policy、Config | Policy 含 course_id、access_mode、policy_version、resource_etag。Config 含 agent_code、role_name、sdlc_stage、goal、backstory、system_prompt、is_active、config_version、resource_etag，仅管理员可读配置 |
| Run、Gate | Run 含 run_id、agent_code、status、mode、source?、input_revision?、context_run_id?、reason?、output?、gate_id?、decision_status?、feedback?、collaboration?。驳回意见只给有权组长。Gate 含 gate_id、gate_kind、run_id、draft_version、decision_status、draft?。教师概要不含可编辑正文 |
| Task | id、task_code、title、description、status、assignee_id?、estimated_hours、required_skills[]、dependencies[]、blocked_by[]、deliverable_kind、acceptance、due_at?、ai_assisted、current_submission?、state_version、resource_etag |
| Submission | submission_id、version_no、task_id、submitted_at、original_name、review_status、review_revision、evidence_items[]、suggestions[]。无实际文件路径 |
| Event、Stats | Event 含 id、created_at、actor_type、actor_label、action_type、summary、task_id?、关联业务编号。Stats 含 as_of、members[]、team_task_count。每人返回 user_id、task_count、on_time_count、estimated_hours、ai_task_count、ai_ratio?、active_count |

### 目标接口清单

下列写入按 03 统一执行幂等或条件更新。冒号后的参数仅表达数据类型或取值。所有资源引用须在实际作用域内有效。

| 方法与路径 | 输入字段 | 成功返回 |
| --- | --- | --- |
| PATCH /api/auth/me | skills[]、weekly_hours 非负整数，至少一项 | 200 Profile，GET me 同步补画像 |
| POST /api/demo/session | 仅专用 local_demo，view 为 LEADER、MEMBER、TEACHER 或 ADMIN，服务端映射到预置虚构账号，沿用同源检查和已有会话的 CSRF 校验，禁止指定用户 ID | 200 User，轮换会话与 CSRF，原会话失效。标准环境不注册 |
| POST /api/courses | course_code、course_name、semester、timezone | 201 Course，任课教师从会话取得 |
| GET C/members | 教师读本课名单。组长须传 project_id，按课程、项目与身份核验 | 200 分页 Enrollment 或仅 user_id、display_name 的候选列表 |
| PUT C/enrollments/{user_id} | status、can_create_project | 201 新建或 200 更新 Enrollment |
| GET、PUT C/ai-policy | 写入只传 access_mode | 200 Policy |
| GET P/members | 含有效成员，管理视角可查停用行版本 | 200 Member 数组 |
| PUT、DELETE P/members/{user_id} | 添加普通成员或停用，不允许传项目组长身份 | 201 或 200 Member；停用 204 |
| POST P/agent-runs | agent_code，按角色附 user_input?、context_run_id?、task_id? 或规划复核 edited_payload?。禁止传 mode、source 和角色配置，审查只由提交或教师重试触发，手动督导只限教师 | 202 运行受理标识 |
| GET P/agent-runs | 仅有效组长，必填 agent_code 为 req_analyst 或 arch_planner，cursor?、limit? | 200 {items, next_cursor}，项目和角色内按 input_revision 降序，条目只含 run_id、input_revision、status、decision_status?，正文另查 Run |
| GET P/agent-runs/{run_id}，GET 同路径 /events | 无正文 | 200 Run 或 text/event-stream |
| GET P/gates，POST P/gates/{gate_id}/decision | 决定含 draft_version、decision、feedback?，派发不得附不同于已复核候选的内容 | 200 待决 Gate 数组或裁决结果 |
| GET P/tasks | 可按负责人、状态过滤 | 200 Task 数组，包含当前提交与授权历史摘要 |
| PATCH P/tasks/{task_id}/assignee | assignee_id，仅 TODO 可传空解除，REJECTED 改派须有有效接任者 | 200 Task |
| POST P/tasks/{task_id}/start | state_version，当前成员认领或本人开始 | 200 Task |
| POST P/tasks/{task_id}/submissions | multipart 的 file、note?、state_version | 202 Submission，含当前轮次 |
| GET P/submissions/{submission_id}/file | 登录后按版本下载 | 200 受限字节流，下载文件名安全编码 |
| POST P/submissions/{submission_id}/review | review_revision、action 为 RETRY、PASS 或 FAIL，人工终审必填 reason | 重试 202，决定 200 Submission |
| POST P/stage-actions | action、stage_version，归档附 evaluation，退回附 task_ids[] 和 reason | 200 Project 和 reopened_task_ids[] |
| GET P/timeline、GET P/stats | cursor?、limit?、as_of? | 200 分页 Event 或 Stats |
| GET /api/admin/agent-configs、PUT /api/admin/agent-configs/{agent_code} | 写上述 Config 的可编辑字段，固定编码、权限与版本不可写 | 200 Config 数组或单项 |
| GET /api/admin/model-usage | from、to 为 UTC 日期，按 [平台汇总](#usage) 取值 | 200 UsageSummary，管理员专用 |
| PATCH P/repository | provider、git_repo_url | 200 规范仓库标识、绑定版本、resource_etag。凭据另管 |
| POST /api/webhooks/{provider}/{project_key} | 原请求体与提供方验证信息，限绑定仓库 | 验证后新投递、重复、ping 均可 204，只有新 push 进入统计 |

项目详情目标补充冻结 SRS、已确认契约的只读视图和绑定版本。在需求、规划阶段仅组长另见 `latest_run_id`，按对应角色最大 input_revision 取值，无运行返回 null。重登先取该引用，再并行读取运行与待决列表，无引用只读列表。运行失败仍可从 context_run_id 追溯上一轮，读取逐次鉴权。门禁裁决只用当前待决的编号和版本。

- GET P 详情给当前项目成员和任课教师返回 `frozen_srs`，未锁定为 null，锁定后为 `{draft_version,content}`。content 是采纳的完整 req_analyst 输出。授权规则和异常见 [04](./04-data-model.md)。该版本与 stage_version 独立。列表仍用摘要。
- 后续派发后详情给相同读者返回 `confirmed_plan`（派发前 null，之后含 draft_version、architecture_contract），以及 P1 的 `coverage`（派发前 null）。coverage 含 srs_version、wbs_version、as_of、supported_count、total_count、items[]。每项含 acceptance_id、required_task_ids[]、state、evidence[]，证据含 task_id、submission_id、version_no、review_revision、finding。缺证据用空数组。状态取 [18](./18-algorithms.md) 的四种值。Task.acceptance 返回固化的 acceptance_json，提交记录不重写要求。
- 仅组长在当前可编辑的 WBS Gate 读到 `member_options:[{member_code,user_id}]`。界面按 user_id 关联本组名单，提交 suggested_member 只用本次的 member_code 或 null。原映射失效时不返回失效人员明细，禁止确认，提示重新规划。代号未知为 422，编辑或确认比对快照失效为 409 MEMBER_SNAPSHOT_CONFLICT。历史正文不提供人员映射。
- 历史索引包含各独立起点、失败、追问与被取代的运行，阶段变化或归档不删除。即使最新运行没有 context_run_id 也可定位历史。游标绑定项目、角色及首次最大版本。过滤值错误 422，本组非组长 403，范围外 404。索引、详情和分页逐次鉴权，归档只读，不能从旧问题恢复写权限。

### 协作摘要与人工答复

以下是 U06 的运行查询示例。摘要字段为 state、round、advisor、issues[]，每个争点有 round、summary 和供人定位的 labels[]。待处理时附 question，停止时附 reason。只展示脱敏、经过授权的证据标签。运行本身成功返回问题，未产生 gate_id。

~~~json
{"run_id":"r42","agent_code":"req_analyst","mode":"fixture","status":"SUCCEEDED","input_revision":4,"source":"FIXTURE","collaboration":{"state":"NEEDS_HUMAN","round":1,"advisor":"arch_planner","issues":[{"round":1,"summary":"并发预约的冲突规则未确定","labels":["需求 F1"]}],"question":"同设备同一时段是否只允许一次预约成功？"}}
~~~

U06 用新幂等键 POST P/agent-runs。202 返回新运行编号，重放同键得到同一受理结果。

~~~json
{"agent_code":"req_analyst","context_run_id":"r42","user_input":"只允许一次成功，其余请求提示时段不可用。"}
~~~

U07 仅允许编辑已发布且仍可见的稿件。首次受阻无稿时，沿用补答请求并将 agent_code 改为 arch_planner，context_run_id 指向受阻的规划运行。U07 的编辑稿采用 [规划输出结构](./contracts/agent-output.v1.schema.json) 作为 edited_payload，按 [03](./03-contracts.md) 重新发起规划。未复核内容直接确认返回 409 REVIEW_REQUIRED，保留本地编辑。客户端伪造 sender、顾问意见或未知字段返回 422。无权限按对象可见性返回 403 或 404。

查询逐次核权。需求与规划分歧仅本组有效组长可见。辅助仅原请求人按任务和当前策略读取。正式审查只返回获准的提交证据，督导只返回获准的风险摘要。教师门禁概要、项目时间轴和 SSE 不包含内部消息、快照、未发布候选或模型推理。

开发辅助的 `mode` 是环境，`source` 是交付来源。SCAFFOLD_ONLY 的内部模板选择见 [15](./15-agents.md)。成功发布后 GET Run 的输出示例如下。task_code 取自绑定任务，rendered 为白名单模板渲染正文。FULL 使用已校验的任务级参考结构。撤权时 GET、SSE 和重放均不得交付受限内容，进度事件不含正文。

~~~json
{"run_id":"r7","agent_code":"dev_assistant","mode":"live","status":"SUCCEEDED","source":"TEMPLATE","output":{"kind":"SCAFFOLD_ONLY","task_code":"T1","template_ids":["ROUTE"],"rendered":"POST /reservations"}}
~~~

## Usage

`GET /api/admin/model-usage?from=2026-12-01&to=2026-12-02` 使用左闭右开 UTC 日期范围，最多 31 天。服务按发送意图日期、角色、供应商别名、模型分组。totals 和 rows 只统计所选时段，lab 单独反映当前试验批次累计占用。示例使用 [32](./32-cost-evaluation.md) 中同一天的 A1、B1、A2，假定该批只有这三笔。

~~~json
{
  "as_of":"2026-12-02T00:00:00Z",
  "from":"2026-12-01","to":"2026-12-02","currency":"CNY",
  "totals":{"used_tokens":11700,"charged_micro":16840,"held_tokens":8000,"held_micro":28000,"unknown_count":1},
  "rows":[
    {"day":"2026-12-01","agent_code":"req_analyst","provider":"A","model":"sample-a","input_tokens":5000,"output_tokens":1000,"charged_micro":14080,"held_tokens":8000,"held_micro":28000,"unknown_count":1},
    {"day":"2026-12-01","agent_code":"arch_planner","provider":"B","model":"sample-b","input_tokens":4800,"output_tokens":900,"charged_micro":2760,"held_tokens":0,"held_micro":0,"unknown_count":0}
  ],
  "lab":{"used_micro":16840,"held_micro":28000,"micro_limit":50000000,"used_tokens":11700,"held_tokens":8000,"token_limit":1000000,"alert_level":0,"frozen":false}
}
~~~

alert_level 为当前占用的最高档 0、50、80、100。未配置试验时 lab 为 null，空时段返回空 rows。仅确认用量进 used_tokens，待核账保留预留，不加进 charged_micro。数据按同一读取快照返回。禁止 project_id、user_id、course_id 过滤和下钻，不返回完整供应商请求号、内部地址或正文。非管理员 403，非法日期与额外参数 422。返回标记为私有且禁止缓存。

## 3. DEV-020a 交接样例

以项目 41 为例，以下各段按顺序为请求和响应。路径中的编号均为虚构，没有授权效力。 此处为直接采纳第 2 版的分支。[驳回再生样例](./contracts/dev020a-examples.v1.json) 从同一初始条件独立执行，最后应读到第 3 版。

**POST /api/projects/41/agent-runs**，请求头还需同源、CSRF 和新的幂等键。

~~~json
{"agent_code":"req_analyst","context_run_id":"r1","user_input":"取消后时段重新开放"}
~~~

~~~json
{"run_id":"r2","mode":"fixture","status":"QUEUED"}
~~~

GET 同一运行返回 SUCCEEDED 时，output 形状见[需求样例](./contracts/agent-examples.v1.json)。若有追问，补充时使用当前运行作为前序。若已有门禁，按 GET gates 中的 gate_id 和 draft_version 裁决。决定正文不可替换 SRS。

**POST /api/projects/41/gates/g2/decision**

~~~json
{"draft_version":2,"decision":"ACCEPTED"}
~~~

~~~json
{"gate_id":"g2","draft_version":2,"decision":"ACCEPTED","current_stage":"DESIGN_PLANNING","stage_version":2}
~~~

**冲突样例**。新键再次操作已关闭候选，返回 409。客户端刷新项目和门禁，不自动换键再裁决。

~~~json
{"code":"DRAFT_VERSION_CONFLICT","message":"草案版本已变更","request_id":"example-41","details":{"draft_version":2}}
~~~

**分页样例**。事件顺序以服务端时间和稳定 ID 为准。

~~~json
{"items":[{"id":81,"created_at":"2026-09-01T10:00:00Z","actor_type":"HUMAN","actor_label":"示例组长","action_type":"PROJECT_CREATED","summary":"项目已立项"}],"next_cursor":null}
~~~

## 4. 错误、流式事件与兼容性

| 状态 | 代表性语义 | 客户端处理 |
| --- | --- | --- |
| 400 / 422 | 请求格式、非法字段、缺幂等键、无效引用或校验失败 | 保留输入，定位字段，不回显私密内容 |
| 401 | SIGN_IN_REQUIRED 或 INVALID_CREDENTIALS | 清理旧会话数据，登录失败不提示账号是否存在 |
| 403 / 404 | CSRF_FAILED、POLICY_BLOCKED 或不可见对象 NOT_FOUND | 禁止越权重试，隐藏非授权对象和阻塞项 |
| 409 | DEPENDENCY_BLOCKED、DRAFT_VERSION_CONFLICT、IDEMPOTENCY_MISMATCH | 展示有权查看的阻塞原因，重新读取，不覆盖原版本 |
| 412 / 428 | VERSION_CONFLICT 或 PRECONDITION_REQUIRED | 拉取目标资源及新标签，人工核对后再提交 |
| 413 / 415 | 上传超限或类型不符 | 本次不产生提交，提示允许范围 |
| 500 / 503 | INTERNAL_ERROR、SERVICE_UNAVAILABLE | 展示请求编号。结果不明先查状态，安全重试沿用原键 |

SSE 的 progress 仅含阶段，heartbeat 不含正文。content 只发送可发布片段，result_ready 表示可取当前快照，error 带稳定错误码和请求编号。流已打开后发生错误不再改 HTTP 状态。权限失效即结束推送。重连按 [15](./15-agents.md) 先 GET 后订阅，再补查终态。不能借流重放未发布正文。

契约负责人保留成功、空结果、拒绝、冲突与重放样例。新增可选字段先让客户端兼容，删改字段、枚举含义或成功状态须对照旧调用者、明确过渡与退出条件。后续实现导出的接口描述要与本页逐项对比，不能把目标表当现有 OpenAPI。
