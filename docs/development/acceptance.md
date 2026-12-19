# DEV-010 验收记录

> 本页是 DEV-010 的实现范围或验证证据，不是目标规范。现行目标见 [规划基线](./05-acceptance.md)。

新一轮自查见 [33 全局复审](./33-global-review.md#verification)。以下按原日期保留。

## 2026-12-19 本机集成复验

Windows 10.0.26100、Node.js 24.16.0、Python 3.12.14，WSL 2 Arch、非 root Podman 6.2.0、MySQL 8.4.9。镜像 `docker.io/library/mysql:8.4`，本机摘要 `sha256:8096dd88a82dad3741f292e282d36b577097926735aeee8960c9b8c759453bc9`。运行和测试锁见 `016e1f49a5b213773f45e30b253d5544834c0d4f`，启动工具见 `884fc421876eae2085e6e3611ce788e5a566122d`。以下为开发自查，复现步骤见 [Podman 手册](./podman-wsl.md)。

| 操作 | 实测与限制 |
| --- | --- |
| 两套独立虚拟环境按锁安装，执行 `uv pip check` | 运行 21 包、测试 29 包均通过哈希安装与依赖兼容检查。未构建 Linux 应用镜像。 |
| `node scripts/podman.mjs test` | 在独立空库运行 Alembic 至 `0001_dev010`。pytest 29 项通过，0 跳过，1 条 TestClient 与 AnyIO 的弃用警告。含此前跳过的 5 项真实 MySQL 用例。 |
| `node scripts/podman.mjs smoke` | 退出 0。Vite 18180 → Uvicorn 18179 → WSL Podman 临时 MySQL，登录、权限、并发立项、冲突与注销通过。未使用 Nginx。 |
| 先 seed 退出，再以 dev 重新挂载同卷 | 18182 访问 Vite 首页，真实 HTTP 登录后读到组长账号可见的两个示例项目，注销 204。程序触发退出处理后容器已停止。仅验证种子持久化，不代表备份还原或待决门禁恢复通过。 |
| `node --test scripts/tests/*.test.mjs frontend/tests/*.test.mjs` | 15 项通过，包括启动参数、占用端口拒绝、需求矩阵和客户端逻辑。 |

原有个人 MySQL 容器维持停止。WSL 镜像网络初始化失败，Windows 直接访问 WSL 回环端口的探测未通过。本次使用本地镜像和标准流转发，未更改系统网络。真实浏览器、独立 QA、Compose 全链路、双实例、模型与仓库回调尚未验收。

## 2026-12-19 早期离线自查

核对起点 `5d90d64af15b2cb8b951313bdeafa349c7dedfb6`，前端锁文件与构建 `422374511412180edbb7d3c2299ea5c9c632971a`，后端迁移校验 `4c09543d43f190de315219356609d4bb42845b2a`。环境为 Windows 10.0.26100、Node.js 24.16.0、npm 11.13.0、Python 3.12.14。结果仅覆盖下列命令，独立 QA 尚未复验。

| 目录 | 命令 | 结果与边界 |
| --- | --- | --- |
| 根目录 | `node --test scripts/tests/*.test.mjs frontend/tests/*.test.mjs` | 退出 0，11 项通过。含本地配置、回环传输、模拟客户端响应和幂等键逻辑。未连接业务服务。 |
| frontend | `npm ci --no-audit --no-fund --prefer-offline` 后执行 `npm run build` | 均退出 0，vue-tsc 类型检查及 Vite 生产构建成功。未构建 Linux 镜像。 |
| backend | 隔离环境安装 `requirements-test.txt`，`APP_ENV=local_demo` 下运行 `python -m pytest -q -rs` | 退出 0，15 项配置和 9 项 Alembic 离线测试通过，5 项 MySQL 用例跳过。Starlette TestClient 触发 1 条 AnyIO 弃用警告。未执行数据库 DDL。 |

首次仅检查 Windows 原生环境，未发现 Docker CLI 或原生 MySQL 服务端。后续已确认 WSL 中的 MySQL，数据库与业务 HTTP 结果以上方复验为准。

## DEV-010 功能证据

| 追踪 | 当前证据 |
| --- | --- |
| FR-01 / TC-01：会话、范围、独立角色 | MySQL 与 HTTP 子项通过。未覆盖未来演示切换、附件、事件流等。 |
| FR-05 / TC-12.A：立项并成为组长 | 真实服务及数据库检查通过，仓库绑定和回调不在本阶段。 |
| FR-14：立项审计 | 真实 MySQL 断言仅一条 PROJECT_CREATED，未覆盖目标双轨时间轴。 |
| TC-16：重复请求与回执 | 双会话并发重放、异内容冲突、撤权、审计写入异常后回滚与重试通过。异常由测试注入，事务在真实库执行。 |

## 如何复验

按[根 README](../../README.md)用虚构账号与本地库启动，记录版本、环境、命令、退出码和简短结果。先验证 Compose 配置、健康、迁移及种子，再运行随附的本机 HTTP 检查。浏览器走一遍登录、按角色查看项目、立项并打开详情、切换主题与语言；真实 MySQL 测试在独立 `_test` 数据库运行。不要将生成的凭据或测试 Cookie 放进日志。

| 独立复验项目 | 所需证据 | 当前状态 |
| --- | --- | --- |
| [空库与保卷启动](./06-operations.md#deployment) | 实例名、端口、镜像版本、迁移号、前后相同项目 ID 和成员关系 | 未执行 |
| [MySQL 集成](../../backend/README.md) | 专用空库迁移、5 项均实际运行、审计与回执断言结果 | 开发自查通过，待独立 QA |
| HTTP 和浏览器 | smoke 退出码，六账号可见范围，立项详情，主题语言和退出行为 | HTTP 自查通过，浏览器未执行 |

## 开发环境隔离验收

按[两个工作树的开发流程](./local-development.md)实际并启 8081 和 8082，核对独立 Compose 项目、卷和课程数据。同一浏览器分别登录，退出或停掉某一套，另一套不失去会话且 API 正常。验证每套 smoke 只访问本套回环端口，数据库/API 无额外宿主映射。不得在证据中保留 Cookie 值或其他凭据。
