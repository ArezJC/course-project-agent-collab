# 课程项目智能体协作台

毕设：《基于角色分工的课程项目智能体协作管理系统》。**DEV-010 阶段源码**覆盖登录、按权限查看课程与项目、具有资格的学生立项并成为组长。只用于隔离的开发和演示，不是已验收版本或可公网部署的服务。

## 在本机启动开发演示

准备支持 Compose v2 的 Docker、Node.js 24，以及可获取基础镜像和依赖的开发网络。仅在你有权使用的电脑操作，用虚构数据，不导入课程真实账号或学生资料。从源码根目录运行：

~~~sh
node scripts/init-local-env.mjs
docker compose --env-file .env.local config --quiet
docker compose --env-file .env.local up --build -d
docker compose --env-file .env.local --profile bootstrap run --rm seed
~~~

打开 `http://127.0.0.1:8080`（使用这一个地址，不改为 `localhost`、公网或局域网地址）。登录账号 `demo_leader`，密码为本机 `.env.local` 的 `DEMO_PASSWORD` 值；其他身份见[本批记录](./docs/development/acceptance.md)。`.env.local` 已忽略，不提交、不复制进截图或日志。此命令不会推 GitHub 或连接模型。

演示流程：登录 `demo_leader` → 选 DEMO-A → 填项目题目与原始需求 → 立项 → 打开本组项目，看「需求分析」初始阶段和「组长」身份。切换到其他演示账号，私有组项目不会因在同一门课而可见。界面语言与主题可独立设置，作品文字不自动翻译。

执行本地 HTTP 验收子集（会在虚构数据库里新增一条示例项目，不清空数据）：

~~~sh
node --env-file=.env.local scripts/smoke-demo.mjs
~~~

如果容器未就绪，先运行 `docker compose --env-file .env.local ps`，再检查 `migrate`、`api` 与 `db` 的本机日志。不要用 `down -v` 排障。结束演示用 `docker compose --env-file .env.local down`，保留数据库卷。只有外层 Web 挂载本机回环地址；数据库和 API 不直接对宿主或公网发布。

## 开发资料

- [DEV-010 架构与接口](./docs/development/architecture.md)
- [验收与未验证项](./docs/development/acceptance.md)
- [需求变更与合并规则](./docs/development/change-management.md)

目前仅有源码和使用虚构响应的前端检查记录；npm 构建、Compose 启动、浏览器、MySQL 事务及正式环境尚未实测。镜像为系列标签，未冻结摘要；前端传递依赖未锁定。阶段源码不能代替部署或验收结果。
