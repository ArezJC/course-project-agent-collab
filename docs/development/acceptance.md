# DEV-010 验收记录

> 本页是 DEV-010 的实现范围或验证证据，不是目标规范。现行目标见 [规划基线](./05-acceptance.md)。

## 2026-12-19 开发自查

核对起点 `5d90d64af15b2cb8b951313bdeafa349c7dedfb6`，前端锁文件与构建 `422374511412180edbb7d3c2299ea5c9c632971a`，后端迁移校验 `4c09543d43f190de315219356609d4bb42845b2a`。环境为 Windows 10.0.26100、Node.js 24.16.0、npm 11.13.0、Python 3.12.14。结果仅覆盖下列命令，独立 QA 尚未复验。

| 目录 | 命令 | 结果与边界 |
| --- | --- | --- |
| 根目录 | `node --test scripts/tests/*.test.mjs frontend/tests/*.test.mjs` | 退出 0，11 项通过。含本地配置、回环传输、模拟客户端响应和幂等键逻辑。未连接业务服务。 |
| frontend | `npm ci --no-audit --no-fund --prefer-offline` 后执行 `npm run build` | 均退出 0，vue-tsc 类型检查及 Vite 生产构建成功。未构建 Linux 镜像。 |
| backend | 隔离环境安装 `requirements-test.txt`，`APP_ENV=local_demo` 下运行 `python -m pytest -q -rs` | 退出 0，15 项配置和 9 项 Alembic 离线测试通过，5 项 MySQL 用例跳过。Starlette TestClient 触发 1 条 AnyIO 弃用警告。未执行数据库 DDL。 |

本机未找到 Docker CLI 或 MySQL 服务端，没有配置专用测试库。Compose、MySQL、经代理的业务 HTTP、真实浏览器、双实例并启及恢复未验证。未启用外部模型、仓库回调或自动合并。

## DEV-010 功能证据

| 追踪 | 当前证据 |
| --- | --- |
| FR-01 / TC-01：会话、范围、独立角色 | 源码走查；已写 MySQL 与本地 Web/HTTP 用例，未在真实环境运行。 |
| FR-05 / TC-12.A：立项并成为组长 | 源码走查；已写数据库检查与 localhost HTTP 用例，未实跑。仓库绑定/回调不在本阶段。 |
| FR-14：立项审计 | 写入纳入立项事务；独立 MySQL 断言未实跑。 |
| TC-16：重复请求与回执 | 前端纯逻辑、模拟 HTTP 局部回归通过。真实并发、撤权和事务回滚未实跑。 |

## 如何复验

按[根 README](../../README.md)用虚构账号与本地库启动，记录版本、环境、命令、退出码和简短结果。先验证 Compose 配置、健康、迁移及种子，再运行随附的本机 HTTP 检查。浏览器走一遍登录、按角色查看项目、立项并打开详情、切换主题与语言；真实 MySQL 测试在独立 `_test` 数据库运行。不要将生成的凭据或测试 Cookie 放进日志。

| 独立复验项目 | 所需证据 | 当前状态 |
| --- | --- | --- |
| [空库与保卷启动](./06-operations.md#deployment) | 实例名、端口、镜像版本、迁移号、前后相同项目 ID 和成员关系 | 未执行 |
| [MySQL 集成](../../backend/README.md) | 专用空库迁移、5 项均实际运行、审计与回执断言结果 | 跳过 |
| HTTP 和浏览器 | smoke 退出码，六账号可见范围，立项详情，主题语言和退出行为 | 未执行 |

## 开发环境隔离验收

按[两个工作树的开发流程](./local-development.md)实际并启 8081 和 8082，核对独立 Compose 项目、卷和课程数据。同一浏览器分别登录，退出或停掉某一套，另一套不失去会话且 API 正常。验证每套 smoke 只访问本套回环端口，数据库/API 无额外宿主映射。不得在证据中保留 Cookie 值或其他凭据。
