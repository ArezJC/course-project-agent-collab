# DEV-010 后端

需要 Python 3.12、MySQL 8.4，以及已单独创建的 utf8mb4 数据库。仅实现身份、可见课程与项目、立项、项目角色、初始审计与幂等。配置测试、离线迁移与真实数据库验证分别见[验收记录](../docs/development/acceptance.md)。当前不面向公网部署。

## 依赖管理

在 backend 目录维护 `requirements.txt` 和 `requirements-test.txt` 中的直接依赖。仅在变更依赖时执行下列命令，先生成运行锁，再约束测试环境使用同一组运行依赖。核对版本变化并提交两份锁。镜像只安装运行锁。

~~~sh
uv pip compile requirements.txt --python-version 3.12 --universal --generate-hashes --no-header --output-file requirements.lock
uv pip compile requirements-test.txt --constraint requirements.lock --python-version 3.12 --universal --generate-hashes --no-header --output-file requirements-test.lock
~~~

## 安装与启动

Windows 本机使用 WSL Podman 时，直接按[本机开发手册](../docs/development/podman-wsl.md)操作。下列步骤仅用于单独管理后端和独立数据库的情况。

从 backend 目录执行以下步骤。生成新的随机会话密钥、独立数据库用户和本地演示密码；不要将它们提交或发送。环境变量 APP_ORIGIN 须与浏览器地址完全一致，末尾不加斜杠。若使用仓库的 Compose，优先按[根 README](../README.md)和[多工作树说明](../docs/development/local-development.md)的命令运行。每套本地实例用自己端口的 `APP_ORIGIN`；演示/测试会话名按端口区分，生产 Cookie 名与安全约束不变。

1. Python 虚拟环境执行 `python -m pip install --require-hashes -r requirements.lock`。
2. 设置 `DATABASE_URL=mysql+pymysql://USER:ENCODED_PASSWORD@HOST:3306/course_project_demo?charset=utf8mb4`；设置 `APP_ORIGIN=http://127.0.0.1:8080`、`APP_ENV=local_demo`、`APP_SESSION_SECRET` 为至少 32 字节随机量。数据库名字须以 _demo 结尾。
3. 先用 `python -m alembic upgrade head --sql` 预览初始建表语句。核对连接目标和权限后，在独立空演示库执行 `python -m alembic upgrade head`。应用与迁移均按 `APP_ENV` 校验库名后缀，未指定时按生产环境检查。库名只能放在 URL 路径，不能用查询参数 `db` 或 `database` 覆写。后缀不证明数据库归属。MySQL DDL 不保证整个版本原子提交，迁移失败时核查已创建对象与错误，不盲目重跑或删除非演示数据。
4. 设 `DEMO_PASSWORD`（12–512 字符），运行 `python -m app.seed_demo`，只允许独立空演示库。无需也没有 HTTP 演示切换口；用样例账号正常登录：demo_admin、demo_teacher、demo_teacher_b、demo_leader、demo_member、demo_outside。
5. `python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000`。通过同源代理接入（本例浏览器入口 8080）。生产模式要求 HTTPS 源与安全 Cookie，拒绝 _demo/_test 数据库，禁止种入演示数据；公网发布前需补充入口 TLS、请求体限制、登录节流、会话周期清理、凭据首建和安全复审。

账号的全局角色与项目角色分开。会话 Cookie 不暴露给 JS；客户端从 login/me 取 CSRF token，写动作附 X-CSRF-Token，所有 POST 须有精确的 Origin。项目 POST 使用 Idempotency-Key，当前权限在读取回执前复核。密码、凭据、令牌和原始请求正文不写日志。首批审计只写 PROJECT_CREATED，课程/项目配对由服务从当前授权项目产生，后续引入其他审计类型时再补相应复合约束。首批项目初始阶段 REQUIREMENT；不在此批推进后续阶段。

## 验收证据

通过 `python -m pip install --require-hashes -r requirements-test.lock` 安装测试依赖。无数据库时运行 `python -m pytest -q tests/test_config.py tests/test_migration.py`，只检查配置与离线 SQL 生成。

集成测试需要独立、空、名称以 `_test` 收尾的 MySQL 数据库。**迁移前**设置 `APP_ENV=test`、该库的 `DATABASE_URL`、测试 `APP_SESSION_SECRET` 与 `APP_ORIGIN`（例如 `http://127.0.0.1:8080`），再执行 `python -m alembic upgrade head` 和 `python -m pytest -q -rs`。测试自行写入虚构数据，勿先运行演示种子，重复执行前另建空库。可将测试 APP_ORIGIN 配为 https://127.0.0.1:8080 单独检查安全 Cookie。TestClient 不等于浏览器端到端验收。

- TC-01 子集：登录/注销、Cookie/CSRF、未注册演示路由、角色不由请求体决定、跨课和同课他组、组内身份、教师/管理员边界。
- TC-12.A：有资格学生立项成为组长，提示无效资格；未覆盖 TC-12.B 及仓库回调。
- TC-16 立项子集：同键重放/异请求冲突、两个独立会话并发重放、课程资格或组长权限撤销、注入审计写失败后的原子回滚；注入不是实际数据库故障，不宣称门禁/提交的 TC-16 全通过。
- 非本批：课程及成员维护、技能工时、任务/WBS、真实 AI、审查、GitHub 写入、Compose 新机复现与恢复验收。业务库没有 SQLite 替代。
