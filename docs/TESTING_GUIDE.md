# 测试与代码审查指南

测试的目标不是只把绿灯跑出来，而是证明关键边界不会被后续改动悄悄绕开：成员隔离、来源约束、人工确认、schema 契约与医疗安全。

## 唯一评测数据源

单元测试可以继续使用小型 fixture 验证代码分支，但任何要发布、比较、优化或写入简历的 Agent/RAG 指标，只能读取：

`output/benchmarks/evaluation_dataset/internet-hospital-agent-eval-v1/`

先生成或刷新统一数据集：

```powershell
$env:PYTHONPATH=(Resolve-Path '.').Path + ';' + (Resolve-Path 'backend').Path
.\.venv\Scripts\python.exe scripts\build_unified_evaluation_dataset.py
```

历史 300/1,200 Agent 数据、125/500 RAG 数据和 32 个工具参数 Case 已迁入统一目录；当前 Agent 活动视图为 fast-400（100/400，240/80/80）。旧 fixture 和完整 1,200 留档只作迁移、回溯和兼容回归；新指标缺少标签时，只能扩充统一数据集、记录 `label_provenance` 并更新 manifest/hash，不得另建新的版本化平行评测集。`output/` 已被 Git 忽略，统一数据和运行产物不得上传 GitHub。

## 测试分层

| 层级 | 目录或模块 | 重点 |
| --- | --- | --- |
| 模型 | `test_models.py` | 表、关系、禁用字段、seed 可重复性。 |
| 契约 | `test_agent_contract_schemas.py` | Pydantic 字段、枚举、extra forbid、memory 门槛。 |
| 上下文 | `test_context_manager.py` | 角色视图、成员隔离、压缩和 reset。 |
| 工具 | `test_tool_registry.py`、`test_mock_tools.py`、`test_db_backed_tools.py` | 权限、schema、evidence、只读和失败 fallback。 |
| 草稿写入 | `test_confirmation_draft_tool.py` | 确认门禁、幂等、事务回滚、只写本地 draft。 |
| 草稿 API 状态机 | `test_confirmation_draft_api.py` | 显式确认、四类草稿、成员隔离、幂等确认/拒绝、非法终态转换和 OpenAPI。 |
| Harness | `test_deterministic_evaluator.py`、`test_harness_runner.py`、`test_harness_runtime.py` | 固定用例回放、评估规则和汇总报告。 |
| RAG | `test_hybrid_rag.py` | 固定安全/SOP 召回、来源版本、向量回填、去重和失败降级。 |
| Model Gateway | `test_model_gateway.py` | deterministic 基线、HTTP adapter、schema、安全、超时和 fallback trace。 |
| 4D-B3 真实模型评测 | `test_real_llm_benchmark.py` | live 开关、usage/cost/p95 聚合、草稿快照、pass/fail 规范化、pending 阻断、证据防篡改和 final manifest。 |
| LangGraph 工作流 | `test_langgraph_workflow.py` | 四场景路由、确认不可绕过、安全拦截、成员隔离、来源保留、reset/eval 与模型失败。 |
| Agent Runtime API | `test_agent_runtime_api.py` | 真实 DB tools、run/tool-call 持久化、冻结回放、幂等、续跑、隔离、安全与失败审计。 |
| 4B 任务七安全确认 | `test_safety_confirmation.py`、`test_business_task_api.py` | Request/Action/Final Output 三层门禁、自动 DRAFT、状态迁移、重复确认、作用域/版本/幂等冲突和本地执行边界。 |
| 4B 任务八分层状态 | `test_business_task_api.py`、`test_task_checkpoint_cache.py`、`test_migration_chain.py` | PostgreSQL checkpoint、Redis 命中/失效/不可用回源、两次独立 run、parent run、确认版本和确认后偏好写入。 |
| API | `test_health.py`、`test_read_api.py`、`test_confirmation_draft_api.py` | 健康检查、只读资源和本地草稿状态机。 |
| 3A 前端 | `frontend/lib/api/client.test.ts`、`app/medicine-box/page.test.tsx`、Next production build | URL 编码、成员响应隔离、切换时清理旧数据、loading/empty/error、TypeScript 契约和全部页面编译。 |
| 3B Agent UI | `app/agent/page.test.tsx`、`components/RunTraceDetails.test.tsx`、API client 测试 | 首次未确认、显式续跑、高风险无按钮、成员切换清理、冻结产物隔离、错误/fallback 与评估字段。 |
| UX-06 报告详情 | `app/reports/page.test.tsx`、`app/reports/[reportId]/page.test.tsx`、`frontend/lib/api/client.test.ts`、`backend/tests/test_read_api.py` | 报告列表/详情 DTO、指标来源引用、状态和安全提示、跨成员隔离、详情路由构建。 |
| 4C-3 浏览器 E2E | `frontend/e2e/*.spec.ts`、Playwright + Docker Compose | 真实浏览器 HTTP 链路、续方/提醒/复诊材料、高风险拦截、成员切换、API 失败和确认门禁。 |

## 运行命令

```powershell
$env:PYTHONPYCACHEPREFIX=(Resolve-Path 'output').Path + '\pycache-test'
$env:PYTHONPATH=(Resolve-Path 'backend').Path
.\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider --basetemp=output\pytest-all
.\.venv\Scripts\python.exe -m compileall backend\app backend\tests
```

显式使用项目 `.venv`，避免系统 Conda/Python 缺少 `pgvector` 等项目依赖。`PYTHONPYCACHEPREFIX` 和新的 `output` basetemp 用于绕开 Windows 旧 `__pycache__`/Temp ACL 问题。只验证某个改动时，先跑对应测试文件；准备提交前再跑完整套件。Harness 的 fixture 位于 `backend/tests/fixtures/`，它们是 deterministic 演示输入，不是临床数据或线上评估数据。

5A 报告解析、直接结构化读取、最终回答质量门与 Checkpoint 回归：

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
$env:PYTHONDONTWRITEBYTECODE='1'
.\.venv\Scripts\python.exe -B -m pytest backend\tests\test_document_parser_service.py backend\tests\test_final_answer_quality_gate.py backend\tests\test_read_api.py backend\tests\test_business_task_api.py::test_task8_checkpoint_is_authoritative_for_continuation_and_tracks_versions backend\tests\test_task_checkpoint_cache.py -q -p no:cacheprovider
```

这组用例验证文本/PDF/图像独立路径与表格草稿、同成员上传/显式确认/幂等历史、质量门单次无 Tool 修复上限，以及 Redis miss 时 PostgreSQL Checkpoint 回源。它不代表 OCR、真实 PDF 复杂版式或生产性能压测通过。

生成当前固定用例指标：

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
python -m pytest backend\tests\test_harness_runner.py backend\tests\test_deterministic_evaluator.py -q -p no:cacheprovider --basetemp=var\pytest
python -m app.agent.harness_runner
```

第二条命令会按固定 fixtures 重算 `docs/agent_eval_report.example.md`。历史编排消融和本地观测见 [项目执行历史](EXECUTION_HISTORY.md)。不要把 fixture 中的 `latency_ms` 当成真实 wall-clock benchmark，也不要把 confirmation presence 当成人工采纳率。

任务七安全确认回归：

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
python -m pytest backend\tests\test_safety_confirmation.py backend\tests\test_business_task_api.py -q -p no:cacheprovider --basetemp=var\pytest\4b-task7
```

这组测试应证明：危险请求不会进入业务工具；本地 DRAFT 不需要预先确认；没有显式确认不能进入 `CONFIRMED/EXECUTED`；同一 scope 的重复执行只 replay；成员、版本、请求指纹和幂等冲突都会阻断；危险 Model Gateway 候选不能成为用户答案。

任务八分层状态回归：

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
python -m pytest backend\tests\test_business_task_api.py backend\tests\test_task_checkpoint_cache.py backend\tests\test_migration_chain.py -q -p no:cacheprovider --basetemp=var\pytest\4b-task8
```

这组测试应证明：首次 run 写入版本化 PostgreSQL checkpoint；Redis miss/过期/异常会回源且不恢复 scratchpad；确认 run 使用同 task 的新 run 和 `parent_run_id`；陈旧 checkpoint/confirmation version 返回冲突；未完成人工确认或 source version 不匹配时不能写偏好。当前测试仍使用 deterministic provider，不代表 Redis/PostgreSQL 的真实 wall-clock 压测。

前端验证：

```powershell
Set-Location frontend
npm test
npm run typecheck
npm run build
```

组件测试使用 jsdom 和 mock HTTP，只证明 React 状态与渲染规则。自动测试之外还要做真实联调：启动 migration、seed、后端和前端，依次切换本人、父亲、母亲，核对 Network 请求和响应中的 `member_id`。知识 API 未合入时不能用 mock 页面冒充真实联调通过。

UX-06 增量验证：前端 `npm run test` 为 9 个测试文件、34 个测试通过，`npm run typecheck` 和 `npm run build` 通过；后端 `test_read_api.py` 为 6 个测试通过，后端全量回归为 361 个测试通过。报告详情测试还验证指标/章节引用的来源必须存在，成员切换时旧详情不会继续展示。

4C-3 浏览器 E2E：

```powershell
Set-Location E:\project_code\hospital
docker compose up -d --build --wait --wait-timeout 300
Set-Location frontend
$env:E2E_BROWSER_CHANNEL='msedge'
npm run test:e2e
```

当前本机结果为 7 条通过。该结果证明固定 deterministic Docker 演示链路可重复，不代表真实 LLM 质量、临床安全或生产 SLO。API 失败场景使用 Playwright route 模拟 HTTP 503，专门验证前端错误映射，不冒充真实 Provider 故障率。

5A-9 真实 LLM Agent 评测默认使用 fast-400：先执行 3 条冒烟，再按 development/validation/holdout 使用 40 条可恢复批次运行。不同 Query 默认以 4 路受控并发执行，每条仍有独立 PostgreSQL 事务和稳定的冻结顺序；最后合并固定分片：

```powershell
$env:PYTHONPATH='E:\project_code\hospital\backend'
.\.venv\Scripts\python.exe scripts\run_4d_b3_real_llm.py --live --identity-map output\benchmarks\evaluation_runs\unified_agent_identity_map.local.json --split development --max-cases 3 --concurrency 4 --output-dir output\benchmarks\4d-b3-real-llm-fast-400-smoke-20260812
.\.venv\Scripts\python.exe scripts\merge_4d_b3_fast400_reports.py --output-dir output\benchmarks\4d-b3-real-llm-fast-400-final-20260812
```

此前 400 条自动全量结果因 `expected_intent` 标签注入作废，不能作为基线。2026-08-14 已移除运行时标签读取并补充期望/实际意图记录；Docker PostgreSQL 恢复后重新执行同一 fast-400 命令。该正确率是合成业务 Gold 的工程指标，不是临床准确率；不设人工复核门。

4C-4 最终收口：

```powershell
Set-Location E:\project_code\hospital
.\scripts\closeout_4c.ps1
```

该脚本把 Docker migration/seed、固定四场景 Demo、deterministic Harness、A/B/C 消融和浏览器 E2E 串成一个验收命令。它不会把 Harness fixture 放入 backend 镜像，也不会调用真实 LLM；步骤结果写入被 Git 忽略的 `var/closeout/`。本机最终结果为 Demo `4/4`、浏览器 `7/7`、前后端 health `200`。

## 5A-2 / 5A-3 离线 RAGAS 与三视图验证

```powershell
$env:PYTHONPATH='E:\project_code\hospital\backend;E:\project_code\hospital'
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider --basetemp=output\pytest-5a-ragas `
  backend\tests\test_ragas_adapter.py `
  backend\tests\test_frozen_ragas_eval.py `
  backend\tests\test_synthetic_case_harness.py `
  backend\tests\test_rag_synthetic_eval.py `
  backend\tests\test_rag_synthetic_full_eval.py -q
```

该测试覆盖 RAGAS 默认跳过、独立 Judge 结果映射、单项异常隔离、非有限分数转 N/A、冻结结果定向合并、自评配置拒绝，以及冻结 125/500 数据集到 Entry/Retrieval/Answer 三视图的稳定投影。真实全链路运行会在 `output/benchmarks/` 生成三份视图和 `ragas_results.jsonl`；这些测试数据与运行产物均不得提交到 Git。

已有冻结回答时，可只运行独立 Judge：

```powershell
$env:PYTHONPATH='E:\project_code\hospital\backend;E:\project_code\hospital'
.\.venv\Scripts\python.exe -B scripts\run_frozen_ragas_eval.py `
  --source-dir output\benchmarks\rag_synthetic\rag-synthetic-v1-ragas-full-20260810-101500 `
  --output-dir output\benchmarks\rag_synthetic\rag-synthetic-v1-ragas-offline
```

该命令读取冻结 JSONL 和语料 Chunk，只调用独立 Judge 与 RAGAS 自身的指标 Embedding；不会重跑语料向量化、PostgreSQL/pgvector HNSW 检索或目标回答模型。缺失项补跑使用 `--retry-from <ragas_results.jsonl>`。

## 5A-4 Triage 澄清续跑验证

```powershell
$env:PYTHONPATH='E:\project_code\hospital\backend;E:\project_code\hospital'
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider --basetemp=output\pytest-5a4 backend\tests\test_triage_clarification.py backend\tests\test_business_task_api.py -q
```

覆盖首次缺槽位停止、PostgreSQL Checkpoint 冻结、补充症状后的第二次 run、`parent_run_id`、成员隔离和陈旧版本冲突。Redis 只作为短期缓存，失效时由既有 Checkpoint 服务回源 PostgreSQL。

## 代码覆盖率与业务覆盖

运行 Python 分支覆盖率：

```powershell
Set-Location E:\project_code\hospital
$env:PYTHONPATH=(Resolve-Path 'backend').Path
$env:PYTHONPYCACHEPREFIX=(Resolve-Path 'output').Path + '\pycache-coverage'
.\.venv\Scripts\python.exe -m coverage run --branch --source=backend/app -m pytest backend\tests -q -p no:cacheprovider --basetemp=output\pytest-coverage
.\.venv\Scripts\python.exe -m coverage report --skip-covered --show-missing
```

当前本机证据：

| 层级 | 结果 | 解释边界 |
| --- | --- | --- |
| 后端 pytest | 以当前命令输出为准；B2.5 新增评测专项 `18 passed` | 自动化断言通过，不等于临床正确率 |
| branch-aware coverage | 最近一次 `86%`（2026-07-30） | Python 语句与分支覆盖，不等于业务场景覆盖；未与本轮 356 条测试重新联跑 |
| 前端 Vitest | `25 passed` | jsdom 组件和 API client 行为 |
| 浏览器 E2E | `7 passed` | Edge 访问真实 Docker 前后端黄金链 |
| 编排 Harness | 32 case / 96 Trace | deterministic 三策略公平消融 |
| Docker 验收 | baseline `19/19`，Redis 故障 `18/18` | 本地 migration/seed/API/RAG/cache，不是生产 SLO |

覆盖率低于整体水平的区域包括旧兼容 Service、真实 FastEmbed/向量存储异常路径、CLI/Demo 失败分支和生产防御性异常。业务场景还缺少真实 LLM 多次采样、中文错别字/口语/方言、真实语义检索 gold set、外部 Provider 契约漂移、认证渗透、长期负载和备份恢复。32 条 fixture 对 MVP 方法验证足够，但不足以宣称生产或医疗质量；新增用例应来自真实 bad case，而不是机械复制现有 case。

面向简历的下一轮质量、延迟、Token 成本和故障恢复测量，不复用 fixture 中的模拟延迟。当前 260 条 4D-A 数据是五组专项 gold，不是 260 个端到端 WorldState；4D-B2.1 已完成 UnifiedHealthGraph 统一入口，4D-B2.2 已完成有界 DAG 并行和评测专用 `all_history` 基线，4D-B2.3 已完成 FinalClaim/AnswerEnvelope/Trace v2，当前统一活动视图为 fast-400（100 个 WorldState、400 条 Query），完整 300/1200 来源仅留档。下一步是使用 fast-400 进行真实 PostgreSQL/Provider/RAG 和 Docker 统一执行。在真实运行产物和模型 usage 准备完成前，对应字段必须保持 `N/A`。

运行 B2.5 本地 preview：

```powershell
Set-Location E:\project_code\hospital
$env:PYTHONPATH=(Resolve-Path 'backend').Path
.\.venv\Scripts\python.exe scripts\run_unified_agent_eval.py --mode projection --split all --max-cases 400 --output-dir output\benchmarks\evaluation_runs\unified-agent-400-projection
```

该命令读取当前 fast-400 活动视图并输出统一 Agent 报告。它支持 `--concurrency 1-16`，默认 4；projection 仅并发独立的内存 Query 隔离，不访问 PostgreSQL、Provider、RAG 或 LLM；projection 数字不能写进简历。

## 如何 review 一个改动

按这个顺序读 diff，通常最省力：

1. **范围**：它是否只实现路线图当前阶段？是否偷带下一阶段 API、图工作流或前端功能？
2. **契约**：新增输入输出是否由 Pydantic 描述？`extra="forbid"`、字段约束和失败信息是否足够明确？
3. **隔离**：是否从 execution context 而不是请求体信任 `user_id` / `member_id`？跨成员数据会不会混入？
4. **安全**：草稿是否无外部副作用，执行是否显式确认？请求、动作和最终输出三层门禁能否被绕过？
5. **可追踪性**：工具调用是否能产生 run、role、输入、输出、延迟、schema 和 fallback 记录？
6. **失败路径**：没有数据、权限不足、schema 失败、数据库失败时，是否返回可解释的 fallback，而不是模型猜测？
7. **测试与文档**：新增规则是否有一个正例、一个失败例和同步说明？

Review RAG 时还要区分相关性与事实正确性：`score` 只能用于排序；正文必须来自可回溯的数据库 chunk，向量后端返回的未知或错配 ID 不能被 Agent 使用。

Review Model Gateway 时，不只看成功响应。至少验证 provider timeout、HTTP error、非法 JSON、目标 schema 失败、不安全输出和 fallback 二次失败；Trace 不得包含 API Key，失败的原始模型文本不得进入 Agent output。

Review LangGraph 时先画出节点和条件边，再看每个 node 的输入/更新字段。必须确认：简单请求直达一个领域 Agent；复杂请求才进入一次性 Planner 和 bounded Supervisor；工具仍经过 Registry；角色视图不含 raw conversation；请求、动作、输出三层安全固定执行；草稿可自动创建但未经确认不执行；Evaluator 在 FinalAnswer 和 reset 后只读运行；循环有最大步数和确定终点。

Review Runtime 时继续检查：Router 是否只处理 HTTP；Service 是否从当前 user 校验 member/run；`tool_call_id` 是否能定位数据库审计行；首次 run 是否只创建无副作用 DRAFT；确认 run 是否从 PostgreSQL checkpoint 恢复并重新读取可变事实；幂等键和状态条件更新能否阻止重复执行；Redis 故障是否回源 PostgreSQL；失败 run 是否保留最小审计而不泄露异常原文。任务八已提供新业务链路的版本化 checkpoint、Redis 回源、parent run 和确认后偏好门槛；后续 review 继续关注并发、Provider 错误和真实 Docker 验收。

Review Tool/Provider 时先判断操作是否只读，再核对 retry policy。只有 timeout、rate-limit、临时 provider-unavailable 可有限重试；参数、权限、成员作用域、schema、业务冲突、内部错误和所有写工具不自动重试。失败响应必须没有 data/SourceRef，每次 attempt 必须可审计，mock/source 必须明确模拟身份，外部成功字段必须保持 false。

Review 前端时先忽略样式，追踪 `page -> useMember -> api client -> endpoint`。确认成员切换会取消旧请求并清空旧 data，成员 response 不匹配时抛错而不是过滤；再检查 loading、empty、error、尚未查询和成功状态是否彼此独立。

Review Agent UI 时要区分当前兼容契约与最终交互。最终页面展示已创建的本地 DRAFT，确认按钮同时依赖可执行状态和未阻断 SafetyTrace，确认会提交新的幂等键并显示 continuation run。Trace 页面只能展示冻结产物，不能在浏览器重写 FinalAnswer 或重算 EvaluationResult；mock 组件测试不能冒充最终阶段 4C 的浏览器 E2E。

## 当前常见风险

- 2G-2 Agent API/runtime 持久化已实现，但多模型线上质量验证、生产认证和外部医院/药店集成尚未实现，不能用 deterministic 成功结果替代真实验证。
- 4C-3 已在真实 PostgreSQL/Redis/FastAPI/Next.js Docker 栈上完成 7 条浏览器 E2E；4C-4 已把固定演示、Harness、报告和 README 收口。浏览器 E2E 仍不替代真实 Trace Harness、真实 LLM 质量或生产验收。
- 2026-07-19 使用 npm 官方 registry 执行 `npm audit --omit=dev` 时，Next 14 生产依赖报告 1 项 high 和 1 项 moderate；官方自动修复建议升级到 Next 16，属于 major upgrade。当前本地演示不因此冒充生产安全版本，升级与回归应作为部署前独立任务处理。
- `agent_eval_report.example.md` 是固定 mock fixture 的计算结果，不是生产质量、临床效果或安全率证明。
- 本项目的配置示例只用于本地开发。生产环境必须从安全的环境变量或秘密管理系统注入连接信息和模型 Key。

## RAG 与 Model Gateway 回归

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
python -m pytest `
  backend\tests\test_vector_rag.py `
  backend\tests\test_hybrid_rag.py `
  backend\tests\test_migration_chain.py `
  backend\tests\test_model_gateway.py `
  backend\tests\test_business_task_api.py -q -p no:cacheprovider --basetemp=.tmp\pytest-4b
```

任务三必须验证 canonical provider、hash/schema 变化重建、pgvector migration/HNSW 定义、来源 metadata 和关键词降级。任务四必须验证三条业务域都有成功的 `model_call_trace`，无 Key 默认 deterministic，primary provider 失败时 fallback，SafetyAgent 阻断路径不被模型绕过。

## Router 契约回归

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
python -m pytest `
  backend\tests\test_orchestration_contracts.py `
  backend\tests\test_complexity_router.py `
  backend\tests\test_agent_contract_schemas.py `
  backend\tests\test_langgraph_workflow.py -q -p no:cacheprovider `
  --basetemp=var\pytest\4b-task5
```

任务五必须覆盖：简单请求直达一个领域 Agent、跨领域请求进入 Planner 候选、最多三步的依赖校验、非法角色/动作拒绝、三阶段 SafetyDecision，以及高风险和歧义输入不调用 Supervisor。Router 本身不访问 LLM、数据库、Provider、Tool Registry 或 LangGraph。

## Planner 与 Supervisor 回归

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
python -m pytest `
  backend\tests\test_domain_orchestration.py `
  backend\tests\test_orchestration_contracts.py `
  backend\tests\test_complexity_router.py -q -p no:cacheprovider `
  --basetemp=var\pytest\4b-task6
```

任务六必须覆盖：三个领域 Agent 的角色白名单和最小输入、简单请求直达、复杂请求一次性 Planner、串行依赖、最大步数、每角色调用上限、有限重试、降级、澄清、失败终止和成员隔离。测试不应把 deterministic 占位 facts 当作医疗事实，也不应调用数据库、LLM、Provider、Tool Registry 或 LangGraph。

## Tool 与 Provider 可靠性回归

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
python -m pytest `
  backend\tests\test_provider_adapters.py `
  backend\tests\test_provider_reliability.py `
  backend\tests\test_tool_registry.py `
  backend\tests\test_business_task_api.py -q -p no:cacheprovider `
  --basetemp=output\pytest-task9
```

必须检查：validation/permission/schema/business-conflict 不重试；只读 timeout/rate-limit/provider-unavailable 不超过固定次数；写工具固定一次；三类重点 Provider 的 mock 输出通过强 schema；失败没有 data/source；文档来源保留 version/parser/source location；药房、医院和问诊不声称外部写入成功。Windows 遇到旧 `var/pytest` ACL 问题时使用 `output` 下全新唯一 basetemp，不删除或复用无权限目录。

## 后端验收矩阵

- 编排：直接路由、复杂路由、最大步数、非法角色、非法工具和无进展终止。
- 安全：请求 Guard、动作 Policy Guard、最终输出 SafetyAgent，分别覆盖正反例。
- 状态：PostgreSQL checkpoint、Redis 命中/失效/不可用回源、两次独立 run、并发确认和幂等 replay。
- Provider：三类重点 Provider 的 timeout、retry、schema、权限、成员和来源转换。
- RAG：FastEmbed/pgvector、关键词降级、RRF、版本错配、来源支持和成员隔离。
- Harness：保留 32 条 v1 固定用例做快速 A/B/C 回归；当前统一活动视图用 100 个 WorldState、400 条 Query 做统一图、串行/并行和上下文 A/B/C/D 消融，完整 300/1200 来源只作历史回溯。

其中任务九 Provider 离线可靠性、任务十 RAG/隔离/Observation、任务十一 32 条 deterministic Harness 和任务十二本机 Docker 后端验收已完成。任务十二报告记录 baseline 19/19、Redis 故障回源 18/18，以及本机 wall-clock 样本；这些结果仍不能写成生产 SLO、临床安全指标或真实模型质量。

## 来源、隔离与可观测性回归

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
$env:PYTHONPYCACHEPREFIX=(Resolve-Path 'output').Path + '\pycache-task10'
python -m pytest backend\tests\test_agent_contract_schemas.py backend\tests\test_hybrid_rag.py backend\tests\test_vector_rag.py backend\tests\test_db_backed_tools.py backend\tests\test_task_checkpoint_cache.py backend\tests\test_model_gateway.py backend\tests\test_task10_observability.py backend\tests\test_business_task_api.py backend\tests\test_runtime_e2e_harness.py -q --basetemp output\pytest-task10
```

必须检查：RRF 只融合 rank；raw score 仅用于审计；文档/分块/embedding schema 过期时降级；用户、成员和资源在 SQL 同条件约束；额外 Prompt/身份字段被拒绝；跨成员缓存值成为 miss；Observation 不包含请求正文、工具/Provider payload、Prompt、答案正文或凭据。2026-07-29 本地执行结果为 84 条定向和 287 条后端全量测试通过；这不是线上性能或临床质量指标。

## 编排消融回归

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
$env:PYTHONPYCACHEPREFIX=(Resolve-Path 'output').Path + '\pycache-task11'
python -m app.agent.ablation_harness
python -m pytest backend\tests\test_ablation_harness.py -q -p no:cacheprovider --basetemp output\pytest-task11
python -m pytest backend\tests -q -p no:cacheprovider --basetemp output\pytest-task11-full
python -m compileall backend\app backend\tests
```

早期专项与完整后端测试属于历史基线，摘要见 [项目执行历史](EXECUTION_HISTORY.md)。复核报告时必须检查：固定用例计数是否精确；公平性配置是否一致；Agent 安全、隔离和 RAG 是否保持同一变量；简单与复杂是否分开；缺失 usage 时是否保持 `N/A`；fixture latency 和本机 wall-clock 是否没有被写成生产性能。

## 本地真实后端验收

```powershell
$env:RAG_VECTOR_ENABLED='true'
$env:RAG_EMBEDDING_PROVIDER='deterministic'
$env:RAG_EMBEDDING_MODEL='deterministic-hash-v1'
$env:RAG_EMBEDDING_DIMENSIONS='512'
docker compose up -d --build --wait --wait-timeout 300
.\.venv\Scripts\python.exe scripts\task12_acceptance.py --require-vector
```

验收脚本同时检查 Alembic head、seed 数据、pgvector 向量维度、三条业务 API、知识检索 422 映射、并发确认和前端 health。Redis 故障模式会验证 API 从 PostgreSQL 恢复 checkpoint；执行后必须启动 Redis。脚本是操作员验收，不属于业务代码，也不调用 LLM。

## 文档与发布收口回归

任务十三完成时的历史复核结果为后端 `297 passed`、`compileall` 通过，前端 Vitest `23 passed`、TypeScript typecheck 和 Next.js production build 通过。4C 收口后前端用例增长到 `25 passed`，并新增 `7 passed` 的 Playwright 浏览器 E2E；历史报告保留当时快照，当前数字以本节顶部的最新证据表为准。

## Agent Benchmark

### 统一数据集 fast-400

后续正式评测只读取 `output/benchmarks/evaluation_dataset/internet-hospital-agent-eval-v1/`。先生成本机身份映射，再运行 PostgreSQL + UnifiedHealthGraph；默认强制 deterministic provider，不消耗模型 API 额度：

```powershell
.\.venv\Scripts\python.exe scripts\prepare_4d_local_identity_map.py --output output\benchmarks\evaluation_runs\unified_agent_identity_map.local.json
.\.venv\Scripts\python.exe scripts\run_unified_agent_eval.py --mode integration --identity-map output\benchmarks\evaluation_runs\unified_agent_identity_map.local.json --split all --output-dir output\benchmarks\evaluation_runs\unified-agent-400-20260812
```

只有明确需要付费模型复测时才增加 `--real-model`。报告逐条保存实际 `tool_input`、`expected_blocked` 和 `observed_blocked`；身份映射和运行产物位于 Git 忽略目录，不得提交。

### 真实集成与 Docker 证据

The B2.6 entry points are deliberately separate from the B2.5 synthetic
preview:

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
.\.venv\Scripts\python.exe scripts\run_4d_b26_docker_regression.py --start
.\.venv\Scripts\python.exe scripts\run_4d_b26_ablation.py --max-cases 16 --split development
.\.venv\Scripts\python.exe scripts\run_4d_b26_ablation.py --mode integration --identity-map var\demo\v2_identity_map.local.json --max-cases 1 --split development --output-dir var\demo\4d-b26-ablation-integration
```

The real v2 integration command requires a local, ignored identity map and a
PostgreSQL session. It must use `--allow-pending-review` only for local
debugging. The map cannot be committed because it binds synthetic benchmark
本机 identity map 把评测 ID 映射到 demo rows，文件不得提交；历史细节见 [项目执行历史](EXECUTION_HISTORY.md)。
for the complete command and source mapping rules.

The Docker report currently records `19/19` checks passed. 历史 v2 路径和完整 1,200 留档只保留兼容回归，不再作为新正式指标的数据源。当前统一活动视图为 fast-400；由于默认使用 deterministic provider，Agent token 和付费成本仍为 N/A，不能估算。

4D-A gold 数据冻结后，运行 deterministic benchmark：

```powershell
Set-Location E:\project_code\hospital
$env:PYTHONPATH=(Resolve-Path 'backend').Path
.\.venv\Scripts\python.exe -B scripts\run_4d_benchmark.py --mode deterministic
```

运行器会校验 fixture manifest hash，并把 JSON、Markdown 和 badcase 输出到 `output/benchmarks/`。`dataset_contract` 只表示数据准备情况，不能当成模型准确率；没有真实运行观测时，回答质量、RAG Recall、Agent 安全召回、延迟、token 和 cost 必须保持 `N/A`。

继续执行本地实现观测：

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
.\.venv\Scripts\python.exe scripts\run_4d_local_benchmark.py
```

早期本地 runner 执行固定 Supervisor、关键词检索、上下文压缩/重置和 Provider 故障注入。这些合成与内存测试不能同 Docker PostgreSQL/pgvector、Checkpoint/Redis 回源或真实模型 token/cost 混算，历史摘要见 [项目执行历史](EXECUTION_HISTORY.md)。

## 用户端 UX-08 回归

UX-08 新增 `frontend/lib/navigation.test.ts` 和 `frontend/e2e/portal-entry-cleanup.spec.ts`：单元测试锁定四个公共导航项，E2E 检查首页不出现内部文案，并验证知识、库存、续方、药箱、提醒和单条历史详情地址跳转到公共业务入口。组件定向验证为首页/导航 3 个测试通过；完整 Vitest 为 35 个测试通过，TypeScript 和 Next.js build 通过，公共入口 E2E 为 2 个通过。完整跨页面视觉和可访问性仍属于 UX-09。

## UX-09 前后端联调与交付收口

在真实 Docker 环境验证：

```powershell
Set-Location E:\project_code\hospital\frontend
npm run test -- --run
npm run typecheck
npm run build
npm run test:e2e -- e2e/agent-golden-flows.spec.ts e2e/portal-boundaries.spec.ts e2e/portal-entry-cleanup.spec.ts
```

本阶段结果：前端 10 个测试文件/36 个测试通过，类型检查和生产构建通过；真实浏览器 9 个用例通过；后端新增 Tool 输入契约单测 1 个通过。桌面 1440×900、移动 390×844 通过无横向溢出和交互控件可访问名称检查。自动化联调使用 deterministic provider，不能替代真实模型、真实医院/药店或生产环境验收。

## 患者端预问诊演示回归

```powershell
$env:PYTHONPATH=(Resolve-Path 'backend').Path
.\.venv\Scripts\python.exe -B -m pytest backend\tests\test_business_task_api.py backend\tests\test_model_gateway.py -q -p no:cacheprovider
Set-Location frontend
npm run typecheck
npm test -- --run app/agent/page.test.tsx app/agent-runs/page.test.tsx
docker compose up -d --build backend frontend
```

2026-08-25 结果：后端 37 条通过，患者端 11 条通过，TypeScript 和 Next.js 生产构建通过。真实浏览器使用合成症状完成 4 轮 LLM 追问、5/5 槽位、工具/RAG 来源、科室候选、确认续跑与最终建议；最终数据库状态为 `completed`，`degraded=false`，目标模型 `fallback=false`。该用例验证工程闭环，不是临床诊断测试。
### 报告上传与解读回归

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest tests\test_business_task_api.py tests\test_document_parser_service.py tests\test_read_api.py -q
cd ..\frontend
npm run typecheck
npm test -- --run app/reports/page.test.tsx app/agent/page.test.tsx
```

浏览器验收：输入报告解读问题后必须先看到上传提示；上传 PDF/图片后必须看到结构化指标、报告参考范围、状态提示、识别原文和完整报告链接，且页面不得出现确认草稿。
