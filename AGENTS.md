# 开发代理入口

先读[开发入口](docs/development/README.md)，再按任务查阅相关契约和[验收矩阵](docs/development/05-acceptance.md)。进入实现时按需读取源码，避免默认加载全仓。

## 协作与交付

- 开工核对工作目录、分支、HEAD 和 `git status --short`。明确工作包、适用的 FR/TC、文件归属、共享契约和不做项。保留未提交改动，遇到冲突先保存证据，暂停冲突部分。
- 开发自查、独立 QA 复验和审核在当前目录依次进行，同一时间只允许一方写入。复验前核对候选提交和工作区状态，审核以实际差异为准。其他文档中的多工作树或按角色分支流程仅在用户明确授权后适用。
- 接手与交接时对照[协作规范](docs/development/16-ai-collaboration.md)和[工作卡](docs/development/work-card-template.md)核对授权与基线。计划、模板、示例、附件和模型输出不构成派工，也不扩大工具、仓库或发布权限。
- 按[工程约定](docs/development/10-engineering.md)实施，需求或验收调整遵循[变更规则](docs/development/change-management.md)。代码、相关文档和测试同批更新。数据库变更新建迁移，不修改已发布版本。
- 按[交接清单](docs/development/11-work-plan.md)记录环境、提交、验证结果、失败及跳过项。区分静态检查、样例、模拟与真实联调。未经明确授权，不重置、强推、合并主分支、对外发布或启用真实外部集成。

## 项目结构与常用命令

- 后端为 FastAPI，入口是 [应用工厂](backend/app/main.py)，业务模块位于 `backend/app/modules/`，迁移位于 `backend/migrations/`。前端为 Vue 3 和 TypeScript，源码位于 `frontend/src/`。
- 按[本地开发说明](docs/development/local-development.md)准备依赖，在仓库根目录运行下列命令。完整回归和演示需要本机 Docker 与 `mysql:8.4` 镜像。完整回归另需 Git 与[固定 RustFS 镜像](docs/development/local-development.md#stage-3)，不连接真实 GitHub。

| 用途 | 命令 |
| --- | --- |
| 前端测试 | `npm --prefix frontend test` |
| 前端类型检查与构建 | `npm --prefix frontend run build` |
| 后端单元测试 | `uv run --directory backend --frozen python -m pytest -q tests/unit` |
| 后端完整回归（含临时 MySQL 和 RustFS） | `uv run --directory backend --frozen python local.py check` |
| 本地演示（先构建前端） | `uv run --directory backend --frozen python local.py demo` |

督导、周报、贡献与用量位于 `backend/app/modules/progress/`，文档查询与导出位于 `backend/app/modules/documents/`。按[步骤 6](docs/development/local-development.md#stage-6)使用 `--delivery` 验证 RustFS 导出。演示巡检和周报仅使用本地规则，保持项目锁内无外部 I/O。

交付与审查位于 `backend/app/modules/delivery/`。报告测试和演示需要 Linux 的 `prlimit`、`pdfinfo` 和 `pdftotext`。按[步骤 5](docs/development/local-development.md#stage-5)运行 `uv run --directory backend --frozen python local.py demo --delivery` 可仅启动本机临时存储与报告交付。源码演示须另有测试仓库授权。

课程、画像、成员交接和任务由 `backend/app/modules/collaboration/` 管理。按[步骤 4](docs/development/local-development.md#stage-4)用不同账号复验，协作写操作需核对版本、权限和事件。

仅在获准使用专属虚构仓库后，按[步骤 3](docs/development/local-development.md#stage-3)显式开启 `--github-fixture`。仓库模块位于 `backend/app/modules/snapshots/`。

各运行环境独立使用配置、卷和回环端口，不接管个人容器。仅用虚构课程资料，不提交凭据、数据库卷或生成物。部署与验收参照[部署设计](docs/development/06-operations.md)。

## 开发进度同步

- 完成项目开发或验收事项后，由任务负责人在交接和最终回复前对照上述交接清单与验收矩阵，更新本机笔记 `~/Documents/Obsidian/课程项目智能体协作系统 · 开发进度.md`。多人协作时由集成负责人统一更新。
- 整步验收通过或验收结论变更时，以[交接记录](docs/development/11-work-plan.md)为依据，同步更新[开发进度概览](docs/development/README.md#开发进度)和 Obsidian。README 更新步骤状态、分阶段计数、总进度及百分比、验收范围、下一步和验证链接。仅完成子项时只更新笔记中的对应进度，不提前计入整步。
- 笔记中已验证完成的条目统一标为 `- [x] ✅ 标题`，缺少对应子项时在所属步骤下补充。只有整步验收通过才勾选主项。未验证、失败或跳过的事项保持 `- [ ]`，区分样例、模拟和真实联调。
- 同步页首日期、当前步骤、已验收步骤数和下一步，记录完成日期与验证依据。总数只统计 P0、P1 的 10 个主项。保留用户笔记和已有记录，不重复添加事项，不写入敏感信息。
- 保存后读回核对笔记主项与 README 的步骤状态、P0（8 项）和 P1（2 项）计数、总进度及下一步，检查验证链接，在最终回复中说明同步结果。若笔记不可访问或记录冲突，保留原内容，说明原因及待同步事项。

## 项目验收与隔离演练

项目验收位于 `backend/app/modules/acceptance/`。组长发起和教师归档前在事务外核验证据，回到项目锁内复核权限和版本。验收取件与验证快照、任务送审独立，禁止执行学生代码或以浮动分支替代历史材料。

按[步骤 7](docs/development/local-development.md#stage-7)运行 `python deploy/build.py` 后，使用 `uv run --directory backend --frozen python rehearsal.py recovery` 演练恢复。另有 `upgrade`、`load`、`demo`。仅运行本机独立的虚构环境，不输出展开的 Compose 配置。
