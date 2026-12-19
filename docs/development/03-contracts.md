# 《基于角色分工的课程项目智能体协作管理系统》系统详细设计说明书

**目标基线 H1.1 + [CR-002](./00-decisions.md#cr-002) + [CR-003](./00-decisions.md#cr-003)。** 本文描述规划目标，不代表已实现、部署或通过验收。实施证据见 [DEV-010 验收记录](./acceptance.md)；维护顺序见 [变更规则](./change-management.md)。

[需求编号](./01-srs.md#requirements) · [数据与事务](./04-data-model.md#integrity) · [测试追踪](./05-acceptance.md#traceability)

## Authorization

**1. 身份、权限与事务。**

服务端登录会话只携带可验证身份，操作时读取有效账号、任课关系或项目成员关系。平台账号类型为 ADMIN / TEACHER / STUDENT；项目内 LEADER / MEMBER 与账号类型分开。任务、草案、运行、交付文件都按“项目 + 对象”查询，不接收可决定操作者身份的 `operator_id` / `leader_id`。路径不在可见范围返回 404；可见对象上的无权动作返回 403。AJAX 客户端使用同源会话，写请求需要 CSRF 防护；标准部署 Cookie 使用 HttpOnly 和 Secure。管理员配置授权不是项目数据授权。

关键 POST 的幂等范围和重放按 [Write Rules](#write-rules) 统一；不得因旧回执而绕过当前授权。应用锁定并复查目标行；权限和当前对象状态均在业务写入前重新判断。业务状态、草案版本或未完成依赖冲突返回 409；HTTP 条件写入的失败按下面的 412/428 规则。只返回有权查看的阻塞项。400/422 表示请求或结构无效，413 体积超限，415 不支持媒体。所有请求带可追踪的请求编号；不向客户端暴露模型密钥、文件真实路径或内部栈。

## 2. 工作流编排与草案生效

`ProjectCollabState` 保存 `project_id`、`course_id`、`run_id`、`current_stage`、`input_revision`、`locked_srs_ref`、`config_version`、`output_schema_version`、`validated_output_ref`。持久化可用的最小上下文或快照引用，不保存模型密钥。每个 `run_id`对应一个稳定且不对用户授权的 LangGraph `thread_id`；前端不能指定业务写入的图线程。

**协作切片**。保留主责 agent_code 和原 thread_id，图只增加协作状态、轮次、最新消息序号与候选引用。服务按 [22](./22-collaboration.md) 选择咨询角色，并按 [23](./23-messages.md) 构造内部消息。主责输出仍走原结构。咨询输出不得进入主责写入接口。DEV-020a 的独立样例不执行此切片。

- GET 运行可返回 [14 的协作摘要](./14-api-guide.md)。NEEDS_HUMAN 只返回问题和可见依据。组长用新键向原角色提交 context_run_id 和 user_input，按新输入版本复核，不从客户端接受意见、轮次或参与者列表。
- 编辑 WBS 用新键 POST P/agent-runs，传 arch_planner、同项目已发布且仍有权读取的原规划 context_run_id 与完整 edited_payload。首次规划遇到 NEEDS_HUMAN 且没有可见稿时仅能补答，拿未发布运行提交编辑稿返回 409 REVIEW_REQUIRED。核对前序、阶段及冻结版本，重跑规则和复核。提交编辑稿不等于确认派发。裁决时若附带不同的内容，返回 409 REVIEW_REQUIRED。内容一致按规范化业务对象比对，不凭客户端声明的摘要。
- 开新门禁时核验 AGREED、运行与最终候选同版，裁决时再次核对绑定关系与权限。候选未通过不得开门禁。新运行失败不撤销旧版已获复核的待决。

1. **需求对齐：** `SrsDraft` 输出 `project_summary`、`scope`、`functional_requirements`、`non_functional_constraints`、`acceptance_criteria`、`missing_questions`。若缺关键信息，展示追问，后续用 `context_run_id` 衔接同一项目输入；齐备才形成门禁。需求和验收条目编号稳定，错误引用不允许采纳。

2. **架构与 WBS：** `PlanDraft` 输出 `architecture_contract` 及任务列表。任务包含本项目唯一编号、验收条目编号、类型、依赖、技能标签、2–8 小时预估、拟负责人和截止时间；人员可为空。不接受不存在、跨项目、自依赖或有环的任务引用。每个必须交付的 SRS 条目至少关联一个有验收依据的任务；基础设施任务可另列验收规则。先按技能覆盖匹配，再考虑剩余周工时；工时不足人工确认是否待分配，不自行超配。

   每项任务另须提供类型对应的 `delivery_rules`，详见 [18](./18-algorithms.md)。组长确认的是规则、检查清单、验收映射及负责人建议在内的完整版本。编辑时按 context_run_id 的成员映射解析，先核对资格和版本，再生成快照。发布及派发时重验，快照失效禁止派发，不能重排名单后沿用代号。

3. **挂起和裁决：** 模型输出通过 Schema、业务校验与适用的交叉复核后，业务库写草案及门禁版本，图在对应节点挂起。审批时服务端校验组长权限、版本、项目阶段和仍待确认状态；WBS 编辑稿先重新复核，裁决只作用于同一已复核内容。采纳时在 MySQL 同一事务中完成门禁、冻结或派单、项目阶段、日志和回执。驳回时只关闭旧草案并追加意见，可另发生成请求；不改冻结数据。

4. **断点与恢复：** 刷新浏览器时直接读取 MySQL 的门禁。图恢复使用原 `thread_id`；业务裁决定稿后保留待同步标记。启动时核对未完运行和标记，若图检查点尚未写入则按可信草案重建或安全结束旧运行，不能重复冻结或派单。故障测试覆盖业务确认已提交但图未恢复、以及草案已存但连接中断两种情况。中断节点不包含不可重复的外部写操作。参见 [LangGraph 中断与恢复](https://docs.langchain.com/oss/python/langgraph/interrupts)。

### DEV-020a

**FR-07 的交接设计，待实现。** 以下 `P` 是 `/api/projects/{project_id}`，写请求均按[写入规则](#write-rules)校验。数据来自当前登录组长有权限的同一项目。演示样例也走相同的服务端校验与事务。

| 操作 | 输入与成功结果 | 禁止的副作用 |
| --- | --- | --- |
| `POST P/agent-runs` | `agent_code=req_analyst`，首次读取项目原始需求，补充或按驳回意见重跑时携带同项目的 `context_run_id` 和补充内容 `user_input`。受理后 202 返回 `run_id`、`mode`、`status`。 | 重放返回原运行。前序运行须属于本项目的需求分析，不能引用其他项目或越过已冻结阶段。 |
| `GET P/agent-runs/{run_id}` | 200 返回运行状态、模式及经校验的可见结果。追问未清空时显示问题，只有信息完整且引用有效时才产生门禁。 | 查询不重启生成。失败或过期结果不发布可采纳草案。 |
| `GET P/gates` | 200 返回当前待决列表，组长可见 `gate_id`、`run_id`、`gate_kind`、`draft_version` 和草案内容。任课教师仅见概要。 | 无待决时返回空列表，读取不生成新版本。 |
| `POST P/gates/{gate_id}/decision` | `draft_version` 与 `decision` 必填。驳回必须有非空 `feedback`，采纳按服务端草案冻结。200 返回门禁 ID、版本、裁决、项目阶段和 `stage_version`。 | SRS 裁决不接收客户端替换的冻结正文。驳回不推进阶段、不自动创建新运行。采纳不创建任务。 |

需求与规划各按项目和角色分配单调递增的 `input_revision`，独立于阶段版本。同键重放不递增。受理和发布分别锁项目。发布检查当前阶段、最新输入、请求人权限，规划另比对冻结 SRS 版本。仅发布新门禁时同事务关闭旧候选并标明系统取代，追问或失败不关闭待决。旧版先获采纳，晚到生成记 SUPERSEDED，不能改写冻结或再派单。新版先发布，旧版新键裁决返回 409。恢复同一运行不能重复创建门禁。

重新登录后，组长从项目详情取当前阶段最新运行引用，从门禁列表取仍可裁决的候选，两者可能来自不同输入。前序运行限定同项目、同角色且可见，不能用旧引用恢复过期权限。 锁定后从 GET P 的 frozen_srs 取已采纳版本，不能用最新运行、空待决列表或阶段版本推断。协作接入后，历史分歧从下方分页入口发现，不依赖前序链。

裁决时按项目、门禁顺序锁定，重查权限后优先处理已有回执。用新键操作已关闭或已被取代的版本返回 409 `DRAFT_VERSION_CONFLICT`。同键改决定返回 409 `IDEMPOTENCY_MISMATCH`。采纳仅增加一次阶段版本，并使项目查询返回 `srs_locked=true`。事务失败后门禁仍待决，原键可重试。

## States

**3. 状态机与后端规则。**

| 对象 | 当前状态与动作 | 前置条件 | 结果 |
| --- | --- | --- | --- |
| 项目 | REQUIREMENT：采纳 SRS | 项目组长；有效需求草案 | DESIGN_PLANNING |
| 项目 | DESIGN_PLANNING：确认 WBS | 项目组长；SRS 已锁；契约与任务图有效 | DEVELOPMENT |
| 项目 | DEVELOPMENT：START_QA | 项目组长；已派发任务非空且全部 DONE | QA_ACCEPTANCE |
| 项目 | QA_ACCEPTANCE：ARCHIVE | 任课教师；结题评价留痕且任务仍全部 DONE | ARCHIVED |
| 项目 | QA_ACCEPTANCE：RETURN_FOR_REWORK | 任课教师；给出问题任务和理由 | DEVELOPMENT；相关任务重开 |
| 任务 | TODO：认领并开始 | 当前为项目成员；任务未分配或已分配给本人；依赖全部 DONE | IN_PROGRESS |
| 任务 | IN_PROGRESS / REJECTED：提交 | 负责人；仍在 DEVELOPMENT；依赖全部 DONE；支持的文件保存成功 | PENDING_REVIEW |
| 任务 | PENDING_REVIEW：审查决定 | 仅匹配当前提交；确定结论或人工复核 | 通过 DONE；明确不合格 REJECTED；不确定不改变任务状态 |
| 任务 | DONE：按项目验收退回 | 任课教师通过项目退回动作选择问题任务；包含其所有已完成下游 | REJECTED；保留此前通过证据 |
| 草案 | PENDING_CONFIRM：采纳或驳回 | 对应项目组长；草案版本未过期 | ACCEPTED 或 REJECTED |

组织组内成员与变更负责人均面向有效课程资格；组长不能通过名单接口移除自己。正常重分配限 TODO/REJECTED，仅 TODO 可解除分配，REJECTED 直接转给有效成员并保留重提入口；在审提交的负责人不会被事后更换。项目退回时按依赖图求闭包，在一笔业务事务中重开相关任务，旧通过证据仅供追溯，不再计当前覆盖，不要求逐卡改状态。提交重检依赖和当前版本；归档不开放修改。 资格停用、成员移除与已有责任冲突返回 409 RESPONSIBILITY_CONFLICT，强制撤权和恢复见 [12](./12-domain.md#continuity)。

## Review

**4. 策略和审查。**

### 4.1 开发辅助

读取课程策略及全局配置，缺失策略视作 `OFF`。先检查调用人、任务、项目阶段和当前策略：

- `OFF`：记录 `POLICY_BLOCKED` 并返回 403，不调模型。

- `SCAFFOLD_ONLY`：渲染服务端可控的目录、建表 SQL、空路由或函数签名；不把生成业务逻辑的决定交给提示词。

- `FULL`：允许输出指定任务级参考，依赖已冻结的接口契约。生成阶段的 SSE 只发无正文的进度，模型片段先缓冲，不流出未审核代码。发布事务重查并锁定作用域、策略和配置版本；若已改变或撤权，丢弃未发布的正文并留痕。以后查询已保存结果也重新验权限和策略，不因拥有旧运行 ID 而恢复正文。

通过约束后，最终发布和 `AI_HELP_DELIVERED` 事件一起写入业务库，才置任务的 `ai_assisted`。指的是站内对该任务成功提供参考，不等于学生采用了参考代码。客户端不得保存模型密钥。

### 4.2 双模交付

按任务 `deliverable_kind` 接收 REPORT（DOCX、PDF）或 SOURCE（ZIP）。上传验证扩展名、内容类型和安全上限；传输不合法不创建提交。收到后生成不可猜测的文件标识，保存原始字节与摘要，服务端存储不公开。解析按大小、页数、文件数、解压总量和时限设有限额；初始建议上限为上传 20 MiB、PDF 150 页、ZIP 2,000 条及累计解压 200 MiB、解析 10 秒，部署时可配置，验收按实际锁定值。ZIP 读取受限条目内容，不运行、不写入共享目录。

- **报告：** 根据任务对应的预期章节及计数规则判定。默认按规范化可提取文本的非空白字符数计数，章节识别依赖大纲或可提取标题；在有效解析后才判 1,500 字符下限。没有可提取文本的扫描件标记无法自动审，由任课教师复核。需要换文本版时，须先有明确打回结论，不能覆盖待审文件。

- **源码：** 核对 README 和该任务声明的依赖清单（如 Python 的 requirements.txt 或前端的 package.json），只提取路径、接口定义及必要证据摘要。不能检查运行时正确性。

- **审查结果：** `ReviewResult` 含 `outcome`、`evidence_items`（需求/验收项、观察位置和结论）、`missing_items`、`suggestions`；覆盖比例为有肯定证据的必验条目数除以必验条目总数，分母为 0 显示不适用；评分和比例不替代硬规则。`PASS`、`FAIL`、`INCONCLUSIVE` 和处理中 `QUEUED` 分开。已确认的硬规则失败可立即打回；输出解析失败、模型异常、无法核对证据留待审。任课教师可对当前 `INCONCLUSIVE` 提交重试或按证据留下终审理由，不可跳过已确定的硬规则失败。提交与教师重试均同事务登记对应轮次的审查运行。自动结果只可作用于当前提交、相同轮次、任务 PENDING_REVIEW 且审查 QUEUED 的记录。角色停用或调用结果无法确认时保留确定性硬规则，无法判定的转 INCONCLUSIVE。

- **演示与降级：** `fixture` 使用固定题目和专门文件验证流转，输出标记“演示样例”。真实运行失败时，SRS/WBS 可展示规则草案供人工编辑和再校验，审查故障则留待审，不借模板代替真实的检核结论。

## Write Rules

**H1.1 规划口径**，历史编号 D-005 的来源状态见[决策登记](./00-decisions.md)。当前已实现的子集见 [DEV-010](./architecture.md)。

- **关键 POST：** 创建课程、立项、创建智能体运行、门禁决定、开始任务、提交附件、教师审查和项目阶段动作要求 `Idempotency-Key`。`login`、`logout`、演示会话不使用业务回执表；Webhook 使用提供方投递去重。比较依序为：验证会话与当前对象权限 → 按范围找回执 → 相同摘要回原结果，不同摘要返回 `IDEMPOTENCY_MISMATCH` → 无回执才检查业务状态并执行。已经撤权时即使存在回执，也不得读取原结果。不可确认的状态不得被重放修复。
- **并发写现有记录：** 本人画像、课程策略与资格、组员增减、负责人分配、仓库绑定、管理员配置用 `If-Match` 回传读取到的强 ETag。资源 GET 返回 ETag；列表或项目详情中的可编辑子项给出对应的 `resource_etag`，不能用列表整体标签代替目标版本。创建确实不存在的资格或成员用 `If-None-Match: *`；默认 OFF 的显式策略资源有版本 0，使用其 ETag。HTTP 前置条件不成立返回 412 `VERSION_CONFLICT`，缺少要求的条件头返回 428 `PRECONDITION_REQUIRED`。客户端刷新后由调用者决定是否再提交，不能跳过校验。门禁决定仍以其草案版本为准，提交以当前任务和审查轮次绑定。
- **摘要规则：** 项目内命令以项目为回执范围，摘要包含动作和规范化目标路径中的全部对象 ID，防止同键误取其他门禁或提交的响应。JSON 写入取按字段规范化的业务体和作用域；multipart 只比较业务字段及文件内容 SHA-256，不把 boundary 或传输头列入。新文件字节即新提交。身份与授权不能取自提交文件名、模型输出或用户请求体。
- **错误边界：** 未登录或凭据失效 401；可见对象但无动作权 403；不可见或不存在对象 404；业务状态、草案版本和幂等冲突 409；HTTP 写条件失败 412、缺少写条件 428；格式 400/422、体积 413、类型 415。示例稳定码：`POLICY_BLOCKED`（403）、`DEPENDENCY_BLOCKED`、`DRAFT_VERSION_CONFLICT`、`IDEMPOTENCY_MISMATCH`（409），`VERSION_CONFLICT`（412）。输出包含 `code`、`message`、`request_id` 及授权范围内的 `details`，不暴露密钥、附件私有路径或内部栈。参考 [RFC 9110 §13.1](https://www.rfc-editor.org/rfc/rfc9110.html#section-13.1) 与 [RFC 6585 §3](https://www.rfc-editor.org/rfc/rfc6585.html#section-3)。

## 模型外发与计费边界

在真实步骤执行前由服务依次读取当前授权、[路由策略](./30-model-routing.md)、供应商许可和用量上界。先锁业务范围及运行，再锁额度并提交发送意图。角色、审批和提交的幂等键不能代替 (run_id,attempt_no) 计费标识。按 [29](./29-token-governance.md) 结算后再校验可交付性。账单核对不创建新业务命令，业务回滚不抹去实际费用。

- 受理后因余额不足、无合规候选或结果未知，按 [27](./27-guardrails.md) 返回运行原因 BUDGET、NO_ROUTE 或 OUTCOME_UNKNOWN。仍须遵循正式审查转人工与督导保留规则告警的处置。已撤权者不能凭失败原因取得内部信息。
- 只接受业务输入。客户端提交模型、凭据、地址、费率、配额或切换开关均拒绝为 422。模型停用或替换由部署负责人控制，U13 的角色配置写入不能更改这些设置。

## API

**5. REST 与 SSE 接口。**

路径表中的 `P` 表示 `/api/projects/{project_id}`。写操作均检查当前作用域，关键写入按 [Write Rules](#write-rules) 约定执行。下面是 H1.1 + CR-002 + CR-003 目标接口，不与 v1.0 的任意状态 PATCH 并存。账号及基础档案管理见 [CR-001](./07-baseline-review.md#cr-001)。

| 方法与路径 | 输入 / 输出要点 | 使用者 |
| --- | --- | --- |
| POST /api/auth/login；POST /api/auth/logout；GET /api/auth/me | 验证账号、建立/结束会话、返回本人资料。 | 当前用户 |
| PATCH /api/auth/me；POST /api/demo/session | 更新本人技能/工时；建立预置视角会话，正式环境不注册后一路由。 | 本人；本地演示 |
| GET/POST /api/courses；GET /api/courses/{course_id}/members；PUT /api/courses/{course_id}/enrollments/{user_id} | 列本人可见课程、建课、授权学生；能管理名单的教师见完整名单，组长必须传 project_id 并验证同课及有效组长身份，只见候选人的必要字段。 | 按课程权限 |
| GET/PUT /api/courses/{course_id}/ai-policy | 查看有效策略；更新 `access_mode`、策略版本。 | 可见课程的已授权人读；任课教师写 |
| GET/POST /api/projects；GET P | 列项目、立项、返回阶段、冻结状态和版本；会话本人为新项目组长。 | 按项目归属；有课程资格的学生可建 |
| GET P/members；PUT/DELETE P/members/{user_id} | 查看、添加、移除有效项目成员；删除为关系停用。 | 项目或任课教师可读；项目组长维护 |
| POST P/agent-runs；GET P/agent-runs/{run_id}；GET P/agent-runs/{run_id}/events | 按 [15](./15-agents.md) 受理需求、规划、开发辅助或教师手动督导，不接受直接创建质量审查；输入 `agent_code` 与按角色结构校验的内容；GET 事件流只读。 | 各角色按动作权限 |
| GET P/agent-runs | 必填 agent_code，仅 req_analyst、arch_planner，按 [14](./14-api-guide.md) 分页查历史索引，包括没有后继引用的运行 | 仅本项目有效组长，跨阶段及归档后可读 |
| GET P/gates；POST P/gates/{gate_id}/decision | 查待确认；提交 `draft_version`、`decision`，驳回须说明。WBS 只接受已复核版本，变更先另发规划复核。 | 项目组长确认；任课教师可看概要 |
| GET P/tasks；PATCH P/tasks/{task_id}/assignee；POST P/tasks/{task_id}/start | 读看板，调整负责人，验证依赖后认领并开始。 | 项目或任课教师可读；组长分配；任务执行者开始 |
| POST P/tasks/{task_id}/submissions；GET P/submissions/{submission_id}/file | multipart 上传并返回 `202` 和提交 ID；受权请求原始版本文件。 | 负责人提交；本项目或任课教师按权限查看 |
| POST P/submissions/{submission_id}/review | 在待审且不确定时重试或写人工结论及理由。 | 任课教师 |
| POST P/stage-actions | `START_QA`、`ARCHIVE`、`RETURN_FOR_REWORK`；按动作需要结题评价或整改理由/任务。 | 项目组长发起；任课教师裁决 |
| GET P/timeline；GET P/stats | 分页返回项目时间轴、统计口径和截止时间。 | 本项目成员、本课程教师 |
| GET /api/admin/agent-configs；PUT /api/admin/agent-configs/{agent_code} | 版本化配置和启停；不改固定编码、门禁规则或权限。 | 平台管理员 |
| GET /api/admin/model-usage | 只读平台 UTC 日汇总、执行角色、供应商与模型分组、确认用量、预留及待核账提示，字段见 [14](./14-api-guide.md) | 仅平台管理员，不支持按学生或项目钻取 |
| PATCH P/repository；POST /api/webhooks/{provider}/{project_key} | 绑定仓库；验签成功、匹配绑定仓库后接收推送。 | 组长绑定；已验证提供方回调 |

SSE 发送 `progress`、通过授权与校验后可展示的 `content`、`result_ready`、`error` 和 `heartbeat`。首版断线恢复采用 **GET 同一运行的权威快照，再订阅后续事件**，不承诺补发遗漏片段，也不要求持久化流事件序号。若已结束，从 GET 读取经授权的结果；不会重新调用 POST。辅助正文只在授权发布之后可见，结构化草案以最终校验结果为准。运行原因和模式由 GET 返回。真实生成首字计首次可展示的有效内容，不计心跳和一般进度。

## 6. 督导、仓库与统计

- **进度督导：** P2 按单实例调度，默认每 30 分钟查活跃项目。临期取距截止 0～24 小时且仍 TODO；逾期取未 DONE 且已越过截止时间；阻塞取有未完成前置。按风险类别、任务、状态期去重，周报按课程时区汇总，手动触发与定时走同一服务。规则预警不依赖模型可用。

- **仓库推送：** 只接受绑定仓库的 push 事件，校验提供方身份并检查项目与仓库匹配，不将测试 ping 计为推送。GitHub 按官方原始请求体验证签名；Gitee 采用其签名模式，字段与测试回调在 P2 以平台实际交付复核后锁定，不假定与 GitHub 相同。通过项目、平台及提供方事件 ID 去重；缺少 ID 才用规范化推送标识。只保留必要的分支、变更摘要和事件时间，不克隆或运行学生代码。参见 [GitHub Webhook 校验](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries) 和 [Gitee WebHook 密钥验证](https://help.gitee.com/webhook/how-to-verify-webhook-keys)。

- **统计指标：** 按项目、截止时刻、成员/任务对去重计算承接任务和累计预估工时。同一任务重分配可在多个成员的个人历史中出现，团队任务数另按任务去重。已按时验收须截至统计时刻仍为 DONE、截至该时点有效通过版本的时间不晚于该轮锁定的截止时间，记录到当时实际负责人；无截止日期不统计为按时。成功提供的站内辅助按实际调用成员与任务去重，再除以该成员承接任务数；分母为 0 显示“不适用”。主动协作仅计有效的需求补充、确认、认领、提交等事件，不计页面操作、重复请求或后台生成。
