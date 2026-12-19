# DEV-010 架构与接口

> 本页是 DEV-010 的实现范围或验证证据，不是目标规范。现行目标见 [规划基线](./02-architecture.md)。

本阶段只实现身份与立项：FR-01 的会话及对象范围子项、FR-05 的立项子项、FR-14 的立项事件。系统整体设计包含更多角色与智能体，本版本不包含真实模型、LangGraph、需求/规划审批、看板、课程角色配置、仓库回调或公开部署。

- 浏览器：Vue 3、TypeScript、Element Plus；显示真实后端数据和状态。界面默认简体中文，可切换英文和主题。用户输入的项目内容仍保持原文。
- 业务：FastAPI、SQLAlchemy、Alembic。MySQL 8.4 为业务库；本阶段没有 SQLite 备选模式。环境脚本只生成本地虚构演示凭据。
- [Windows 本机开发](./podman-wsl.md)通过 Vite 代理到 Uvicorn，后端经本地通道连接 WSL 内的 Podman MySQL。仅使用回环端口，开发卷和临时库分离。
- [Compose 整栈](./local-development.md)由 `db`、`migrate`、`api`、`web` 组成，`seed` 单独初始化演示库。网页入口只发布到 `127.0.0.1` 的本工作树端口，数据库和 API 不映射到宿主。

## 业务与会话

| 接口 | 本阶段行为 |
| --- | --- |
| POST `/api/auth/login`；GET `/api/auth/me`；POST `/api/auth/logout` | 同源登录、服务器会话、退出使旧会话失效。登录和当前会话返回动作所用的 CSRF 值；认证 Cookie 不暴露给前端脚本。 |
| GET `/api/courses` | 仅返回实际可见的课程和当前立项资格。 |
| GET `/api/projects` / `/api/projects/{id}` | 根据会话角色、任课关系、课程资格和项目成员关系返回列表或项目。非授权项目不返回内容。 |
| POST `/api/projects` | 有权限的学生立项，成为组长并进入需求分析；项目、组长、审计和回执同事务写入。请求含 CSRF 和幂等键。 |
| GET `/health/ready` | 检查部分数据库表可访问；与产品功能验收无关。 |

幂等校验先核对当前资格，读历史结果时再检查当前组长身份；不会从请求字段决定操作者，不会用旧回执恢复权限。详情、部署边界和测试分别见 [后端说明](../../backend/README.md) 与 [验收记录](./acceptance.md)。
