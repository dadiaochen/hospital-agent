# 开发总路线图

本文是项目当前完成度和后续方向的唯一权威来源。子系统文档只解释现有设计，不维护另一套阶段计划；已结束的 2A、4B、4D 等实施记录统一放在 [执行历史归档](EXECUTION_HISTORY.md)。

## 1. 产品目标

构建一个面向家庭健康场景的有界多 Agent 系统，处理预问诊信息整理、慢病续方准备、家庭药箱、用药提醒和报告解读。系统帮助用户整理资料、查询来源和准备草稿，不替代医生诊断、开方或调整用药。

## 2. 当前已经完成

| 能力 | 当前实现 |
| --- | --- |
| 产品端 | Next.js 患者端、家庭成员切换、AI 健康助手、历史咨询和报告页面 |
| 后端 | FastAPI、Pydantic、SQLAlchemy、Alembic、PostgreSQL、Redis |
| 多 Agent | Router、一次性 Planner、bounded Supervisor、Triage/Medication/Report 三个领域 Agent |
| 工具 | Tool Registry、步骤级工具白名单、输入输出校验、超时、有限重试和审计 |
| 模型 | deterministic/真实模型双模式、结构化输出、失败降级和 token/成本记录 |
| RAG | FastEmbed、PostgreSQL pgvector HNSW、BM25、RRF、实体过滤、轻量 rerank、版本校验和来源引用 |
| 上下文 | 最小角色视图、同任务压缩、run 后重置、PostgreSQL Checkpoint 和 Redis TTL 缓存 |
| 安全 | 请求、动作、最终回答三层 Agent 安全；草稿和显式确认状态机 |
| 评测 | RunTrace、FinalClaim、确定性 grader、故障注入、浏览器 E2E 和真实模型离线评测 |
| 部署 | Docker Compose 一键启动 PostgreSQL、Redis、后端和前端 |

## 3. 当前运行链路

用户请求 → 身份与成员校验 → 请求安全检查 → Router。简单任务直接进入一个领域 Agent；复杂任务由 Planner 生成冻结计划，再由 Supervisor 调度多个领域 Agent。Agent 通过 Tool Registry 读取数据库、Provider 和 RAG，之后依次经过动作安全检查、本地草稿与人工确认、Model Gateway、最终回答安全检查、产物冻结、上下文重置和只读 Agent 评测。

## 4. 已冻结的架构原则

1. 简单请求不进入 Supervisor；复杂请求最多三个业务步骤，并有明确依赖和终止条件。
2. Supervisor 只调度业务 Agent，不调用工具，也不能选择或跳过安全和评测节点。
3. Agent 只能通过 Tool Registry 获取事实；没有 Tool、Provider 或 RAG 来源时不能编造医疗事实。
4. 相互独立的只读步骤可以受控并行；确认、写操作、Checkpoint 和安全节点保持串行。
5. PostgreSQL 是任务和确认记录的权威来源；Redis 只做缓存，故障时回源 PostgreSQL。
6. 不保存长期完整聊天，不建立个人健康向量记忆；只保存用户明确确认的非医疗偏好。
7. 自动测试不依赖真实模型；真实模型输出仍要经过 schema、权限和安全规则校验。
8. 不实现无限 ReAct、MCP Server、复杂自动重规划或用 LLM Judge 代替验收。

## 5. 当前指标证据

- 当前 Agent 快速评测视图为 100 个合成 WorldState、400 条表达（每个状态 4 种表达），用于路由、计划、工具、来源、安全和成员隔离的确定性评测；完整 300/1200 来源已留档，不作为默认评测输入。
- 500 条 synthetic RAG Query 用于真实 FastEmbed、pgvector HNSW 和真实模型全链路对比。
- RAG 当前保留方案相对旧冻结基线：Recall@3/@5 从 67.50%/85.19% 提升到 100%/100%，Precision@3/@5 从 25.00%/21.38% 提升到 43.59%/26.15%，确定性来源绑定幻觉率从 7.50% 降到 0%。2026-08-13 在同一 `internet-hospital-agent-eval-v1` 内修复 20 个多片段基础 Case 的“问题—正文—Gold”一致性，引入步骤/例外证据角色重排、角色最小上下文和直接回答 Prompt，并将 60 条无答案题从生成式 RAGAS 分流到无答案准确率：320 条 RAG 回答的来源绑定正确率从 74.69% 提升到 99.69%，260 条可回答题的 Faithfulness/Response Relevancy/Context Recall 从 0.9545/0.4752/0.8462 提升到 0.9837/0.6818/1.0000。无答案准确率、活动版本过滤率和来源绑定幻觉率均为 100%/100%/0%；平均 token 与成本上升 15.88%/14.99%，不能宣称成本优化。以上均为自动生成、无人工审核的冻结合成工程指标，不是临床准确率。
- 上述指标属于本地 synthetic/test-only 工程评测，不是临床准确率、线上成功率或生产 SLA。

## 6. 仍未完成

| 优先级 | 工作 | 完成标准 |
| --- | --- | --- |
| NEXT | 生产化与真实外部系统验收 | 接入经过授权的医院/药店/通知沙箱，完成认证、密钥托管、监控、容量和故障演练 |
| PLANNED | 真实用户语言质量评测 | 使用合法脱敏数据和人工 Gold，独立报告回答正确性、拒答和人工确认体验 |
| PLANNED | 知识摄取流水线 | 增加文档审核、自动切片、版本发布、回滚和增量索引 |
| PLANNED | 部署与运维 | CI/CD、生产配置、告警、备份恢复、安全扫描和高可用方案 |

这些工作没有完成前，项目应表述为“本地工程化学习与评测项目”，不能表述为已生产上线。

## 7. 文档和 Git 规则

- 当前设计变化同步更新对应技术文档，不在每份文档追加完成日志。
- 某次运行报告默认写入被 Git 忽略的 output/ 或 var/。
- 只有可复用的结论进入当前文档；阶段过程进入 [执行历史归档](EXECUTION_HISTORY.md)。
- .env、API Key、真实患者数据、本机身份映射和人工审核队列不得提交。

## 8. 5A 业务闭环与分层评测收口

本轮以 `Hospital_Agent_业务闭环补齐_Codex执行方案` 为输入，仍以本路线图为唯一授权来源。采用增量方式补齐前置范围拦截、RAG 分层评测与业务闭环缺口；不推翻当前 Router、一次性 Planner、bounded Supervisor、三个领域 Agent、固定 Agent 安全和 post-run Agent 评测边界。

| 顺序 | 工作 | 状态 | 完成标准 |
| --- | --- | --- | --- |
| 5A-0 | 代码审计与基线冻结 | DONE | 已建立审计文档和本地基线备份分支 |
| 5A-1 | RequestScopeGuard | DONE | 高置信度业务外请求在 Router / RAG / Tool / 主模型前终止，保留隐私安全 Trace |
| 5A-2 | RAG Retrieval 与 Generation 分层评测 | DONE | frozen Gold 自动计算 Recall/MRR/nDCG 与 bad case 归因；目标回答模型与独立 Judge 使用两套服务端配置，Judge 可独立关闭隐藏思考以控制 token；RAGAS 0.2.9 支持冻结回答离线复评、单项失败隔离、缺失项定向补分和生成式指标适用性分流；2026-08-13 最终 260 条可回答题经 2 条定向补分后三项齐全，60 条无答案题单列无答案准确率 |
| 5A-3 | 合成数据集接入 Harness | DONE | 同一 125/500 冻结数据集已投影为 Entry、Retrieval、Answer 三类离线 Harness 视图，并与全链路报告同目录输出 |
| 5A-4 | Triage 多轮槽位状态机 | DONE | `needs_clarification` 冻结最小槽位状态；补充后以新 run、版本校验和成员隔离从 PostgreSQL Checkpoint 安全续跑 |
| 5A-5 | 统一文档解析 | DONE | 文本、PDF、图像和表格独立解析后输出统一 `ParsedDocument`，不生成诊断或治疗建议 |
| 5A-6 | 报告上传与结构化解读 | DONE | 报告上传后直接持久化为可读结构；文本/表格、PDF 文本层和本地图片 OCR 统一解析，不生成报告确认草稿 |
| 5A-7 | FinalAnswerQualityGate | DONE | 冻结前最多一次无 Tool 的格式修复；无来源事实或安全失败 fail-closed |
| 5A-8 | Context / Checkpoint 收口 | DONE | 新质量门状态进入既有 PostgreSQL Checkpoint；Redis TTL 缓存继续失效回源 |
| 5A-9 | E2E、报告与 Git Freeze | IN PROGRESS | `tool_input` 与 `observed_blocked` 已进入冻结运行产物；当前默认统一 Agent 视图固定为 fast-400：100 个 WorldState、400 条 Query，development/validation/holdout 为 240/80/80，并保留全部 96 条高风险 Query。完整 300/1200 来源已留档，不被默认 Loader 和评测命令读取。Agent 与 RAG 的独立 Query 已支持受控并发。RAG 在同一 125/500 冻结集保留 BM25 + HNSW、RRF、版本/实体过滤和候选 20 条规则重排；新增结构化证据角色重排、最小角色上下文、直接回答 Prompt 与无答案指标分流后，Recall@3/@5 和 Precision@3/@5 保持 100%/100% 与 43.59%/26.15%，来源绑定回答正确率达到 99.69%（319/320），确定性来源绑定幻觉率 0%，可回答题 RAGAS 为 0.9837/0.6818/1.0000。平均 token 与成本增加，不作为成本优化。旧 Agent fast-400 真实 LLM 指标因 `expected_intent` 运行时注入已作废；2026-08-14 已移除该泄漏路径并补充意图混淆矩阵，重跑因 Docker PostgreSQL 服务停止未形成新结果。当前新增患者端真实工作流接入子任务：将 AI 健康助手切换到 `UnifiedHealthGraph` 权威任务接口，补齐 Triage 多轮槽位、安全同义词、证据化最终回答和显式降级展示；完成前仍停留在 5A-9，不进入后续优化或 Git Freeze。 |

5A-9 补充完成：在同一 125/500 统一 RAG 数据集上，真实模型已对 65 个正样本基础 Case 自动补充定义、条件、步骤和例外证据标签，无人工审核、无 fallback；原 `relevant_chunk_ids` 仍保持不变。复用已冻结检索结果的 AI 自动扩展证据 Precision@3/@5/@10 为 60.51%/50.15%/31.81%，仅作为标签覆盖诊断，不替代冻结 Gold，也不作为检索模型优化收益。

5A-9 补充完成：`BAAI/bge-reranker-base` Cross-Encoder 在相同冻结 Top-10 候选的 15 个基础 Case、60 条 Query 对照中，使自动扩展证据 Precision@3 从 60.56% 降至 17.78%，原冻结 Gold Precision@3 从 33.33% 降至 0%。其不能表达“规则主片段优先、版本和实体约束”，已作为无效方案留档，不接入 RAG 主链路；5A-9 状态仍为 IN PROGRESS，待 Git Freeze。

5A-9 补充完成：真实 LLM `deepseek-v4-flash` 在相同的 60 Query 受限重排对照中，只允许输出原 Top-10 的完整排列；自动扩展证据 Precision@3/@5 从 60.56%/53.33% 变为 55.00%/49.33%，冻结 Gold Precision 持平，且每条额外消耗约 2,850 token、2.12 秒。未获得质量净收益，已作为无效方案留档，不接入 RAG 主链路；5A-9 状态仍为 IN PROGRESS，待 Git Freeze。

5A-9 补充完成：真实 LLM 仅规范化原问句的已出现实体/条件后，进入同一 BM25 + HNSW + RRF 检索；60 Query 的自动扩展证据 Precision@3/@5 从 60.56%/53.33% 变为 64.45%/54.33%，但原冻结 Gold Recall/Precision 持平，并增加约 220 token、1.88 秒/条。收益仅限自动标签覆盖诊断，不接入默认 RAG 主链路或简历；5A-9 状态仍为 IN PROGRESS，待 Git Freeze。

5A-9 补充完成：结构化实体过滤 + 父子 Chunk 组装在 60 Query 核验中，与当前 M5 的实体过滤、主片段优先和最小证据门产生 60/60 完全相同的模型输入证据；因此没有新增 profile 或主链路改动。后续真正的父子检索需 `parent_chunk_id` / `section_id` 元数据与独立人工多证据 Gold 验证；5A-9 状态仍为 IN PROGRESS，待 Git Freeze。

5A-9 患者端真实工作流接入子任务完成：AI 健康助手改用 `/api/business-tasks` 的 `UnifiedHealthGraph` 权威链路；Triage 五槽位支持 PostgreSQL Checkpoint 多轮续跑；严重症状同义表达在 Tool/模型前阻断；最终回答加入用户问题、结构化症状和来源摘要，并使用原生 JSON Schema 或同 Provider 的 Schema 兼容模式；前端移除固定续方替换并显式展示降级。后端 39 条、前端 21 条回归及生产构建通过；`deepseek-v4-flash` 92-token 最短冒烟 Schema 通过且无 deterministic fallback。5A-9 总状态仍为 IN PROGRESS，后续继续防泄漏 fast-400 真实 LLM 重跑和 Git Freeze。

5A-9 患者端多轮确认缺陷修复完成：预问诊结构化 `draft_content` 已序列化为非空字符串；澄清轮不再覆盖首次主诉；安全检查同时读取首次主诉、当前补充和全部结构化槽位，并增加“模糊胸部不适 + 呼吸系统风险/持续或加重症状”的组合拦截。Docker 完整业务任务 18 条通过，浏览器四轮追问后确认草稿落库成功，组合风险在 Tool 前阻断。真实最终回答模型仍有独立的 `provider_response_invalid` 显式降级，5A-9 总状态继续保持 IN PROGRESS。

5A-9 最终回答持续降级缺陷修复完成：真实模型隐藏思考耗尽输出预算时，Gateway 对同一有界请求关闭思考重试；Docker 默认关闭目标模型思考。患者端改用权威 `status/degraded` 判断，不再把“本地草稿、未外部提交”等正常安全文案误判为降级。Model Gateway 19 条、患者端回归通过，真实模型 Schema 通过且无 fallback；未放宽 Pydantic、来源或输出安全门。5A-9 总状态仍为 IN PROGRESS。

5A-9 预问诊演示闭环缺陷修复完成：移除 Triage 固定追问覆盖，五槽位问题由真实 Model Gateway 受限 Schema 动态生成；患者端展示意图识别、真实路由/编排、LLM 追问、工具与 RAG 证据四阶段，并保留多轮对话、五槽位摘要、规则紧急度和科室候选。确认续跑从 PostgreSQL Checkpoint 恢复结构化槽位与冻结来源，最终回答使用 2048-token 结构化预算且不放宽校验。后端 37 条、患者端 11 条和生产构建通过；真实浏览器四轮追问、9 条来源、确认续跑及最终建议完整显示，任务 `completed`、`degraded=false`、目标模型 `fallback=false`。简单请求仍按架构由 Router 直达 TriageAgent，复杂跨领域请求才进入 Supervisor；不实现诊断、自动开方或改药。5A-9 总状态继续保持 IN PROGRESS，待防泄漏 fast-400 重跑与 Git Freeze。

5A-9 报告上传与解读闭环缺陷修复完成：ReportAgent 不再把“查看体检报告”等意图文本当作报告正文；缺少文件时任务暂停为 `needs_clarification` 并要求上传 PDF/图片，上传后按用户与成员隔离解析、持久化，再从同一 PostgreSQL Checkpoint 续跑。PDF 文本层使用 `pypdf`，图片使用本地 RapidOCR；结果展示结构化指标、报告参考范围、范围内/偏高/偏低通俗解释、识别原文和来源。报告读取无外部副作用，不创建健康记录或确认草稿，不输出诊断、治疗或处方建议。后端 29 条、前端 14 条、类型检查和生产构建通过；真实浏览器使用合成体检图片完成意图识别、文件等待、OCR、3 项指标解读和原文回溯。5A-9 总状态继续保持 IN PROGRESS，待防泄漏 fast-400 重跑与 Git Freeze。

5A-9 报告加症状复合任务缺陷修复完成：Router 已将“解读体检报告，同时持续咳嗽”等同时包含报告处理与症状整理的请求判为 `complex_cross_domain`；TaskPlanner 一次冻结包含 TriageAgent、ReportAgent 的 2 步有界 DAG，Supervisor 按暂停状态先调度预问诊并在文件就绪后完成报告解读。患者端可同时看到 Planner/Supervisor 路线、报告上传、真实 LLM 逐轮追问、五槽位摘要和两领域来源；原始复合主诉保持不变，TriageAgent 只接收提取后的症状主诉。安全层支持“没有呼吸困难”等明确否定表达和受控红旗筛查问句，不降低真实红旗症状的阻断要求。后端 43 条、患者端 15 条、类型检查和生产构建通过；真实浏览器使用“帮我看一下体检报告，而且我一直在咳嗽”完成复杂路由、Planner、Supervisor、图片 OCR、真实 LLM 追问和双领域结构化结果。5A-9 总状态继续保持 IN PROGRESS，待防泄漏 fast-400 重跑与 Git Freeze。

5A 的详细审计、复用边界和已知限制见 [业务闭环与分层评测差距审计](implementation/FINAL_BUSINESS_GAP_AUDIT.md)。所有 synthetic 数据和单次运行报告继续只保存在被 Git 忽略的 `output/` 或 `var/`。
