export const translations = {
  "zh-CN": {
    app: "课程项目智能体协作台", workspace: "课程教学工作台", theme: "主题", language: "语言", light: "浅色", dark: "深色", skip: "跳到主要内容",
    login: "登录工作台", loginLead: "使用课程账号查看课程和项目。", username: "用户名", password: "密码", signingIn: "登录中…", signIn: "登录", signOut: "退出登录", signingOut: "退出中…",
    initial: "正在检查登录状态…", retry: "重试", requestId: "请求编号", sessionEnded: "登录状态已失效。请重新登录。",
    courses: "课程", allCourses: "全部课程", home: "项目大厅", overview: "你的课程与项目", overviewLead: "只显示你有权访问的课程和项目。",
    create: "创建项目", createFrom: "开一个新项目", noCreate: "没有可立项的课程。请向任课教师确认你的立项资格。",
    noTeacherCreate: "立项由有资格的学生发起。", filter: "按课程筛选", loading: "正在加载课程和项目…", loadingDetail: "正在加载项目…",
    emptyCourses: "当前账号还没有可访问的课程。", emptyProjects: "当前范围内还没有可访问的项目。", unavailable: "课程信息不可用",
    projects: "项目", stage: "项目阶段", currentStage: "当前阶段", scope: "当前范围", role: "身份", need: "初始需求",
    noRole: "未显示项目身份", open: "打开项目", back: "返回项目大厅", notFound: "项目不存在或你无权查看。", unknownStage: "未识别的阶段",
    createLead: "新项目从需求分析开始。创建人会成为项目组长。", pickCourse: "选择课程", projectTitle: "项目名称", initialRequirement: "初始需求描述（选填）", requirementHelp: "说明要解决的问题和预期结果。提交前请勿填写密码或私密信息。",
    required: "请填写下方标为必填的内容。", invalidTitle: "项目名称不能为空。", invalidNeed: "初始需求不能超过 12,000 个字符。", invalidCourse: "请选择可立项的课程。", saving: "正在创建…", created: "项目已创建。",
    locked: "需求已锁定", unlocked: "需求尚未锁定", noNeed: "没有初始需求内容。",
    teacher: "任课教师", admin: "系统管理员", student: "学生", leader: "项目组长", member: "项目组员",
    requirement: "需求分析", planning: "架构与规划", development: "开发", review: "项目验收", archive: "已归档",
    network: "无法连接服务，请检查连接后重试。", invalidResponse: "服务返回了无法读取的数据，请稍后重试。", denied: "你没有权限执行此操作。", formError: "提交内容不符合要求，请核对后重试。", conflict: "收到冲突结果。请先查看项目列表，再决定是否重复创建。",
    tooManyDrafts: "未确认的立项请求太多。请先核对项目列表，再结束当前会话。", checkAfterRefresh: "本页重试相同内容不会重复发送新的立项请求标识。刷新或重新登录后，请先查看项目列表再重试。",
    credentials: "用户名或密码不正确。", generic: "操作未完成，请稍后重试。"
  },
  en: {
    app: "Course Project Collaboration", workspace: "Course Workbench", theme: "Theme", language: "Language", light: "Light", dark: "Dark", skip: "Skip to main content",
    login: "Sign in to the workbench", loginLead: "Use your course account to view courses and projects.", username: "Username", password: "Password", signingIn: "Signing in…", signIn: "Sign in", signOut: "Sign out", signingOut: "Signing out…",
    initial: "Checking your session…", retry: "Retry", requestId: "Request ID", sessionEnded: "Your session expired. Sign in again.",
    courses: "Courses", allCourses: "All courses", home: "Projects", overview: "Your courses and projects", overviewLead: "Only courses and projects you can access are shown.",
    create: "Create project", createFrom: "Start a project", noCreate: "No eligible courses. Ask your instructor to confirm your project creation access.",
    noTeacherCreate: "Eligible students create projects.", filter: "Filter by course", loading: "Loading courses and projects…", loadingDetail: "Loading project…",
    emptyCourses: "This account doesn't have access to any courses yet.", emptyProjects: "No accessible projects in this view yet.", unavailable: "Course information unavailable",
    projects: "Projects", stage: "Project stage", currentStage: "Current stage", scope: "Current scope", role: "Role", need: "Initial requirements",
    noRole: "Project role not shown", open: "Open project", back: "Back to projects", notFound: "Project not found or you don't have access.", unknownStage: "Unknown stage",
    createLead: "A new project starts in requirements. Its creator becomes the project lead.", pickCourse: "Select a course", projectTitle: "Project name", initialRequirement: "Initial requirements (optional)", requirementHelp: "Describe the problem and expected outcome. Don't include passwords or private information.",
    required: "Complete the required fields below.", invalidTitle: "Enter a project name.", invalidNeed: "Initial requirements must be 12,000 characters or less.", invalidCourse: "Choose a course where you can create a project.", saving: "Creating project…", created: "Project created.",
    locked: "Requirements locked", unlocked: "Requirements not locked", noNeed: "No initial requirements yet.",
    teacher: "Instructor", admin: "Administrator", student: "Student", leader: "Project lead", member: "Project member",
    requirement: "Requirements", planning: "Architecture & planning", development: "Development", review: "Project acceptance", archive: "Archived",
    network: "Can't connect to the service. Check your connection and try again.", invalidResponse: "The service returned unreadable data. Try again shortly.", denied: "You don't have permission to do this.", formError: "Check the submitted values and try again.", conflict: "The request conflicted with an earlier one. Check the project list before re-submitting.",
    tooManyDrafts: "Too many creation requests are unresolved. Check the project list before ending this session.", checkAfterRefresh: "Retrying the same contents on this page keeps the original request key. After refreshing or signing in again, check the project list before retrying.",
    credentials: "The username or password is incorrect.", generic: "The action didn't complete. Try again shortly."
  }
} as const;
export type Locale = keyof typeof translations;
export type MessageKey = keyof typeof translations["zh-CN"];
