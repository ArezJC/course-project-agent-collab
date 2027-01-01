"""为 API 错误提供统一的错误码和请求编号。"""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteError

MESSAGES = {
    "PROPOSAL_PENDING": "已有待审选题，请等待教师处理",
    "ALREADY_CLAIMED": "已领取过该命题",
    "DEADLINE": "请核对项目截止时间",
    "COURSE_CREATION_DENIED": "当前账号没有建课权限",
    "CREDENTIAL_REQUIRED": "请先完成本地凭据初始化",
    "ROLE_IN_USE": "账号仍有关联的教学或项目关系",
    "ORG_IN_USE": "该资料仍在使用",
    "ORG_INACTIVE": "归属不存在或已停用",
    "DUPLICATE": "登录名或同级编码已存在",
    "ADMIN_REQUIRED": "仅限平台管理员",
    "ASSIST_DENIED": "请核对课程策略、任务责任与当前版本",
    "REVIEW_CHANGED": "审查轮次已变化或已处理，请刷新",
    "INVALID_REVIEW": "请核对当前审查意见与检查项",
    "CONTEXT_CHANGED": "当前授权或资料已变化，请刷新",
    "INVALID_REPORT": "请上传有效的 DOCX 或 PDF 报告（最大 10 MiB）",
    "INVALID_LOGIN": "账号或密码不正确", "LOGIN_REQUIRED": "请重新登录",
    "NOT_FOUND": "资源不存在或不可见", "CSRF_FAILED": "请刷新页面后重试",
    "ORIGIN_DENIED": "请求来源无效", "INVALID_INPUT": "请检查输入内容",
    "CREATE_FORBIDDEN": "当前账号无立项权限", "INVALID_IDEMPOTENCY_KEY": "请提供有效请求键",
    "IDEMPOTENCY_MISMATCH": "该请求键已用于其他内容", "UNAVAILABLE": "服务暂时不可用",
    "UNSUPPORTED_MEDIA_TYPE": "请求正文请使用 application/json",
    "INVALID_JSON": "请求正文不是有效的 JSON",
    "LEADER_REQUIRED": "只有当前组长可以执行此操作",
    "STAGE_CONFLICT": "项目已离开需求分析阶段",
    "RUN_CONFLICT": "问题已更新，请读取最新进度",
    "DRAFT_VERSION_CONFLICT": "草案版本已变化，请刷新后再操作",
    "INCOMPLETE_DRAFT": "草案未通过完整复核",
    "SENSITIVE_INPUT": "请去除可能的凭据",
    "INPUT_LIMIT": "请缩短模型输入",
    "MODEL_SCOPE": "真实模型授权范围或运行模式不匹配",
    "CHANGE_PENDING": "请先确认或撤销待处理的需求变更",
    "PLAN_CHANGED": "成员、容量或期限已变化，请重新复核",
    "SRS_REQUIRED": "请先锁定包含验收条目的需求",
    "REPOSITORY_DENIED": "该关联未获授权或已过期",
    "REMOTE_UNAVAILABLE": "无法验证仓库只读权限或读取分支",
    "VERSION_CONFLICT": "资源已变化，请刷新后重新确认",
    "PRECONDITION_REQUIRED": "缺少资源版本条件",
    "BINDING_CHANGED": "请重新核对仓库绑定和版本",
    "CAPTURE_IN_PROGRESS": "项目已有取件作业",
    "EVIDENCE_MISMATCH": "快照缺失或完整性校验失败，无法核验",
    "ARCHIVED": "归档项目只读",
    "TEACHER_REQUIRED": "仅限任课教师",
    "STUDENT_REQUIRED": "仅限学生",
    "TASKS_INCOMPLETE": "须完成派发计划中的全部任务",
    "INVALID_COVERAGE": "验收条目、贡献或确认不完整",
    "INTEGRATION_REQUIRED": "请确认默认分支及完整版本",
    "REPORT_ONLY": "纯报告项目无需集成取件",
    "TEST_EVIDENCE_REQUIRED": "测试依据必须对应本轮集成版本",
    "MISSING_DELIVERY": "默认分支缺少约定交付",
    "REWORK_SCOPE": "请核对整改范围及硬依赖下游",
    "STAGE_CHANGED": "阶段或轮次已变化，请刷新",
    "TASKS_REMAIN": "请先移交未完成的任务",
    "TRANSFER_REQUIRED": "请先移交组长职责",
    "TRANSFER_PENDING": "已有待接受的交接",
    "TRANSFER_CHANGED": "交接已失效",
    "INVALID_MEMBER": "请选择当前有效成员",
    "NOT_ASSIGNEE": "仅任务负责人可操作",
    "TASK_STATE": "任务已变化或当前状态不允许操作",
    "TASK_BLOCKED": "前置任务或接口约定尚未满足",
    "DEVELOPMENT_REQUIRED": "项目尚未进入开发阶段或已结束开发",
    "NO_CHANGE": "请先修改草案内容",
    "NO_RISKS": "本次巡检未发现风险",
    "WEEKLY_PENDING": "本周周报正在生成，请稍后查看",
    "WEEKLY_EXISTS": "本周已有样例周报，请在文档中心查看",
}


def failure(request: Request, status: int, code: str) -> JSONResponse:
    request.state.error_code = code
    return JSONResponse({"code": code, "message": MESSAGES.get(code, "请求未完成"),
                         "request_id": request.state.rid, "details": {}}, status_code=status)


def register_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        if any(error["type"] == "json_invalid" for error in exc.errors()):
            return failure(request, 400, "INVALID_JSON")
        return failure(request, 422, "INVALID_INPUT")

    @app.exception_handler(StarletteError)
    async def denied(request: Request, exc: StarletteError) -> JSONResponse:
        code = exc.detail if exc.detail in MESSAGES else (
            "NOT_FOUND" if exc.status_code == 404 else "REQUEST_FAILED")
        return failure(request, exc.status_code, code)
