# 14 API 开发与联调约定

下列为目标资源。根路径 `/api`，P 表示 `/api/projects/{project_id}`，C 表示 `/api/courses/{course_id}`，T 表示 `P/tasks/{task_id}`。会话与 CSRF、幂等键、强 ETag 及异常遵循 [03](./03-contracts.md#write-rules)。资源引用只在获准范围内解析。以下路径中的方法分别作用到同一格的对应资源。

| 范围 | 方法和资源 | 输入与主要返回 |
| --- | --- | --- |
| 会话与项目 | POST auth/login、auth/logout，GET auth/me、courses、projects、P，POST projects | 会话按 [03](./03-contracts.md#authorization) 鉴权。项目详情含当前阶段、版本、可操作项和正式需求引用 |
| 课程与画像 | POST courses，GET/PUT C/policy、C/enrollments/{id}、me/profile | 教师写前两项。策略、资格、本人技能与周容量分别条件写入 |
| 团队 | GET P/members，PUT/DELETE P/members/{id}，POST P/transfers 及 P/transfers/{id}/accept | 组长发起交接、目标成员接受。教师异常指定时带 reason，由服务核实任课权 |
| 运行 | POST P/agent-runs，GET P/agent-runs/{id} 及其 /events | 按 action 选择角色。追问补答带 context_run_id 和 user_input，任务辅助带 task_id。返回运行、结构化结果或进度 |
| 待决 | GET P/gates，POST P/gates/{id}/revisions、P/gates/{id}/decision | 编辑提交基础版本及变更，202 重新复核。确认或驳回带 draft_version、decision，驳回带 feedback |
| 任务 | GET P/tasks、T，PUT T/assignee，POST T/start | 返回任务版本、前置类型及阻塞、局部检查、责任与当前提交。改派带原因和在审处理方式 |
| 仓库 | GET/PUT/DELETE P/repository，GET P/repository/refs | 写平台、仓库标识及服务端签发的一次性授权关联。返回只读状态、绑定版本、默认分支、分支头和完整 SHA |
| 提交 | POST T/submissions，GET P/capture-jobs/{id}、T/submissions 及其 /{id} | SOURCE 用 JSON，202 返回 job_id。REPORT 用 multipart 的 file 与 task_version，保存后 201 返回 submission_id。取件详情成功后给正式结果引用 |
| 审查 | POST T/submissions/{id}/review-decisions | 任课教师提交 review_round、RETRY 或 PASS/FAIL、理由及证据编号。仅当前不确定轮次可操作 |
| 项目验收 | POST P/acceptance-rounds，GET P/acceptance-rounds 及其 /{id}，POST P/acceptance-rounds/{id}/decision | 含 SOURCE 指定默认分支头及版本，202 返回作业。纯报告 201 建轮次。决定带逐项评价及 ARCHIVE 或 RETURN_FOR_REWORK、原因与整改任务 |
| 成果 | GET P/documents、P/documents/{id} 及其 /download，GET P/artifacts/{id} | 按类型与版本查正文和来源，下载 format=md，P1 指定 docx。材料下载读取授权私有流 |
| 风险与统计 | GET P/risks、P/timeline、P/statistics，POST P/inspections | 只返回本组与时间窗。任课教师触发规则复查，组长或教师可请求周报运行 |
| P1 增量 | POST P/requirement-changes 及其 /{change_id}/decision，POST T/submissions/{id}/appeals 及其 /{appeal_id}/decision | 变更需基础版本、影响和审批。负责人针对当前打回提交附理由与补证。教师受理时追加审查轮次，拒绝须说明理由 |
| P1 推送 | POST /api/hooks/{platform}/{binding_id}，POST P/git-identities/verify | 只接验签事件，按绑定去重。验证本人平台账号，不能用提交邮箱自行认领 |

仓库首次绑定前，组长通过 POST P/repository/authorizations 指定平台和仓库标识，申请短时授权关联。按平台返回安装确认入口或项目公钥。服务校验授权后允许 PUT P/repository 引用本次关联，不能传任意 URL 或访问凭据。换绑、解绑与过期作业按[取件规则](./18-algorithms.md)处理。

## 运行与人工处理

| 命令 | 约束 |
| --- | --- |
| POST P/agent-runs | action 取 GENERATE_SRS、GENERATE_PLAN、ASSIST、WEEKLY_BRIEF。服务按动作检查阶段与授权。自动审查由有效交付触发，客户端不得任意指定复核角色 |
| POST P/agent-runs/{id}/continue | 组长显式续查未完成批次，沿用原候选与轮次。重新核对输入版本和累计额度 |
| POST P/agent-runs/{id}/arbitration | 组长提交 candidate_version、reason 与争议编号。仅已完成复核且不存在硬错误时生成待决。仍需单独确认 |
| POST P/gates/{id}/decision | decision 取 ACCEPT 或 REJECT。草案被替代时要求刷新，不能传入替换正文 |
| POST P/requirement-changes/{change_id}/decision | P1 组长提交基础版、影响清单版本与 ACCEPT 或 REJECT。服务核对双向复核及受影响任务版本，整体提交或保持原状态 |

下列字段为联调最小集。任务返回 task_id、task_version、status、assignee_id、dependencies、blocking_reasons、checks、contributions 和当前提交引用。提交返回 submission_id、version_no、artifact_id、review_round、review_status 和证据摘要。验收轮次返回 acceptance_round_id、需求及计划版本、集成引用、任务版本、逐项证据和 coverage 的已确认数、总数及缺口。详情只返回授权字段。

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

## Usage

GET /api/admin/usage 仅管理员可读。按时间窗与角色汇总尝试数、已知输入输出 Token、未知次数、预留量和估费币种。无数据与零独立表示。无项目正文、原始提示词、凭据和在线改价入口。算例见 [32](./32-cost-evaluation.md)。
