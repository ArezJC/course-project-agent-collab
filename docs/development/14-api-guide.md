# 14 API 开发与联调约定

下列为目标资源。根路径 `/api`，P 表示 `/api/projects/{project_id}`，C 表示 `/api/courses/{course_id}`，T 表示 `P/tasks/{task_id}`。会话与 CSRF、幂等键、强 ETag 及异常遵循 [03](./03-contracts.md#write-rules)。资源引用只在获准范围内解析。以下路径中的方法分别作用到同一格的对应资源。

<a id="stage-8-2"></a>
### P1 课程选题接口（CR-014）

| 操作 | 目标接口 | 权限与结果 |
| --- | --- | --- |
| 发布与浏览 | GET/POST C/topics | 教师发布本课命题，选课学生读可领取版本。响应含要求、截止时间与编号标准 |
| 领取 | POST C/topics/{id}/claim | 传当前版本，成功返回项目编号及组长身份 |
| 提交与查询 | POST/GET C/proposals | 初次提交或引用已退回版本重提。学生只查本人记录和意见，教师查任课范围 |
| 审核 | POST C/proposals/{id}/decision | 教师传待审版本、通过或退回决定，退回必填理由。通过返回新项目编号 |

写入带幂等键，针对既有版本的写入带强 If-Match。沿用 [03](./03-contracts.md#topic-flow) 的授权、冲突和回执规则。旧路径 POST projects 返回 405。

- 发布和提交用 JSON 字段 title（1～160 字）、requirements（1～12000 字）、deadline（包含时区的未来时间）、criteria（1～32 条非空文本，每条至多 300 字）。首次提交可带 `If-None-Match: *`。修订或重提增加 source_id 并引用原 resource_etag。201 返回 id、version、resource_etag。列表中的 criteria 是带 id、text 的数组，学生只看到当前可领取命题和本人的历版提案。
- 领取传 version。审核传 version 与 decision（APPROVE 或 RETURN），退回必填 feedback，最长 1000 字。缺少条件返回 428，强标签不符返回 412，待审冲突、重复领取、已决定或过期领取与批准返回 409。已过期提案可退回修改期限。授权重放在版本检查前核对请求摘要和当前访问权。
- 领取 201、审核 200。status 为 CLAIMED、APPROVED 或 RETURNED，退回时 project_id、leader_id 均为空。其他结果返回新项目及组长编号。详情 origin 记录 kind、id、version 及立项快照，旧项目为空。课程标准作为只读 ACCEPTANCE 条目进入正式需求。C 编号检查文本应保留对应原文，任务按 UTC 日末比较截止时间。

### 业务接口

| 范围 | 方法和资源 | 输入与主要返回 |
| --- | --- | --- |
| 会话与项目 | POST auth/login、auth/logout，GET auth/me、courses、projects、P | 会话按 [03](./03-contracts.md#authorization) 鉴权。项目详情含当前阶段、版本、可操作项和正式需求引用 |
| 课程与画像 | POST courses，GET/PUT C/policy、C/enrollments/{id}、me/profile | P1 建课另验 can_create_course，名单和策略限任课教师。策略、资格、本人技能与周容量分别条件写入 |
| 团队 | GET P/members，PUT/DELETE P/members/{id}，POST P/transfers 及 P/transfers/{id}/accept | 组长发起交接、目标成员接受。教师异常指定时带 reason，由服务核实任课权 |
| 运行 | POST P/agent-runs，GET P/agent-runs/{id} 及其 /events | 按 action 选择角色。追问补答带 context_run_id 和 user_input，任务辅助带 task_id。返回运行、结构化结果或进度 |
| 待决 | GET P/gates，POST P/gates/{id}/revisions、P/gates/{id}/decision | 编辑提交基础版本及变更，202 重新复核。确认或驳回带 draft_version、decision，驳回带 feedback |
| 任务 | GET P/tasks、T，PUT T/assignee，POST T/start | 返回任务版本、前置类型及阻塞、局部检查、责任与当前提交。改派带原因和在审处理方式 |
| 仓库 | GET/PUT/DELETE P/repository，GET P/repository/refs | 写平台、仓库标识及服务端签发的一次性授权关联。返回只读状态、绑定版本、默认分支、分支头和完整 SHA |
| 提交 | POST T/submissions，GET P/capture-jobs/{id}、T/submissions 及其 /{id} | SOURCE 用 JSON，202 返回 job_id。REPORT 用 multipart 的 file 与 task_version，保存后 201 返回 submission_id。取件详情成功后给正式结果引用 |
| 审查 | POST T/submissions/{id}/review-decisions | 任课教师提交 review_round、RETRY 或 PASS/FAIL、理由及证据编号。仅当前不确定轮次可操作 |
| 项目验收 | POST P/acceptance-rounds，GET P/acceptance-rounds 及其 /{id}，POST P/acceptance-rounds/{id}/decision | 含 SOURCE 指定默认分支头及版本，202 返回作业。纯报告 201 建轮次。决定带逐项评价及 ARCHIVE 或 RETURN_FOR_REWORK、原因与整改任务 |
| 成果 | GET P/documents、P/documents/{id} 及其 /download，GET P/artifacts/{id} | 按类型与版本查正文和来源，下载 format=md，P1 指定 docx。后端按当前权限从 RustFS 读取原件、快照或指定版本的导出文件 |
| 风险与统计 | GET P/risks、P/timeline、P/statistics，POST P/inspections | 只返回本组与时间窗。任课教师触发规则复查，组长或教师可请求周报运行 |
| P1 增量 | POST P/requirement-changes 及其 /{change_id}/decision，POST T/submissions/{id}/appeals 及其 /{appeal_id}/decision | 变更需基础版本、影响和审批。负责人针对当前打回提交附理由与补证。教师受理时追加审查轮次，拒绝须说明理由 |
| P1 推送 | POST /api/hooks/{platform}/{binding_id}，POST P/git-identities/verify | 只接验签事件，按绑定去重。验证本人平台账号，不能用提交邮箱自行认领 |

下载时，客户端只提交业务编号和允许的导出格式。桶名、对象键及存储地址仅由服务端解析。接口先检查项目与对象权限，再按[文件读写约定](./03-contracts.md#write-rules)处理。RustFS 暂时不可用时，同步读写返回 503 和请求编号，异步取件标为 FAILED。原始证据缺失或校验失败时返回 409 并标明不可核验。导出副本缺失时由服务端按冻结版本重建。

仓库首次绑定前，组长通过 POST P/repository/authorizations 指定平台和仓库标识，申请短时授权关联。按平台返回安装确认入口或项目公钥。服务校验授权后允许 PUT P/repository 引用本次关联，不能传任意 URL 或访问凭据。换绑、解绑与过期作业按[取件规则](./18-algorithms.md)处理。

P1 登录和 `GET auth/me` 返回当前用户的 `can_create_course`，供前台显示建课入口。服务端每次创建课程都复核该权限。后台目标资源见 [Admin](#admin)。

## 运行与人工处理

| 命令 | 约束 |
| --- | --- |
| POST P/agent-runs | action 取 GENERATE_SRS、GENERATE_PLAN、ASSIST、WEEKLY_BRIEF。服务按动作检查阶段与授权。自动审查由有效交付触发，客户端不得任意指定复核角色 |
| POST P/agent-runs/{id}/continue | 组长显式续查未完成批次，沿用原候选与轮次。重新核对输入版本和累计额度 |
| POST P/agent-runs/{id}/arbitration | 组长提交 candidate_version、reason 与争议编号。仅已完成复核且不存在硬错误时生成待决。仍需单独确认 |
| POST P/gates/{id}/decision | decision 取 ACCEPT 或 REJECT。草案被替代时要求刷新，不能传入替换正文 |
| POST P/requirement-changes/{change_id}/decision | P1 组长提交基础版、影响清单版本与 ACCEPT 或 REJECT。服务核对双向复核及受影响任务版本，整体提交或保持原状态 |

下列字段为联调最小集。任务返回 task_id、task_version、status、assignee_id、dependencies、blocking_reasons、checks、contributions 和当前提交引用。提交返回 submission_id、version_no、artifact_id、review_round、review_status 和证据摘要。验收轮次返回 acceptance_round_id、需求及计划版本、集成引用、任务版本、逐项证据和 coverage 的已确认数、总数及缺口。详情只返回授权字段。

## Stage 0

以下是步骤 0 已实现的接口。其余资源按计划接入。所有写请求使用配置的同源 Origin 和 `X-Requested-With: cpac`。登录后写请求再带 `X-CSRF-Token`，值取自当前会话。响应包含 `X-Request-ID` 和 `Cache-Control: no-store`。

账号密码登录和立项仅接受 `application/json`，缺少或不支持的媒体类型返回 415，JSON 语法错误返回 400，字段校验失败返回 422。失败页面显示服务端返回的请求编号，连接中断且未收到编号时不生成替代编号。立项成功的服务日志仅用请求编号和项目编号关联创建事件，不记录请求正文。

| 路径（前缀 /api） | 请求与结果 |
| --- | --- |
| GET auth/config | 返回 demo 标志。仅隔离演示环境注册 POST auth/demo/{username}，限有效演示用户 |
| POST auth/login、GET auth/me | 登录提交 username、password。返回 user（id、username、display_name、role、can_create_course）、csrf_token 和 demo。服务端会话有效期 8 小时，凭据使用 HttpOnly、SameSite=Strict Cookie，标准环境启用 Secure |
| POST auth/logout | 注销并清除会话 Cookie，成功返回 204 |
| GET courses、GET projects | 均返回授权范围内的数组。课程包含 id、name、term、can_create。项目可用 course_id 筛选，返回 id、course_id、title、project_role、stage、stage_version |
| GET projects/{id}、GET projects/{id}/members | 详情增加 initial_requirement、members、activity、actions 和 requirement_version。当前只读成员，正式需求引用为空。不可见返回 404 |
| POST projects | 8.2 起停用，使用[课程选题接口](#stage-8-2) |

立项必须带 `Idempotency-Key`，1～128 个 ASCII 字母、数字或 `._:-`。按课程、操作者、动作和键唯一。资格行加锁后复核立项许可，重放还需保有项目读取权。同键同内容重复返回原项目编号，同键不同内容为 409。创建项目、组长关系、审计和回执同事务提交。仅撤销立项许可不影响已获授权的项目读取。

## Stage 1 sample

仅演示环境注册下列接口。沿用步骤 0 的会话、同源、CSRF、JSON 和请求键要求。需求分析阶段，组长读取项目详情时，`actions` 包含 `GENERATE_SRS`，`requirement_run_id` 是最近一次运行编号，未开始时为 null。其他身份看不到此字段或回答正文。

| 项目内操作 | 请求与响应 |
| --- | --- |
| POST P/agent-runs | 首次传 `{"action":"GENERATE_SRS"}`。补答另传 `context_run_id` 和 `user_input`，对应当前运行及去除首尾空白后 1～4000 字的回答。返回 202 和 run_id、mode、status。模式固定为 SAMPLE |
| GET P/agent-runs/{run_id} | 返回 200 和运行编号、模式、状态、input_revision、context_run_id、result。result.answers 为本轮及此前的 question、answer 列表，result.missing_questions 的首项是当前问题。历史运行保留当时的内容 |

NEEDS_HUMAN 表示仍需补答。首次运行从项目读取初始需求，补答新建下一轮。SUCCEEDED 表示该轮结果已保存，尚未正式生效。最后一轮在同一事务中生成样例草案并执行本地规则复核。运行详情的 gate 保存该版状态、草案、复核依据和驳回理由，无草案时为 null。读取不产生新运行。

| 项目内操作 | 样例输入与响应 |
| --- | --- |
| GET P/gates | 返回当前待决列表，组长可见正文和复核记录，任课教师仅见 gate_id、run_id、gate_kind、draft_version、status。组员无权读取 |
| POST P/gates/{id}/revisions | 例如 `{"draft_version":1,"changes":{"A2":"冲突方未获编号，不新增记录。"}}`。待决或已驳回的最新稿允许修改 F1、N1、A1、A2 的正文，每项去除首尾空白后 1～12000 字。返回 202 和新运行回执。原待决变为 SUPERSEDED，已驳回版本保留原决定 |
| POST P/gates/{id}/decision | 驳回示例 `{"draft_version":1,"decision":"REJECT","feedback":"补充失败方结果"}`，理由必填且最多 4000 字。锁定示例 `{"draft_version":2,"decision":"ACCEPT"}`，不允许传入替换正文。200 返回 gate_id、draft_version、decision、stage 和 stage_version |
| GET P/documents、P/documents/{id}、P/documents/{id}/download?format=md | 已确认后，成员与任课教师可从项目详情的 requirement_version 和 requirement_document_id 读回对应正式版。列表为索引，详情包含 markdown，下载返回相同的冻结正文。样例从本地业务库读取，无外部存储调用 |

首次草案按补答生成 F1、N1、A1，规划角色检查后要求补齐 A2，需求角色补充一次再复核。每轮记录 checked_ids、意见、候选版本和摘要。编辑后重新校验四项，不能沿用旧意见。驳回不自动发起新运行。也可显式向 P/agent-runs 传被驳回的 context_run_id 和新 A2 正文 user_input，上一版理由随新稿保存。0002 已完成但无门禁的旧运行也可按此方式补录。锁定只冻结服务端已复核正文，项目转入 DESIGN_PLANNING，不派发任务。

写入沿用同源、CSRF、JSON 和 Idempotency-Key 要求。按当前权限校验后，同项目同人同动作同键同内容返回原回执，换内容为 409 IDEMPOTENCY_MISMATCH。过期运行、草案冲突、复核不完整或阶段变化为 409。可见项目的非组长提交返回 403，不可见项目或跨项目的运行、门禁、文档返回 404。上述复核为固定样例，不判定业务语义，不调用真实模型或启动仲裁。

## 交互示例

下例为虚构 SOURCE 请求正文。branch 和 expected_sha 必须来自服务器查询，同键重放查原作业。完整 SHA 为示意，不能用于实测。

~~~json
{"task_version":4,"repo_binding_version":2,"branch":"feature/reservation","expected_sha":"9af3b7c2f158cba497aadb3c9e106223a58c9cd1"}
~~~

~~~json
{"job_id":"J7","status":"QUEUED"}
~~~

成功后查询 J7 得到 SUCCEEDED 和 submission_id，再读该提交的审查结果。STALE 重新选版，FAILED 显示可处理原因。并行取件冲突返回 409 CAPTURE_IN_PROGRESS。验收作业成功返回 acceptance_round_id。

~~~json
{"draft_version":3,"decision":"ACCEPT"}
~~~

裁决成功返回 gate_id、draft_version、decision、stage、stage_version。状态与实际写入同源。冲突请求刷新待决列表。SSE 按运行发出进度、需补答和结束通知，前端收到通知后按 ID 读取详情。历史列表按时间与稳定 ID 游标分页。

以下是局部审查等待教师处理的示例。模型观察的 CONTRADICT 不会自动把语义问题判成 FAIL。

~~~json
{"submission_id":"S7","version_no":2,"artifact_id":"D7","review_round":1,"review_status":"INCONCLUSIVE","evidence":[{"id":"E7","path":"booking.py","lines":[42,48],"observation":"CONTRADICT"}]}
~~~

~~~json
{"review_round":1,"decision":"FAIL","reason":"时段冲突返回 500，与已确认的 409 契约不符","evidence_ids":["E7"]}
~~~

## Admin

以下为[步骤 9 已实现的后端接口](./local-development.md#stage-9-backend)（FR-24～29），统一前缀 `/api/admin`。只接受有效 ADMIN 会话，写入按[条件与回执规则](./03-contracts.md#write-rules)处理。GET 列表按游标分页，返回 `items`、`next_cursor`，可编辑项给出 `resource_etag`。详情返回强 ETag。创建成功 201，更新成功 200 并返回新版本。登录名、组织编码或生效关系冲突返回 409，字段或参数越界返回 422。禁止回传密码、散列、会话和模型密钥。

| 资源与方法 | 输入、输出和限制 |
| --- | --- |
| GET、POST `/users`，GET、PATCH `/users/{id}` | 按登录名、显示名、角色、归属或启停状态筛选。新增提交 username、display_name、role 和对应归属，初始禁用，建课权默认关闭。PATCH 仅改显示名、同角色归属或 active。未完成凭据初始化不得启用 |
| GET、PUT `/users/{id}/access` | 查看平台角色和有效权限。写入 role、can_create_course、对应的 college_id 或 class_id 及变更原因。角色限 TEACHER、STUDENT，学生的建课权必须为 false。账号资料与权限共用 users.version，变更后两处 ETag 同时失效。换角同时清除不适用的旧归属，有冲突返回 `ROLE_IN_USE`，不返回关联项目内容 |
| GET、POST `/{kind}`，GET、PATCH `/{kind}/{id}` | kind 仅 colleges、majors、classes。新增提供 code、name 和适用的父 ID，按父级筛选。更新名称或 active，不改编码或父级。有引用时返回 `ORG_IN_USE` |
| GET `/agents`、`/agents/{role_code}` | 五个角色、当前参数、可选说明版本与模型、允许范围。角色详情的 ETag 对应当前生效指针 |
| GET、POST `/agents/{role_code}/versions` | 查询历史或依据当前 ETag 发布，提交 instruction_version、model_id、max_input_tokens、max_output_tokens、timeout_ms 和原因。沿用旧值需重新校验并生成新版本 |
| GET `/health`、`/usage` | 前者返回检查时间、服务状态、工作进程心跳、排队数、失败和超时数。后者沿用[用量口径](#usage)，P1 可按 model_id 与 role_code 筛选。无心跳标未知或异常 |
| GET `/logs`、`/audit-events` | 按请求编号和时间窗检索。系统日志可筛组件、级别及错误码，返回脱敏故障摘要。审计可筛操作者、动作、结果，返回目标类型、编号、变更版本及原因码。禁止任意文件路径或日志原文下载 |

时间窗使用 UTC 的 `[from, to)`，非法区间拒绝。当前服务状态和队列深度按采样时点显示，失败数和超时数按窗口统计。监控聚合与日志检索失败显示不可用。新增师生账号的凭据初始化走[部署操作](./06-operations.md)，不经查询接口发放。本人、其他管理员和演示账号不出现在管理清单中，直接访问不可见目标返回 404。无会话返回 401，师生访问后台返回 403。

### 后台联调约定

- 登录及同源保护沿用前台。管理写请求使用 JSON，携带 Origin、X-Requested-With 和 X-CSRF-Token。新增和发布需要 Idempotency-Key。PATCH、PUT 和发布需要 If-Match。账号资料与权限共用版本，初始化凭据后也要刷新。新增重放返回原编号的当前可见资源，发布重放返回当次生成的历史版本。
- 列表 limit 取 1～100，默认 40。下一页原样传回 cursor。账号与组织按编号升序，版本和日志按编号降序。筛选字段同返回字段名，账号可按 username、display_name 模糊查找。教师只传 college_id，学生只传 class_id，专业和班级分别传 college_id、major_id。PATCH 只传改动字段，不能传 null。
- 账号初始 active、credential_ready、can_create_course 均为 false。登录名限 1～80 个字母、数字及下划线、点、@、短横线。权限和配置写入要给出 reason，审计只展示原因码。用户接口没有口令字段。
- 发布使用角色详情给出的 allowed 范围。每个角色只开放当前部署批准的说明版本与 deepseek-flash。输入 1～16000，输出 1～2048，超时 1～40000 毫秒。运行详情 config_versions 为角色到发布版本号的映射，未知时返回 null。role_versions 保留原说明版本。发布不授予外发许可。
- health 返回 sampled_at、heartbeat_at、worker、service、queued、running、failed、timed_out。心跳来自本实例后台巡检循环，未采样为 UNKNOWN，超过 15 秒为 STALE。失败和超时按运行受理时间统计，超时包含供应商超时和运行期限耗尽。usage 可选 model_id 和 role_code，按尝试创建时间统计，沿用原 roles 数组。
- logs 支持 request_id、component、level、error_code。audit-events 支持 request_id、actor_id、action、result。两个列表都支持 from、to。平台变更成功记 SUCCESS，独立记录的拒绝和异常分别记 DENIED、FAILED。查询失败提示不可用，不能当成空结果。无后台原始日志文件读取入口。

## Usage

GET /api/admin/usage 仅管理员可读。按时间窗与角色汇总尝试数、已知输入输出 Token、未知次数、预留量和估费币种。无数据与零独立表示。无项目正文、原始提示词、凭据和在线改价入口。算例见 [32](./32-cost-evaluation.md)。

### 步骤 1 演示环境 DeepSeek 扩展

沿用上方项目路径、权限和幂等契约。组长详情出现 `requirement_model="deepseek-flash"` 时，前端展示外发提示。生成、补答、重新发送和修订的请求正文须显式附带 `model:"deepseek-flash"` 才选择真实服务。未选择时按样例处理。已有链不能切换模式，授权不符返回 409 MODEL_SCOPE。补答和驳回理由各不超过 1800 UTF-8 字节，修订内容合计不超过 4500 字节。预检查出可疑凭据或超限返回 422 SENSITIVE_INPUT 或 INPUT_LIMIT。

- POST 受理返回 202 和 run_id、mode、status。REAL 的首次追问和最后一次补答触发后台执行，QUEUED 转 RUNNING。中间补答直接返回 NEEDS_HUMAN。轮询原运行 GET 可读取 model、config_version、price_version、error_code 和 attempts。每条尝试提供序号、角色、状态、预留、实际输入输出、耗时和传输结果。estimated_cny 是按冻结的高峰非缓存单价计算的六位小数估费字符串。未取得用量时输入输出及估费为 null，零用量估费为 0.000000。
- 需求分析师生成 1 至 3 个问题。收齐回答后生成 F1、N1、A1、A2，服务端固定引用关系。规划角色独立检查同版条目，首次 REVISE 允许修订复审一次，只有最终 AGREE 且覆盖全部条目才写入待确认门禁并标为 SUCCEEDED。组长手动修订从规划复核开始。
- FAILED 不发布草案。限额、超时、用量未知、无效输出或权限变化均停止，不自动重发。组长核对后可发起新运行，正文沿用 GENERATE_SRS，指定失败运行的 context_run_id、原模型和 user_input 为“重新尝试”，使用新请求键。复用相同请求键仅查询原命令当前状态。确认、驳回和正式文档读取沿用原接口，不调用模型。
- 复核 ESCALATE 或二次 REVISE 时返回 NEEDS_HUMAN，仅组长可读 result.dispute（before 原稿、draft 当前稿、rounds 各轮依据和意见）。不生成门禁。以最新运行编号和具体取舍理由补答，原样“重新尝试”返回 422 CLARIFICATION_REQUIRED。新运行按上一候选版本加一，结合最后一轮意见、争议稿和补答重新生成并复核。历史运行保留原证据，只有通过新复核才进入待确认。

<a id="stage-2"></a>
### 步骤 2 · 规划与派发（演示）

P 为 /api/projects/{project_id}。沿用会话、同源、CSRF 和 Idempotency-Key。仅演示模式注册，规划不接受客户端指定角色、复核结论或任务状态。默认走本地规则。

8.2 在服务端明确扩大授权到虚构案例的规划阶段、正式需求由真实模式产生时，组长可见 planning.model。GENERATE_PLAN 附该 model 后由后台生成和反查。意见位于 result.review.opinions，按轮次、批次记录 checked_ids、verdict、summary，另由 rounds 保存规则检查及草案摘要。组长编辑时传原运行号及完整稿件，仅重新复核。失败后人工重新发起须引用失败运行并使用新键。不自动重发未知请求。

- 组长在 DESIGN_PLANNING 对 P/agent-runs POST `{"action":"GENERATE_PLAN"}` 得 202，通过 P/agent-runs/{run_id} 或项目详情 planning.run 读取结果。编辑仍使用 GENERATE_PLAN，增加 context_run_id 和完整 draft，必须同时提供。每次编辑按新输入版本重新检查，旧门禁 SUPERSEDED。相同请求键和内容只重放，换内容 409。
- draft 包含 architecture、interface、contract_ref 和 tasks。任务包含 id、title、type、delivery（SOURCE 相对路径或 REPORT 章节）、skills、hours、assignee_id（可空）、due_at（UTC 日期）、dependencies（task_id、kind、contract_ref）和 checks（id、text、item_id、contribution）。任务号为 T 加正整数，局部检查号如 T1-C1。硬依赖契约为空，软依赖必须引用本版契约。两种边一起查环。
- 需求角色从冻结 ACCEPTANCE 条目独立分批，每批最多 8 项，演示上限 512 项、128 个任务。首稿先安排主场景，按意见补其余检查后至多复审一次。组长的编辑原样重审。结构错误如工时越界返回 422；可编辑问题如漏项、容量不足、错误成员或依赖环记录 NEEDS_HUMAN、result.errors 和条目意见，无待决。校验覆盖编号与引用，不评价自然语言语义。样例无模型调用预算或需续查的网络批次。
- 通过后 GET P/gates 返回 PLAN 待决，教师仅摘要，组员不可读未确认稿。向 P/gates/{gate_id}/decision 提交 draft_version、decision（ACCEPT 或 REJECT，驳回附 feedback）。确认重校成员、冻结条目、轮次、批次、图和正文，过期或证据不全 409。成功返回阶段 DEVELOPMENT、plan_version 和 task_count。项目详情 planning.published 展示已派发快照，P/documents 可读 SRS、ARCHITECTURE、WBS。
- 编辑时省略或只含空白的依赖 contract_ref 统一存为 null。硬依赖允许空值，软依赖缺契约时保留可修正的候选并标记 CONTRACT，不能创建待决。

<a id="stage-3"></a>
## P0 步骤 3 · 验证快照接口

仅在[专用演示](./local-development.md#stage-3)启用。P 表示 `/api/projects/{pid}`。写操作沿用同源、会话、CSRF 和 JSON 校验。验证作业不创建正式提交、不启动审查、不推进阶段。

| 请求 | 输入与结果 |
| --- | --- |
| GET P/repository | 项目成员或任课教师读取 binding 和最近 20 条 jobs。绑定存在时提供强 ETag。已获授权的组长另见 target |
| POST P/repository/authorizations | platform 固定 GITHUB，repository 须精确匹配服务端授权。返回 5 分钟、一次性的 authorization_id，后一次申请替代前一次 |
| PUT P/repository | 上述三字段。初次绑定或解绑后使用 If-None-Match 星号，换绑用 If-Match。验证部署身份、只读证明和默认分支成功返回 204 |
| DELETE P/repository | If-Match 命中后解绑并停止在途作业，返回 204。缺条件 428，条件不符 412 |
| GET P/repository/refs | 指定组长获取 version、default_branch 和 heads。无法证明只读返回 503 |
| POST P/repository/captures | Idempotency-Key 和 binding_version、branch、sha。202 返回 job_id。同键异内容或另有作业在途返回 409 |
| GET P/capture-jobs/{jid} | 查询本项目验证作业。成功带 sha256 和 size_bytes。STALE 重新选版，FAILED 显示固定原因 |
| GET P/snapshots/{jid}/download | 按项目和作业号复核权限，服务端校验长度及摘要后下载。不可见 404，原件异常 409，服务故障 503 |

该入口只接收预先登记的单仓授权。换绑验证使用同仓新版本，不接收客户端提供的 URL、凭据或存储定位符。页面上可解绑再绑定，接口也支持按强 ETag 换绑。

<a id="stage-4"></a>
## 步骤 4 · 团队与任务接口

标准与演示应用都提供下列资源，始终按本环境账号校验。写操作使用同源、CSRF 和会话认证。关键 POST 传 Idempotency-Key，PUT 和 DELETE 沿用强条件头规则。成功的条件写返回 204。

| 请求 | 规则 |
| --- | --- |
| POST courses | 教师传 name 和 term，201 返回 id。无单独的 P1 建课开关 |
| GET/PUT C/policy | 仅本人任课，mode 默认 OFF，另有 SCAFFOLD_ONLY 和 FULL，按 ETag 保存 |
| GET C/enrollments、GET/PUT C/enrollments/{uid} | 教师读取名单或单人资格。active 与 can_create 同时传入，撤销时两者均为 false |
| GET/PUT me/profile | 学生本人设置 0～168 周小时及最多 20 个技能，影响后续规划，不改历史任务 |
| PUT/DELETE P/members/{uid} | 组长从有效选课学生中加入成员或移除。新增用 If-None-Match 星号，移除用成员 resource_etag，未完成任务先转派 |
| GET/POST P/transfers、POST P/transfers/{tid}/accept | 查询待交接，发起传 target_id，教师异常指定另传非空 reason。接受不传正文，限指定成员 |
| GET P/tasks、GET T、PUT T/assignee | 任务行含 resource_etag、依赖、检查和责任。调整传 assignee_id 与 reason，空负责人可认领。普通改派仅组长，教师只在缺有效组长或原负责人失权时应急处理 |
| POST T/start | 传 task_version，未分配任务原子认领，返回新版本与 start_sha。硬边未完成或软边缺对应契约时拒绝开始，前置全部完成前 submit_blocked 为真 |
| GET P/timeline | 当前成员与任课教师可读最近 100 条团队事件。应急交接原因仅教师可见，步骤 6 已整合项目双轨时间轴 |

项目详情的 assistance_policy 为当前课程设置。规划确认后，实际状态和责任应读任务接口，不能从冻结的 WBS 推断。未授权组外对象返回 404，权限不足 403，版本条件缺失 428，冲突 412，业务状态冲突 409。

<a id="stage-5"></a>
## 步骤 5 · 交付与审查接口

演示 P 为 `/api/projects/{pid}`，T 为 `P/tasks/{tid}`。沿用同源、会话、CSRF。以下 POST 都要求 Idempotency-Key。写入主体以登录会话为准，归档不可写。

| 请求 | 业务体与结果 |
| --- | --- |
| POST P/agent-runs | ASSIST 传 action、task_id、task_version、level（SCAFFOLD_ONLY 或 FULL），202 返回运行编号。仅本人 GET P/agent-runs/{id} 在重新核权后读取，首次交付计一次事件 |
| GET T/refs | 当前可送审的源码负责人读取 repository、repo_binding_version 和 heads |
| POST T/submissions | 源码 JSON 含 task_version、repo_binding_version、branch、expected_sha，202 后查询 P/capture-jobs/{jid}。报告 multipart 仅含 task_version 和 file，校验并写入后 201 返回 submission_id。相同业务字段和文件内容重试可复用回执 |
| GET T/submissions、GET T/submissions/{id} | 列表为 rounds（新版本、新轮在前）和最近取件 job。详情给指定版的最新轮次。withdrawn 标出已经撤回的历史版本 |
| GET P/artifacts/{id} | 按当前项目权限回读并下载提交原件。缺失或摘要异常 409，存储不可用 503 |
| POST T/submissions/{id}/review-decisions | 仅任课教师处理当前 INCONCLUSIVE 轮，传 review_round、decision、reason、evidence_ids。RETRY 原件追加轮次，PASS 完成，FAIL 退回，冲突 409 |
| PUT T/assignee | 转派在审任务须强 ETag、withdraw 为 true、assignee_id 和 reason，原提交撤回，任务回到 TODO |

<a id="stage-6"></a>
## 步骤 6 · 项目督导、统计与文档

沿用 P = `/api/projects/{pid}`、当前会话和项目权限。新增路由仅在演示模式注册。写入沿用同源 JSON、CSRF 和 Idempotency-Key。时间戳以 UTC 返回。移出后历史数据同样不可读。

| 接口 | 本机演示行为 |
| --- | --- |
| GET P/risks | 最近成功 checked_at、失败 failed_at 和仍活动的 risks。首次未扫描时两时间为空。每项有连续期 id、任务、类型、首次和变化时间、状态与依赖快照、角色版本和建议。建议为空表示解释不可用 |
| POST P/inspections | 任课教师在开发阶段提交 `{}`，返回 checked_at 和变化数 changes。重复请求键读原回执。新键复查不重复产生相同风险事件 |
| POST P/agent-runs | 组长或任课教师在开发阶段提交 `{"action":"WEEKLY_BRIEF"}`，202 返回样例运行和 document_id。按项目和课程周去重，GET P/agent-runs/{id} 读取冻结结果。周报可由当前组员查看 |
| GET P/statistics、P/timeline | 可选 at 为带时区的截止时间，含该时点，不接受未来时间。统计回放完整历史，时间轴返回最近 100 条，按时间和来源编号倒序，人工与系统分轨。应急交接与教师应急转派的原因仅任课教师可见，含历史回放 |
| GET P/documents、P/documents/{id} | 类型 SRS、ARCHITECTURE、WBS、REVIEW、WEEKLY。列表含签发人、生成时间、来源、版本、当前标记与任务、提交、运行引用。详情增加 markdown。审查按任务连续编号，周报按项目编号 |
| GET P/documents/{id}/download?format=md | 冻结正文的 UTF-8 副本。启用 RustFS 时按项目、文档、版本和模板定位，缺失或损坏仅重建副本，返回前复验当前授权。存储不可用返回 503。原始证据另走 P/artifacts/{id}，缺失或不符返回 409 |
| GET /api/agents | 已登录用户查看五角色只读版本。新运行详情返回 role_versions，旧库没有记录时返回 null。真实供应商配置仍以运行的 config_version 为准 |
| GET P/usage、GET /api/admin/usage | 前者限当前项目，后者仅 ADMIN。可选 from、to 带时区，左闭右开。按尝试创建时间与角色汇总，返回尝试数、未知数、未释放预留、已知输入输出、已知估费和未定价数。无记录为 roles 空数组，未知量不计作零 |

承接数和估时按成员与任务去重，团队按任务去重并含待分配任务。已通过且未被后续事件失效的轮次按决定时点和截止快照比较，归当轮负责人。辅助占比为本人成功收到辅助的不同任务数除以本人不同承接任务数，无承接时为空。主动事件仅计需求补答和修订、需求与规划确认、规划修订、开始任务、提交和主动发起或接受交接。失败后重新发送需求请求记为 REQUIREMENT_RETRIED。此类重发、后台重试、自动审查、查看和被动接收均不计。统计不产生评分。

<a id="stage-7"></a>
## 步骤 7 · 项目验收与运行通知

本机演示开启交付存储后提供以下接口。P 代表 `/api/projects/{pid}`，R 代表 `P/acceptance-rounds`。写入沿用同源会话、CSRF 和 Idempotency-Key。重试同一命令复用请求键，改动正文、轮次或版本要换键。

| 操作 | 契约 |
| --- | --- |
| POST R | 组长传当前 `stage_version`。纯报告 201 返回 `acceptance_round_id`、新阶段版本。含源码另传 `integration`，含 `binding_version`、默认 `branch`、完整 `sha`，202 返回 `job_id`。使用 P/capture-jobs/{jid} 复查，只有 SUCCEEDED 才有轮次 |
| GET R、GET R/{rid} | 当前组员和任课教师按项目读列表与详情。详情含正式需求、计划版本、各任务版本和提交、审查轮次、逐项贡献、依赖、集成版本、评价和 coverage。集成路径 UNCHANGED、CHANGED、MISSING 分别表示同内容、需复核变化、缺失。缺失禁止确认相关条目 |
| GET R/{rid}/download | 下载单独保存的集成 ZIP。纯报告无此文件。原交付按 P/artifacts/{submission_id} 查验，下载前核对大小、摘要及权限 |
| POST R/{rid}/decision | 当前任课教师传该轮 `stage_version`、`decision`、`reason`、`evaluations`、`rework`。每个生效条目恰有一项 `item_id`、`confirmed`、`comment`。含源码的确认项还需 `test` 的 target、version、steps、result，version 必须等于集成 SHA。系统不执行学生代码 |
| GET P/agent-runs/{run_id}/events | 演示运行按会话鉴权，SSE 包含运行编号和状态，图运行另含节点与计数摘要。progress、needs_human、end 分别对应运行中、需人工处理和终态。按 ID 重查详情。重连携带 Last-Event-ID 可略过相同状态，读取通知不会记为收到开发辅助 |

ARCHIVE 需要全部确认、无整改任务，且再次读回所有原件和集成快照。RETURN_FOR_REWORK 要求非空整改任务清单，包含所选任务的全部硬依赖下游。软依赖由教师结合契约和证据决定。决定与报告、事件、阶段和任务变更同事务写入。重验产生新轮次，原轮次仍可读。文档中心按 ACCEPTANCE 类型与版本读取、下载报告。

状态或证据冲突返回 409。取件中默认分支变化标 STALE，失败后核对原因再新建作业。缺证返回 EVIDENCE_MISMATCH，存储不可用返回 503。禁止用当前分支替代原件。

<a id="stage-8"></a>
## 步骤 8 · 演示扩展

沿用上文 P 表示项目路径，T 表示 P/tasks/{tid}。用户写请求沿用现有登录、同源、CSRF、JSON 校验。下列需求与申诉命令还需 Idempotency-Key。确认成功后刷新项目、任务和文档。

| 接口 | 输入与行为 |
| --- | --- |
| GET / POST P/requirement-changes | 开发期组长读取唯一待决项或 null。提交 requirement_version、plan_version、item_id、kind、replacement、reason，返回 201 和 change_id。PROMPT 限 A2 的界面提示，保留检查正文，仅更新末尾的提示段。合并后单条检查超过 500 字时返回 422 INPUT_LIMIT，不创建待决项。RULE 修订 F1、N1、A1 或 A2，保守全量重验。读取含 before、after、impact、reuse、hours。工时为新版影响范围估时之和，结构编辑见[平台扩展](#stage-8-platform) |
| POST P/requirement-changes/{cid}/decision | decision 为 ACCEPT 时 impact 须精确覆盖预览任务，CANCEL 时传空数组。重算发现版本或任务状态变化返回 409，撤销后可重新提出。待决时发起验收返回 409 CHANGE_PENDING |
| POST T/submissions/{sid}/appeals | 当前负责人对本人当前 FAIL 提交传 task_version、review_round、reason、evidence。补证为最多 8000 字的独立文本。每轮一条，201 返回 appeal_id 和 PENDING |
| GET T/submissions/{sid}/appeals/{aid}/evidence | 按项目权限下载 UTF-8 补证并返回 X-Content-SHA256。审查历史的 appeal 含理由、状态、摘要及答复 |
| POST T/submissions/{sid}/appeals/{aid}/decision | 任课教师传 decision 为 ACCEPT 或 REJECT 并附 reason。受理得到 ACCEPTED 并追加原件审查轮次，拒绝为 REJECTED。新提交、撤权转派或换版已取代的待决项为 SUPERSEDED，迟到决定返回 409 |
| GET P/documents/{id}/download?format=docx | 仅 word_available 为真时提供。SRS、架构、周报和项目验收报告支持，WBS 和审查意见沿用 Markdown。不支持的格式返回 422，存储不可用返回 503 |
| GET P/repository | target_platform 标识服务端限定平台。binding.platform 为 GITHUB 或 GITEE，pushes.verified 和 unknown 仅统计本版。申请授权与绑定必须同时匹配平台及仓库 |
| POST P/repository/hooks/{version} | 默认未注册。仅服务端配置的单项目、单平台、单版本接收签名推送。原始 JSON 上限 1 MiB，每分钟最多 120 次，重复投递 204，同号异文 409。无效签名 403，旧绑定 409，未配置版本 404。仅此回调路径不使用浏览器会话 |

GitHub 模拟采用 [GitHub 验签约定](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)，X-GitHub-Event 为 push，X-GitHub-Delivery 为 UUID，X-Hub-Signature-256 为原始字节的 HMAC-SHA256，前缀 sha256=。正文核对 repository.id、repository.full_name、ref、after 与 sender.id。仅已核验且仍在组的 sender 关联成员，不读取作者邮箱。每次换绑须轮换专用密钥。

Gitee 保留**内部网关契约**。已完成平台验证的可信网关应规范化上述字段，正文另含 delivery，使用 X-CPAC-Event 与 X-CPAC-Delivery，正文单独签名。内网模式不接受 Gitee 原生请求。部署端另可选择[原生签名模式](#stage-8-platform)，两种模式互斥。不得将 [Gitee 回调密码](https://help.gitee.com/webhook/how-to-add-webhook/) 当作上述签名。

<a id="stage-8-1"></a>
### 8.1 · 图运行进度

GET P/agent-runs/{run_id} 在现有 REAL 需求运行详情中增加 progress。旧记录允许为空。revision 是运行输入版本，next 为下一步或终态，round、checked、batches 表示本轮、已核验批数与预期批数。completed 只含节点、角色、轮次、批次、尝试号、耗时及输入摘要。pending 列出在途节点。attempts 的 node_key 关联具体步骤，重试和初次尝试分别记账。运行失败时保留已完成步骤，缺批不创建门禁。

GET P/agent-runs/{run_id}/events 继续使用 progress、needs_human、end。图执行中的事件编号附加节点及计数，终态编号沿用原格式。通知只附 next、completed 数量与 pending 数量，不含输入、原始响应或草稿。断线后按 ID 读取详情，使用 Last-Event-ID 省略相同进度。每次读取重新鉴权，撤权后停止推送。

<a id="stage-8-3"></a>
## 步骤 8.3 · 交付角色的真实调用

沿用[步骤 5](#stage-5)的身份、CSRF 和幂等要求。授权演示项目在开发阶段向成员返回 `delivery_model`。项目详情只提示可用性，服务端重新校验每次请求。

| 操作 | 输入与结果 |
| --- | --- |
| POST P/agent-runs | `REVIEW_REPORT` 传 action、model（deepseek-flash）、task_id、task_version、submission_id、review_round。仅当前报告责任人可对本人待教师复核的提交发起。受理返回 202，同轮已受理或成功时异键返回 409 |
| POST P/agent-runs | 真实 `ASSIST` 在上述公共字段外传 level（FULL）和一个 check_id。须为教师已退回的当前轮次。服务端从当轮质量意见提取对应项，客户端不得自带正文。原无 model 的本地辅助保留 |
| GET P/agent-runs/{id}、GET P/agent-runs/{id}/events | 本人读运行状态及计量。SSE 只返回进度，首次成功领取建议时记录一次 ASSIST_DELIVERED。撤权、换版或重提后拒绝领取旧建议 |
| GET T/submissions | 质量意见存于对应 evidence 的 advice，含 run_id 和 findings。按 check_id 顺序核对 observation（SUPPORT、CONTRADICT、UNKNOWN）、section、position、reason 和 suggestion。位置由系统从原件定位。质量建议随审查报告留档，教师决定独立成版 |

报告复核从 RustFS 校验原件，仅提取约定章节首次出现的标题行，每行最多 240 字，附截断标记。最多 32 个检查项，超限或缺证转人工。质量角色不改变任务状态。本人求助只带当前选中的检查、对应标准和该项观察，不发送报告片段、教师自由文本或其他人的参考。作业在发送、结果入库和发布前复验版本、责任与授权。已发请求的用量独立结算。

<a id="stage-8-4"></a>
## 步骤 8.4 · 督导与验收建议

虚构演示范围见[运行说明](./local-development.md#stage-8-4)。项目详情对可发起者提供 `supervision_model`。POST P/agent-runs 沿用 CSRF 和 Idempotency-Key，传 action、model（deepseek-flash）、stage_version。只允许下列业务标识，客户端不能提供证据正文、推理提示或自定风险。

| action | 受理与结果 |
| --- | --- |
| EXPLAIN_RISKS | 开发阶段组长或任课教师主动请求。先按规则巡检，无风险返回 409 NO_RISKS。逐条解释风险，有阻塞时对全部阻塞合并咨询规划一次。GET P/risks 的 supervision 附 run_id、explanations 和可选 consultations，每项按 risk_id 关联。任务、前置、期限或版本改变后不显示过期建议 |
| WEEKLY_BRIEF | 开发阶段组长或任课教师请求。本地规则冻结本周通过、当前待处理及风险编号，督导补充 summary、next_steps。每课程周只发布一份。完成后从运行详情读取 document_id。原无 model 请求保留，同周已有真实文档时返回其真实来源。已有样例时模型请求返回 409 WEEKLY_EXISTS |
| ASSESS_ACCEPTANCE | 仅当前任课教师，另传 acceptance_round_id。事务外核验原件和独立集成快照。GET P/acceptance-rounds/{id} 对教师附 quality_review，按验收项和任务返回 findings。每项含 item_id、task_id、submission_id、evidence_ids、difference 和 note。差异只允许 MISSING、CHANGED、UNCHANGED、REPORT，引用必须与本轮冻结事实一致 |

受理返回 202 和 run_id、mode、status。相同业务依据重用运行，含已失败的运行。查询沿用 GET P/agent-runs/{id} 及其 events。周报对项目成员可见，风险解释限组长和教师，验收汇总限教师。模型失败不撤销风险事实或教师裁决。汇总不填写教师评语、不更新确认数。漏合并、测试版本不匹配和遗漏硬依赖下游仍由原有验收规则阻断。

<a id="stage-8-5"></a>
## 步骤 8.5 · 真实回放的批次依据

沿用现有需求修订、规划、督导、交付和验收接口。服务端选择 [FICTIONAL_REPLAY](./local-development.md#stage-8-5) 后仅种子项目 1 在对应阶段开放角色入口。每次发起和发布仍复核身份、版本、策略和授权。客户端不能指定并发数、角色、供应商地址或外发范围。

组长 GET P/agent-runs/{id} 查询该范围下 REVISE_SRS 的复核尝试时，attempts 可带 comparison。workers 为并发上限，batch_size 为分批大小，payload_sha256 是实际发送字节的 SHA-256，不含鉴权头。按 node_key 关联轮次和批号。progress.completed 中的 input 继续包含配置版本用于安全恢复。SSE 只提供状态与进度计数，时间轴不公开请求或私人辅助正文。

<a id="stage-8-platform"></a>
## 步骤 8 平台扩展接口

**结构换版。** GET P/requirement-changes?editing=true 仅限开发期组长，返回 requirement_version、plan_version、items、plan、team 和按历史已用编号生成的 next_ids。POST P/requirement-changes 的 STRUCTURE 形式传 kind、两个版本、完整 items、完整 plan 和 reason。沿用原计划任务结构及命令回执。已有任务不得通过此接口转派或切换交付类型。新任务可以留空待分配。F、N、A 编号分别为功能、约束和验收，C 条目与课程快照一致。只要保留至少一个功能和一项验收并修复引用，可增删自定义条目。退役的任务与条目编号均不得重用。原 PROMPT 和 RULE 入口仍可用于现存的对应固定编号。

待决预览含 diff.items 的前后内容与关联、added、modified、removed、contract_changed，另有 previous_plan 与 forecast。验收变动从新旧检查映射沿两版依赖传播，功能、约束、接口或架构变化保守全量重验。组长确认 impact 需包含新增、退役及受影响的存续任务。旧版仍有效，确认时重查成员、容量、当前计划与任务状态。过期提议返回 409 后撤销重算。发布在同一事务切换版本、当前边、任务映射及文档，撤回受影响的待审提交，重开应重验的完成任务并刷新风险。旧任务移出当前计划，历史送审仍可按原任务编号只读查询。贡献历史按首次实际派发版本回放。

**排期。** forecast.as_of 是 UTC 估算日。before、after 分别给出剩余 hours、预计 finish、按任务计算的 late_days 和容量未知的 unknown。未完成或重验按完整估时计算，周容量均匀分摊，同一成员串行，不同成员可并行。硬依赖等上游完成，软依赖可提前开始，交付等待全部前置。无负责人、零容量或未知前置时项目完成日为空。估算不包含节假日、外部等待、实际完成比例和教师审批耗时，不自动修改交付期限。

**Gitee 原生模式。** [专属配置](./local-development.md#stage-8-platform)启用时仍用 POST P/repository/hooks/{version}。按[平台签名算法](https://help.gitee.com/webhook/how-to-verify-webhook-keys)核对 X-Gitee-Token、X-Gitee-Timestamp 和 [Push Hook 报文](https://help.gitee.com/webhook/gitee-webhook-push-data-format)，本地容差五分钟。原生签名未绑定完整正文，须在事务外对照仓库近期 PushEvent 的仓库编号、推送人、分支、前后提交与时间。事件缺失、不可见或不符时不记活动。按平台事件编号生成稳定投递号，规范化后直接在进程内写入原有去重流程。明文密码、标签、删除分支均不接受。GitHub 与原有 Gitee 内部网关模式仍核对原始正文 HMAC。账号来源仅限服务端，凭据失效或成员无效时归入未知，不代替送审、提交作者证明或评分。
