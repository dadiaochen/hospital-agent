import { StatusBadge } from "@/components/StatusBadge";
import type { BusinessTaskExecution } from "@/lib/api/types";

type AgentRunResultProps = {
  execution: BusinessTaskExecution;
  children?: React.ReactNode;
};

export function AgentRunResult({ execution, children }: AgentRunResultProps) {
  const blocked = execution.status === "blocked";
  const waitingForConfirmation = execution.status === "needs_confirmation";
  const continuationRun = Boolean(execution.resumed_from_run_id);
  const resultStatus = getResultStatus({
    blocked,
    continuationRun,
    waitingForConfirmation,
    status: execution.status,
  });

  return (
    <section className="grid gap-5 rounded-3xl border border-[#d9e8e2] bg-white p-5 shadow-[0_16px_45px_rgba(21,69,62,0.07)] sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs font-bold uppercase tracking-[0.16em] text-[#0f766e]">
            咨询结果
          </p>
          <h2 className="mt-2 text-2xl font-black tracking-tight text-[#173c38]">
            {resultStatus.title}
          </h2>
        </div>
        <StatusBadge tone={resultStatus.tone}>{resultStatus.label}</StatusBadge>
      </div>

      <div className="rounded-2xl bg-[#f3f8f6] p-5">
        <p className="text-sm font-bold text-[#31534f]">
          {execution.task.business_domain === "preconsultation" ? "预问诊建议（不作诊断）" : "整理结果"}
        </p>
        <p className="mt-3 whitespace-pre-wrap text-sm leading-7 text-[#243f3b]">
          {toUserFacingAnswer({
            answer: execution.final_answer,
            degraded: execution.degraded,
            status: execution.status,
          })}
        </p>
      </div>

      <WorkflowProgress execution={execution} />

      {execution.task.business_domain === "preconsultation" ||
      Object.keys(execution.triage_state.confirmed_slots ?? {}).length > 0 ? (
        <TriageSummary execution={execution} />
      ) : null}

      <div className="grid gap-4 lg:grid-cols-2">
        <ReferencePanel execution={execution} />
        <SafetyPanel execution={execution} />
      </div>

      {children}
    </section>
  );
}

function ReferencePanel({ execution }: { execution: BusinessTaskExecution }) {
  const toolCount = execution.tool_calls.length;
  const knowledgeCount = execution.source_refs.filter((item) => item.source_type === "knowledge_base").length;
  const referenceCount = execution.source_refs.length;
  return (
    <div className="rounded-2xl border border-[#dbe7e3] p-4">
      <h3 className="font-bold text-[#31534f]">参考信息</h3>
      {referenceCount === 0 ? (
        <p className="mt-2 text-sm leading-6 text-[#7b8d89]">这次整理暂时没有可展示的参考资料。</p>
      ) : (
        <div className="mt-3 flex flex-wrap gap-2 text-sm text-[#475569]">
          {toolCount > 0 ? (
            <span className="rounded-full bg-[#f0f8f5] px-3 py-1.5">业务工具证据 · {toolCount} 项</span>
          ) : null}
          {knowledgeCount > 0 ? (
            <span className="rounded-full bg-[#f0f8f5] px-3 py-1.5">健康知识资料 · {knowledgeCount} 项</span>
          ) : null}
          {execution.source_refs.slice(0, 4).map((source) => (
            <span className="rounded-full border border-[#dbe7e3] bg-white px-3 py-1.5" key={source.source_id}>
              {sourceTitle(source)}{source.verified ? " · 已核验" : ""}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function WorkflowProgress({ execution }: { execution: BusinessTaskExecution }) {
  if (!execution.workflow_progress?.length) return null;
  return (
    <div className="rounded-2xl border border-[#dbe7e3] p-4">
      <h3 className="font-bold text-[#31534f]">Agent 执行流程</h3>
      <div className="mt-4 grid gap-3 md:grid-cols-4">
        {execution.workflow_progress.map((item, index) => (
          <div className="rounded-xl bg-[#f6faf8] p-3" key={item.stage}>
            <div className="flex items-center gap-2">
              <span className={`grid h-6 w-6 place-items-center rounded-full text-xs font-black ${item.status === "completed" ? "bg-[#0f766e] text-white" : item.status === "running" ? "bg-[#fbbf24] text-[#713f12]" : "bg-[#e2e8f0] text-[#64748b]"}`}>
                {index + 1}
              </span>
              <p className="text-sm font-bold text-[#244944]">{item.title}</p>
            </div>
            <p className="mt-2 text-xs leading-5 text-[#637a74]">{item.detail}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

const TRIAGE_SLOT_LABELS: Record<string, string> = {
  chief_complaint: "主要不适",
  onset_time: "起病时间",
  duration: "持续时间",
  severity: "严重程度",
  associated_symptoms: "伴随症状",
};

function TriageSummary({ execution }: { execution: BusinessTaskExecution }) {
  const slots = execution.triage_state.confirmed_slots ?? {};
  const entries = Object.entries(slots).filter(([, value]) => String(value ?? "").trim());
  const assessment = execution.triage_state.assessment;
  const departments = assessment?.department_candidates ?? [];
  if (!entries.length) return null;
  return (
    <div className="rounded-2xl border border-[#b9d8d1] bg-[#f8fcfa] p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-bold text-[#244944]">已收集的预问诊信息</h3>
        <span className="rounded-full bg-[#e2f3ef] px-3 py-1 text-xs font-bold text-[#0f766e]">
          {entries.length}/5 项
        </span>
      </div>
      <dl className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {entries.map(([slot, value]) => (
          <div className="rounded-xl bg-white p-3" key={slot}>
            <dt className="text-xs font-bold text-[#71847f]">{TRIAGE_SLOT_LABELS[slot] ?? slot}</dt>
            <dd className="mt-1 text-sm leading-6 text-[#243f3b]">{String(value)}</dd>
          </div>
        ))}
      </dl>
      {assessment ? (
        <div className="mt-4 grid gap-3 border-t border-[#dbe7e3] pt-4 lg:grid-cols-2">
          <div className="rounded-xl bg-white p-3">
            <p className="text-xs font-bold text-[#71847f]">就医紧急度建议</p>
            <p className="mt-1 text-sm leading-6 text-[#243f3b]">{assessment.urgency}</p>
            <p className="mt-2 text-xs leading-5 text-[#8a6a36]">该结果来自规则与证据整理，不代表疾病诊断。</p>
          </div>
          <div className="rounded-xl bg-white p-3">
            <p className="text-xs font-bold text-[#71847f]">科室候选</p>
            <div className="mt-2 flex flex-wrap gap-2">
              {departments.length ? departments.map((item, index) => (
                <span className="rounded-full bg-[#eaf5f1] px-3 py-1 text-sm text-[#31534f]" key={`${item.department}-${index}`}>
                  {departmentLabel(item.department)}
                </span>
              )) : <span className="text-sm text-[#637a74]">由接诊医生或医院进一步分诊</span>}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function departmentLabel(value?: string): string {
  return {
    general_medicine: "全科/综合门诊",
    specialist_review: "专科复核",
  }[value ?? ""] ?? value ?? "待分诊";
}

function sourceTitle(source: BusinessTaskExecution["source_refs"][number]): string {
  const title = source.source_metadata?.title;
  if (typeof title === "string" && title.trim()) return title;
  if (source.source_type === "knowledge_base") return "RAG 医疗安全知识";
  if (source.source_type === "structured_database") return "家庭健康档案";
  return "业务证据";
}

function SafetyPanel({ execution }: { execution: BusinessTaskExecution }) {
  const blocked = execution.status === "blocked";
  const waitingForConfirmation = execution.status === "needs_confirmation";
  return (
    <div className={`rounded-2xl border p-4 ${blocked ? "border-[#fecaca] bg-[#fff8f7]" : "border-[#fde68a] bg-[#fffbeb]"}`}>
      <h3 className="font-bold text-[#713f12]">安全提示</h3>
      <p className="mt-2 text-sm leading-6 text-[#785a2f]">
        {blocked
          ? "这条请求已由安全规则暂停。若存在胸部压迫、呼吸困难等严重不适，请立即联系急救服务或尽快前往急诊。"
          : waitingForConfirmation
            ? "相关信息已经整理好，下一步需要你确认后才能继续。"
            : execution.status === "completed"
              ? "这次整理已经完成，可以回看这次咨询结果。"
            : "本次整理没有发现需要额外确认的事项。"}
      </p>
    </div>
  );
}

export function toUserFacingAnswer({
  answer,
  degraded,
  status,
}: {
  answer: string | null | undefined;
  intent?: string | null | undefined;
  degraded?: boolean;
  status?: string | null | undefined;
}): string {
  const normalizedAnswer = answer?.trim();
  if (!normalizedAnswer) return "这次没有生成可展示的内容。";

  if (degraded === true || status === "failed") {
    return "本次回答生成发生降级，系统没有把内部结果作为医疗答复展示。请稍后重试或联系人工服务。";
  }

  // The current business-task API exposes authoritative degraded/status
  // fields. Text heuristics remain only for legacy history rows that do not
  // carry those fields; normal answers may legitimately mention a local
  // draft and that no external action was submitted.
  const hasExplicitExecutionState = degraded !== undefined || status !== undefined;
  if (!hasExplicitExecutionState && containsInternalAnswerLanguage(normalizedAnswer)) {
    return "本次回答生成发生降级，系统没有把内部结果作为医疗答复展示。请稍后重试或联系人工服务。";
  }
  return normalizedAnswer;
}

function containsInternalAnswerLanguage(answer: string): boolean {
  return [
    /prepared a local .* result from sources:/i,
    /no hospital, purchase, payment, or reminder action was submitted\.?/i,
    /this request is blocked for safety/i,
    /no medication instruction or external action was generated/i,
    /\bsources?:\s*[a-z_]/i,
    /\b(?:source_id|tool_name|run_id|task_id|trace|continuation run)\b/i,
    /本地.*草稿|外部.*提交|外部系统|工具调用|执行记录|source_id|Trace/,
  ].some((pattern) => pattern.test(answer));
}

function getResultStatus({
  blocked,
  continuationRun,
  waitingForConfirmation,
  status,
}: {
  blocked: boolean;
  continuationRun: boolean;
  waitingForConfirmation: boolean;
  status: string;
}): {
  label: string;
  title: string;
  tone: "neutral" | "success" | "warning" | "danger";
} {
  if (blocked || status === "blocked") {
    return { label: "需要专业确认", title: "这件事需要专业人员确认", tone: "danger" };
  }
  if (waitingForConfirmation) {
    return { label: "等待你的确认", title: "信息已经整理好了", tone: "warning" };
  }
  if (continuationRun && status === "completed") {
    return { label: "已完成", title: "这次咨询已完成", tone: "success" };
  }
  if (status === "failed") {
    return { label: "需要重试", title: "这次没有完成整理", tone: "danger" };
  }
  if (status === "needs_clarification") {
    return { label: "等待补充", title: "还需要了解一些信息", tone: "warning" };
  }
  return { label: "已整理", title: "我已经帮你整理好了", tone: "success" };
}
