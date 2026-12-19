# 33 全局设计复审与开工条件

**结论**。首批 [DEV-020a](./11-work-plan.md) 已有可逐步复核的输入、输出、事务边界和拒绝路径。获准后可用虚构数据着手固定样例。它不涵盖协作复核、WBS、真实模型与整套部署。本次只修订目标设计、测试规约和离线样例。未启动业务开发。

评审基线 `cf17cd68e433509c7f0c29935749633e1a619c8c`。两名独立评审分别走查业务流程和智能体与模型治理。修订方对照现有 [FR 和 NFR](./01-srs.md)、[验收矩阵](./05-acceptance.md#traceability)、开发协作和部署证据，合并重复发现。沿用 H1.1 + CR-002 + CR-003。以下编号只用于本次追踪。

## 从操作到验收

| 风险 | 本次修订及验收依据 |
| --- | --- |
| 1. 采纳响应丢失后，阶段版本不能说明冻结哪版 | [03](./03-contracts.md#dev-020a)、[04](./04-data-model.md)、[13](./13-physical-model.md)、[14](./14-api-guide.md) 明确唯一采纳、冻结正文与版本同源。按[三轮样例](./contracts/dev020a-examples.v1.json)应读到阶段 2、草案 3。FR-07，TC-04、16、20 |
| 2. 自由文本不能可靠判定报告缺章、源码缺件 | [15](./15-agents.md)、[18](./18-algorithms.md) 与[角色结构](./contracts/agent-output.v1.schema.json)固化交付规则。FR-08、10，TC-05、07、08、24 |
| 3. 强制撤权与未完成责任冲突 | [12](./12-domain.md#continuity) 区分停用、紧急失权、恢复和永久离开。FR-01、02、12，TC-01、06、14 |
| 4. 重新排序可把原负责人代号指向他人 | [14](./14-api-guide.md)、[17](./17-pages.md) 按原规划快照选人，变化后停止确认。FR-02、08，TC-05、24 |
| 5. 多任务同一验收项可能重复计数，或只交一份就报完成 | [18](./18-algorithms.md) 固定全部必要映射，按当前证据计算并由项目详情供 U10 读取。FR-10、12，TC-08、14、15 |
| 6. 跨阶段或新开运行后无法定位旧分歧 | [14](./14-api-guide.md) 提供按角色和项目隔离的历史索引，重查当前权限。FR-18，TC-23、25 |
| 7. 引用齐全仍可能只复核组内部分条目 | [23](./23-messages.md) 至 [25](./25-negotiation.md) 将逐项同意与整版快照比对。FR-17～19，TC-24、25 |
| 8. 输入、输出超界可能被总额掩盖 | [29](./29-token-governance.md)、[31](./31-provider-integration.md)、[32](./32-cost-evaluation.md) 分开判超、核账与隔离。FR-20，TC-31、33 |
| 9. 正式审查向需求角色咨询时缺选档和计费依据 | [30](./30-model-routing.md) 固定释义步骤档位、证据和失败去向。FR-21、22，TC-29、35 |

[11](./11-work-plan.md) 另将演示会话、外呼前检查、适配和真实对照分开排期。[16](./16-ai-collaboration.md) 要求未发布草稿也核对提交。[19](./19-verification-ops.md) 加入恢复后核账。

## 仍缺的证据与决定

| 何时需要 | 未完成项和影响 | 负责人及通过依据 |
| --- | --- | --- |
| 首批并行开发前 | 本地评审分支与 GitHub 主线尚未同步，其他设备不能假定拥有该版。首批未派工 | 集成按 [16](./16-ai-collaboration.md) 固定同一提交和工作卡、写入人、隔离工作树与迁移顺序。发布或推送另获授权 |
| 真实班级使用前 | [CR-001](./07-baseline-review.md#cr-001) 的管理员与学校交付要求、七表口径待确认。现有 8 张应用表，目标 17 张。[CR-004](./00-decisions.md#cr-004) 尚无永久离组接管授权 | 需求与课程负责人核对学校原始要求，明确是否接受受阻风险或批准接管流程。不可自行扩大权限 |
| 真实 API 调用前 | 数据外发、供应商、计价、上限和预算均未获实测认可，示例金额不是预算承诺 | 课程、项目和部署负责人按 [29–32](./29-token-governance.md) 逐家确认许可，验证并发预留、停止、核账和回退，再受控实测 |
| 完整交付前 | 真实浏览器、双实例隔离、Compose 全栈、升级和备份还原、性能、外部回调、业务独立 QA 尚无完整证据 | 对应阶段按 [05](./05-acceptance.md) 与 [19](./19-verification-ops.md) 分别留证。外部集成另需授权 |

## Verification

**现有 DEV-010 自查**。业务源码与评审基线一致。使用独立虚构测试数据、WSL 2 Arch 的非 root Podman 与本机 MySQL 8.4 镜像，摘要同[上次本机记录](./acceptance.md)。未使用个人库。临时测试和 smoke 容器退出后未发现残留的 cpac 容器。

| 操作 | 本轮结果 |
| --- | --- |
| `uv pip check --python backend/.venv/Scripts/python.exe` | Python 3.12.14，29 包依赖兼容 |
| `node scripts/podman.mjs test` | 临时空库迁移，pytest 29 通过、0 跳过，1 条 Starlette TestClient 与 AnyIO 弃用警告 |
| `node scripts/podman.mjs smoke` | 退出 0，Vite → FastAPI → 临时 MySQL 的 HTTP 链路。未验证浏览器和 Nginx |
| `node --test scripts/tests/*.test.mjs frontend/tests/*.test.mjs` | Node 24.24.0，15 项通过 |
| `npm.cmd --prefix frontend run typecheck` | 未初始化配置的终端找不到 npm.cmd，切换至已加载 fnm 的 PowerShell，Node 24.16.0、npm 11.13.0，退出 0 |

静态设计核验与上述实现自查分别记录。离线输入、预期和判定方法见 [19](./19-verification-ops.md)，样例通过不代表服务已实现。
