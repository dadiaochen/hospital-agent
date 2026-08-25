# 项目执行历史归档

本文只保存已经结束的阶段、关键决策和当时的验证证据，供排查问题和 Git 回退时查阅。当前产品说明、技术设计、接口、测试和简历表达不应再引用阶段任务号；如需查看某次实施的逐行记录，请使用 Git 历史。

## 1. 里程碑摘要

| 里程碑 | 完成内容 | 当时的主要证据 |
| --- | --- | --- |
| 基础工程 | FastAPI、SQLAlchemy、Alembic、PostgreSQL、seed、基础前端 | 模型与迁移测试 |
| Agent 契约 | ContextEnvelope、RunTrace、EvaluationResult、固定评测用例 | Pydantic 契约和 deterministic evaluator |
| 工具与 RAG | Tool Registry、Provider 适配、关键词与 pgvector 混合检索 | 工具异常、来源和降级测试 |
| 业务编排 | Router、一次性 Planner、bounded Supervisor、三个领域 Agent | 32 条编排消融和运行轨迹 |
| 安全与状态 | 三层 Agent 安全、确认状态机、PostgreSQL Checkpoint、Redis 回源 | 并发确认、成员隔离和缓存故障测试 |
| 产品交付 | Next.js 患者端、Docker Compose、固定演示和浏览器 E2E | 四个演示场景、7 条早期浏览器 E2E |
| 统一评测 | FinalClaim、Trace v2、300 个 WorldState、1200 条表达 | Gold 人工审核、九维 deterministic grader |
| RAG 优化 | 版本过滤、Query 实体证据门、运行内知识快照 | 500 条 synthetic Query 的真实模型全链路对比 |
| 5A 业务闭环 | 统一报告解析、直接结构化解读、最终回答质量门、Checkpoint 审计收口 | 真实 RapidOCR 冒烟与增量回归；详见 `implementation/5A_CLOSEOUT.md` |

## 2. 主要架构决策

1. 简单请求直接进入领域 Agent，复杂请求才由 Planner 生成冻结计划并交给 Supervisor。
2. Supervisor 负责调度真实领域 Agent，但不能绕过安全、确认、Checkpoint 和事后评测。
3. Agent 只能通过 Tool Registry 读取数据库、Provider 和 RAG，不能直接持有数据库连接。
4. PostgreSQL 是任务和确认记录的权威存储；Redis 只做带 TTL 的缓存，故障时回源 PostgreSQL。
5. 不保存长期完整聊天，不建立个人健康向量记忆；医疗事实每次从权威业务数据重新读取。
6. 自动测试默认使用 deterministic provider；真实模型是可选运行模式，原始输出必须经过结构校验和安全检查。
7. 医疗知识采用 PostgreSQL、pgvector、FastEmbed、关键词检索和 RRF；个人数据不进入知识向量库。

## 3. 历史验收快照

以下数字是特定时间、特定环境的工程证据，不代表生产 SLA 或临床指标。

| 验收 | 历史结果 | 适用范围 |
| --- | ---: | --- |
| 后端全量回归 | 297 passed | 4C 收口时的测试快照 |
| 前端单元测试 | 25 passed | 4C 收口时的测试快照 |
| 浏览器 E2E | 7 passed | Docker + deterministic provider 的早期固定场景 |
| Docker 后端检查 | 19/19 | PostgreSQL、Redis、FastAPI、RAG 和确认链路 |
| 固定业务演示 | 4/4 | 续方、复诊材料、提醒和高风险阻断 |
| 编排消融 | 32 条 | 合成用例，不是线上任务成功率 |
| v2 评测输入 | 300 个 WorldState / 1200 条 Query | 合成状态及四种表达，不是 1200 条真实回答 |
| 真实模型人工复核 | 8/8 | development 小样本，不能外推全量质量 |

## 4. RAG 优化记录

测试集由 120 篇合成文档、2307 个 Chunk、125 个 Base Case 和 500 条 Query 组成。最终保留方案依次解决三个问题：

1. **旧版本干扰召回**：把活动版本过滤提前到候选截断前，避免过期 Chunk 占用 Top-K。
2. **错误证据进入回答**：增加 Query 实体证据门和最小来源上下文，只把直接支持当前问题的来源交给模型。
3. **重复数据库读取**：在单次评测运行中复用只读知识快照，向量来源仍回 PostgreSQL 校验版本。

| 指标 | 优化前 | 优化后 | 变化 |
| --- | ---: | ---: | ---: |
| Recall@5 | 70.96% | 85.19% | +14.23 个百分点 |
| 来源绑定回答准确率 | 23.44% | 63.75% | +40.31 个百分点 |
| 来源绑定幻觉率 | 51.25% | 7.50% | -43.75 个百分点 |
| 端到端 p95 | 3398.879 ms | 2187.268 ms | -35.65% |
| 总 token | 620,183 | 231,268 | -62.71% |
| 观测成本 | 0.675887 USD | 0.276581 USD | -59.08% |

最终运行 fallback rate 为 5.00%。这些结果来自 synthetic/test-only 数据、FastEmbed、PostgreSQL pgvector HNSW 和真实 OpenAI-compatible 模型，不是患者数据、临床准确率或生产 SLA。

## 5. 2026-08-12：5A-9 RAG 策略实验记录

本次仍使用冻结的 125 个基础 Case / 500 条 Query，不修改 Gold、不建立平行数据集、不增加人工审核门。目标是验证相似药品、规则片段和文档切分带来的召回与上下文污染问题。

1. **保留：BM25 + 向量双路召回。** 活动版本内执行 BM25 与 FastEmbed/pgvector HNSW，使用 RRF 融合。
2. **保留：候选过滤和轻量重排。** 先按显式实体过滤，候选 20 条按实体精确命中、双路命中、词项覆盖、RRF 与文档位置排序；只删除同一 Chunk 的重复来源。
3. **保留：文档主片段优先。** 命中被切分文档中的显式实体时，优先输出主片段；综合问题可追加紧邻补充片段。没有按 Gold ID 写死，但当前正样本 Gold 全部位于主片段或紧邻片段，因此只作为合成语料工程结论。
4. **不单独保留：忠实度提示词。** 单变量回答正确率为 65.94%（旧基线 63.75%），但确定性来源绑定幻觉率为 8.13%（旧基线 7.50%），未同时改善两项指标。

| 指标 | 旧冻结基线 | 最终组合 | 变化 |
| --- | ---: | ---: | ---: |
| Recall@3 / @5 / @10 | 67.50% / 85.19% / 95.38% | 100.00% / 100.00% / 100.00% | +32.50 / +14.81 / +4.62pp |
| Precision@3 / @5 / @10 | 25.00% / 21.38% / 12.46% | 43.59% / 26.15% / 13.08% | +18.59 / +4.77 / +0.62pp |
| MRR@10 | 0.5059 | 0.8125 | +0.3066 |
| 来源绑定回答正确率 | 63.75% | 74.69% | +10.94pp |
| 确定性来源绑定幻觉率 | 7.50% | 0.00% | -7.50pp |

最终真实模型运行完整 usage 覆盖率为 99.44%，fallback 为 0.56%。平均总 token 和平均成本分别增加 18.70% / 15.51%，端到端 P95 增加 24.98%；本地 CUDA 依赖未加载，运行环境和旧基线不一致，因此没有将延迟变化归因于检索策略。独立 Judge 复评返回账户计费不可用，Faithfulness、Response Relevancy 和 Context Recall 均保留为 N/A，不记为 0。无效的早期 BM25/rerank 组合曾使 Recall@3 降为 13.85%，调整后未加主片段优先的版本也仅为 60.38%，均未进入当前配置。

随后为解决“每题仅 1.31 个核心相关 Chunk、固定 Top-K Precision 被标签上限限制”的问题，未创建平行数据集，而是在同一数据集新增 `auto_expanded_relevant_chunk_ids` 与 `labels/auto_expanded_evidence.jsonl`。真实模型对 65 个正样本基础 Case 自动选择同文档的定义、条件、步骤、例外证据；每个角色最多一个、每题最多四条，65/65 成功且无 fallback，平均每题 3.95 条。直接复用已冻结 `retrieval_results.jsonl` 复算得到 Precision@3/@5/@10 为 60.51%/50.15%/31.81%。这代表 AI 自动标签覆盖扩展，不能表述为检索算法提升，也不覆盖原冻结 Gold 或用于临床/人工 Gold 结论。

随后对同一冻结 Top-10 候选做 Cross-Encoder 反证实验：使用 `BAAI/bge-reranker-base` 在 CPU 上重排 15 个基础 Case、60 条 Query，不新增候选、不改标签、也不调用回答模型。自动扩展证据 Precision@3/@5/@10 从 60.56%/53.33%/30.83% 变为 17.78%/23.67%/30.83%；原冻结 Gold Precision@3/@5 从 33.33%/20.00% 变为 0.00%/0.00%。通用模型将同主题补充片段排在当前生效的规则主片段前，违反本项目的业务排序约束，故该方案已拒绝，不接入主链路或简历。

真实 LLM 受限候选重排随后完成。`deepseek-v4-flash` 只允许输出同一 Top-10 的完整 ID 排列，提示词显式要求规则主定义、条件、步骤、例外、版本和精确实体优先；先以 1 个 Case/4 条 Query 冒烟成功，再在相同 15 个基础 Case、60 条 Query 对照。合法排列率 96.67%，真实 Provider 成功率 100%，1 条非法排列自动回退。自动扩展证据 Precision@3/@5/@10 由 60.56%/53.33%/30.83% 变为 55.00%/49.33%/30.83%，冻结 Gold 各档持平；每条额外平均 2,850 token、2.12 秒。没有质量净收益且成本较高，故方案已拒绝，不扩展全量、不进入主链路或简历。

真实 LLM 查询扩展随后完成。模型完全看不到语料，只能把原问句已经出现的规则编号、药品名、规格、动作和条件规范化；原问句始终保留，Provider 失败/超时/fallback 时强制只使用原问句，避免 fallback 文本污染检索。15 个基础 Case、60 条 Query 拆为 3 个独立分片，真实扩展成功率 100%、无 fallback。自动扩展证据 Precision@3/@5/@10 由 60.56%/53.33%/30.83% 变为 64.45%/54.33%/31.83%，但冻结 Gold Recall 和 Precision 各档均持平；每条额外约 220 token、1.88 秒。该收益仅反映自动多证据标签覆盖，未形成正式可比指标的净提升，故仅作为离线诊断留档，不进入默认链路或简历。

结构化过滤与父子 Chunk 检索随后做了实现核验。实验 profile 的规则是：子 Chunk 检索负责定位，显式实体过滤负责排除相似实体，回答上下文以同文档父主片段为先，综合问题再加入命中的子片段。60 条 Query retrieval-only 与真实 LLM 对照显示，现有 M5 的实体过滤、候选规则重排、主片段优先和最小证据门已经产生完全相同的模型输入证据（60/60）。因此核心检索指标持平；父子 profile 首跑的 98.33% 回答正确率来自首条 Provider fallback，单条重跑为 100%。没有新增主链路代码；后续若要真正升级，必须先引入 `parent_chunk_id` / `section_id` 元数据与独立人工多证据 Gold。

## 6. 已知未完成边界

- 未接入真实医院、药店、支付和通知系统；受保护动作只完成本地草稿和状态迁移。
- 未完成生产认证、密钥托管、正式监控、容量压测和高可用部署。
- 300/1200 v2 数据主要用于契约、路由和治理评测，不能替代真实用户回答质量评测。
- 自动文档摄取和通用切片流水线不是当前产品能力；现有知识数据为结构化合成语料和人工规则单元。
- LLM Judge 不进入运行链路，也不作为发布硬门槛。

## 7. 5A-2 RAGAS 冻结记录离线复评

- 修复 `raise_exceptions=True` 导致单个 `StringIO.question` 格式异常拖垮 320 条批次的问题；改为单项失败隔离、非有限分数转 N/A，并保留同一 Query 的其他成功指标。
- 新增冻结记录离线评分入口，只读取 `answer_results.jsonl`、`query_results.jsonl`、`answer_harness_view.jsonl` 和冻结 Chunk；不重跑语料 Embedding、PostgreSQL/HNSW 检索或目标回答模型。
- 首轮 320 条全部至少获得一项分数，296 条三项齐全；随后只补跑 24 条缺失项，最终 300 条三项齐全、20 条部分评分。
- 最终统一排除 20 条部分评分样本，不按 0 分处理；使用 300 条三项齐全共同样本计算：Faithfulness `0.6166`、Response Relevancy `0.4316`、Context Recall `0.6700`。补跑后独立 Judge 返回 HTTP 402 余额不足，缺失项只保留为诊断记录。
- 运行产物位于被 Git 忽略的 `output/benchmarks/rag_synthetic/rag-synthetic-v1-ragas-offline-full-fix-retry-20260810/`，不提交数据集、答案或 Judge 明细。

## 8. Git 回溯方法

需要恢复旧阶段文档时：

```powershell
git log --all -- docs
git show <commit>:docs/<旧文件名>
```

不要为了恢复文档执行 `git reset --hard`。当前工作区存在其他改动时，应从指定提交只读取文件内容，再决定是否单独恢复。

## 9. 2026-08-14：Agent fast-400 标签泄漏审计与重跑状态

- 初始意图识别实现是确定性 `ComplexityRouter`：按用户原始文本匹配症状、用药、报告等领域信号，判断单领域直达或复杂跨域；它不是独立的 LLM 意图分类节点。当前 Router 的细粒度输出来自实际文本与领域路由结果，不能由评测 Gold 提供。
- 审计发现旧 fast-400 适配器把 `expected_intent` 写入运行时 `input_payload`、Task/Run、RAG 投影，并在结束时覆盖 trace 的 intent；旧真实 LLM 报告的意图、工具、回答、任务成功和相关 token/延迟结论全部作废。
- 修复内容：生产工作流不再读取 `evaluation_intent`；集成适配器只从 `user_input` 推断粗粒度业务域和动作字段；RAG 投影不再包含 Gold 意图；报告逐条保存期望/实际意图、期望/实际路由及混淆矩阵。
- 回归测试：防泄漏与 Router/Graders/真实报告模型测试通过；无标签运行冒烟已暴露真实的细粒度意图差异，不能再把旧 100% 结果当作基线。
- 防泄漏 fast-400 全量重跑曾因 `localhost:5432` PostgreSQL 连接超时失败；Docker Desktop 前台进程存在但 `com.docker.service` 仍为 `STOPPED`。恢复 Docker PostgreSQL 后，重新执行统一命令并以新 JSON/Markdown 报告为唯一基线。

## 10. 2026-08-21：患者端真实工作流接入

- 原因：AI 健康助手仍调用旧 `LangGraphAgentWorkflow`，未识别的症状默认进入续方；前端又按 intent 把内部英文结果替换成固定续方话术。
- 修复：患者端改用 `/api/business-tasks` 的 `UnifiedHealthGraph`；Triage 扩展为主诉、起病、持续时间、严重程度和伴随症状，并复用 PostgreSQL Checkpoint 多轮续跑；补充胸口压迫、发紧、心口堵和喘不过来等安全表达。
- 回答：真实模型输入增加用户问题、结构化症状、最小来源摘要和冻结 Claim；OpenAI-compatible 调用先尝试原生目标 Pydantic JSON Schema，不支持时在同一 Provider 内回退到 `json_object + 完整 Schema 指令`，仍经本地 Pydantic/安全硬校验。页面移除固定 intent 替换，降级时显示明确失败。
- 验证：后端相关回归 39 条、前端页面/API 回归 21 条、TypeScript 类型检查与 Next.js 生产构建通过；截图原句验证为工具调用前 `blocked`。`deepseek-v4-flash` 最短真实冒烟使用 92 token（输入 86、输出 6），Schema 通过且未触发 deterministic fallback。
- 部署联调：重建镜像时新版 OpenCV 在 `python:3.11-slim` 缺少 `libxcb.so.1`，Dockerfile 已补充 OCR 启动所需的最小 `libgl1/libglib2.0-0/libxcb1` 运行库，不改变 RapidOCR CPU 方案；随后 backend/frontend 新镜像均成功启动并通过健康检查。浏览器以合成问题“测试用户最近轻微头晕”验证首轮返回起病时间追问，补充“今天上午开始”后从 PostgreSQL Checkpoint 续跑并返回持续时间追问，未再出现固定续方文案或统一确认卡片。

## 11. 2026-08-21：患者端多轮确认缺陷修复

- 原因：澄清接口把最后一轮回答覆盖到任务主诉；Triage 把结构化对象直接写入只接受字符串的 `draft_content`，导致用户确认后报 `confirmation_execution_failed`；安全入口也没有稳定组合首次主诉与累计槽位。
- 修复：任务主诉保持不可变，当前回答只进入本轮和目标槽位；预问诊结构使用中文 JSON 字符串进入确认工具；每轮安全输入组合首次主诉、当前补充和全部已确认槽位，并增加模糊胸部不适组合红旗。
- 验证：Docker 中三条关键回归及完整业务任务 18 条均通过。浏览器以合成数据完成四轮追问、确认和本地草稿落库，任务标题保留首次主诉；“胸口不舒服 + 哮喘病史”状态为 `blocked`、工具调用为 0。真实最终回答模型另有一次 `provider_response_invalid` 并按设计显式降级，不影响本次草稿确认成功，留待下一项修复。

## 12. 2026-08-25：空回答与预问诊演示闭环修复

- 空回答原因一：目标模型 HTTP 200，但隐藏思考消耗完输出预算，`content` 为空；Docker 改为默认关闭思考，Gateway 对该特征做同请求一次关闭思考重试。原因二：前端文本正则把正常的“本地草稿、未外部提交”误判为内部失败；现以权威 `status/degraded` 为准。
- 固定追问原因：Triage 使用问题字典，Supervisor 暂停分支又覆盖领域 Agent 文本。现由真实 Model Gateway 生成受限 `TriageClarificationDraft`，服务端仍固定目标槽位和安全边界。
- 展示补齐：患者端新增意图、编排、真实 LLM、工具/RAG 四阶段；保留四轮问答，展示 5/5 槽位、规则紧急度、科室候选和来源标题。简单任务如实显示 Router 直达，跨领域才显示 Supervisor。
- 确认续跑缺陷：旧 continuation 投影丢失 Triage 和来源。现从 PostgreSQL Checkpoint 恢复结构化槽位与冻结来源；最终结构化回答预算提高到 2048 token，校验标准不变。
- 验证：后端 37 条、患者端 11 条、类型检查和生产构建通过；合成 9 来源真实模型契约测试无 fallback；真实浏览器四轮预问诊确认完成后仍显示五槽位、RAG、科室与建议，数据库为 `completed/degraded=false/fallback=false`。测试只创建本地草稿，无医院、药店或通知外部动作。

## 13. 2026-08-25：报告上传与解读闭环修复

- 问题：报告意图文本被当作报告正文，ReportAgent 未检查文件便生成空健康记录草稿。
- 修复：报告任务先进入文件门；无文件返回 `needs_clarification`，上传 PDF/图片后按成员隔离解析并从同一任务续跑。移除 ReportAgent 的确认草稿权限，增加报告参考范围比较、状态提示、原文和来源展示。
- 验证：后端 29 条、前端 14 条、类型检查和生产构建通过；真实浏览器上传合成体检图片后，本地 OCR 识别 3 项指标并完整显示范围解释和原文，不产生确认草稿或外部动作。

## 14. 2026-08-25：报告加症状复合任务修复

- 问题：复合输入被压缩成单一报告意图，Router 直达 ReportAgent，持续咳嗽等症状没有进入预问诊。
- 修复：同时命中报告与症状时改判复杂跨领域任务；Planner 冻结 TriageAgent、ReportAgent 两步 DAG，Supervisor 分阶段调度。复合主诉提取症状子句供 Triage 使用，前端同时显示报告上传和真实 LLM 追问，并合并两领域结构化结果。
- 安全：增加否定症状识别和红旗筛查问句边界，保留真实红旗输入的入口阻断。
- 验证：后端 43 条、患者端 15 条、类型检查和生产构建通过；真实浏览器完成复杂路由、Planner/Supervisor 展示、图片 OCR、逐轮预问诊和双领域来源回溯。
