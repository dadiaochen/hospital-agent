"use client";

import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import Link from "next/link";

import { AgentRunResult } from "@/components/AgentRunResult";
import { PageHeader } from "@/components/PageHeader";
import { useMember } from "@/components/providers/MemberProvider";
import { api } from "@/lib/api/client";
import type { BusinessDomain, BusinessTaskExecution, ReportDetail } from "@/lib/api/types";
import { createIdempotencyKey } from "@/lib/idempotency";
import {
  buildReportUploadRequest,
  REPORT_FILE_ACCEPT,
  reportTextForAgent,
} from "@/lib/reportUpload";

const QUICK_PROMPTS = [
  { label: "用药与续方", text: "家人的药快吃完了，帮我整理续方需要准备的信息。" },
  { label: "复诊准备", text: "帮我整理下一次复诊前需要准备的资料。" },
  { label: "报告解读", text: "我有一份检查报告，想先了解需要关注哪些信息。" },
  { label: "健康记录", text: "帮我把最近的家庭健康情况整理成一份记录。" },
] as const;

type PendingReportUpload = {
  taskId: string;
  taskKey: string;
  checkpointVersion: number;
  memberId: string;
  reportId: string;
  documentType: string;
  fileName: string;
};

export default function AgentPage() {
  const { selectedMemberId, selectedMember } = useMember();
  const [userInput, setUserInput] = useState("");
  const [submittedInput, setSubmittedInput] = useState("");
  const [execution, setExecution] = useState<BusinessTaskExecution | null>(null);
  const [clarificationInput, setClarificationInput] = useState("");
  const [clarificationTurns, setClarificationTurns] = useState<Array<{ question: string; answer: string }>>([]);
  const [reportDetail, setReportDetail] = useState<ReportDetail | null>(null);
  const [reportFileName, setReportFileName] = useState("");
  const [pendingReport, setPendingReport] = useState<PendingReportUpload | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmationChecked, setConfirmationChecked] = useState(false);
  const startKeyRef = useRef<string | null>(null);
  const activeMemberIdRef = useRef(selectedMemberId);

  useEffect(() => {
    activeMemberIdRef.current = selectedMemberId;
    setExecution(null);
    setSubmittedInput("");
    setError(null);
    setSubmitting(false);
    setConfirmationChecked(false);
    setClarificationInput("");
    setClarificationTurns([]);
    setReportDetail(null);
    setReportFileName("");
    setPendingReport(null);
    startKeyRef.current = null;
  }, [selectedMemberId]);

  function applyQuickPrompt(prompt: string) {
    setUserInput(prompt);
    setExecution(null);
    setSubmittedInput("");
    setError(null);
    setClarificationTurns([]);
    setReportDetail(null);
    setReportFileName("");
    startKeyRef.current = null;
  }

  useEffect(() => {
    if (!pendingReport || execution?.task.id !== pendingReport.taskId) return;
    const currentPendingReport = pendingReport;

    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;

    async function waitForParsedReport() {
      try {
        // 报告解析在后端后台运行。这里短轮询状态，而不是让上传请求一直等待；
        // 因此页面上的预问诊输入框仍可继续使用。
        const detail = await api.getReportDetail(currentPendingReport.memberId, currentPendingReport.reportId);
        if (cancelled) return;
        if (detail.report.status === "processing" || detail.report.status === "uploaded") {
          retryTimer = setTimeout(() => void waitForParsedReport(), 1200);
          return;
        }
        if (detail.report.status !== "ready") {
          setPendingReport(null);
          setError("报告解析失败，请检查文件是否清晰、完整后重新上传。");
          return;
        }

        const extractedText = reportTextForAgent(detail);
        if (!extractedText) {
          setPendingReport(null);
          setError("文件已解析，但没有识别到可解读的文字或指标。请换一张更清晰的图片，或上传带文本层的 PDF。");
          return;
        }
        const result = await api.clarifyBusinessTask(currentPendingReport.taskId, {
          user_input: `已上传报告文件：${currentPendingReport.fileName}`,
          input_payload: {
            text: extractedText,
            document_type: currentPendingReport.documentType,
            source_document_id: currentPendingReport.reportId,
            analysis_only: true,
          },
          idempotency_key: currentPendingReport.taskKey,
          checkpoint_version: currentPendingReport.checkpointVersion,
        });
        if (cancelled || activeMemberIdRef.current !== currentPendingReport.memberId) return;
        setExecution(result);
        setReportDetail(detail);
        setReportFileName(currentPendingReport.fileName);
        setPendingReport(null);
      } catch (requestError) {
        if (cancelled) return;
        setPendingReport(null);
        setError(requestError instanceof Error ? requestError.message : "报告解析或续跑失败，请稍后重试");
      }
    }

    void waitForParsedReport();
    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [execution?.task.id, pendingReport]);

  async function submitRun(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedMemberId || !userInput.trim() || submitting) return;
    const requestMemberId = selectedMemberId;
    setSubmitting(true);
    setError(null);
    startKeyRef.current ??= createIdempotencyKey("run");
    try {
      const businessDomain = inferBusinessDomain(userInput);
      const result = await api.createBusinessTask({
        business_domain: businessDomain,
        member_id: requestMemberId,
        idempotency_key: startKeyRef.current,
        user_input: userInput.trim(),
        input_payload: initialInputPayload(businessDomain, userInput.trim()),
      });
      if (activeMemberIdRef.current !== requestMemberId) return;
      setExecution(result);
      setSubmittedInput(userInput.trim());
      setConfirmationChecked(false);
      setClarificationInput("");
      setClarificationTurns([]);
      setReportDetail(null);
      setReportFileName("");
      startKeyRef.current = null;
    } catch (requestError) {
      if (activeMemberIdRef.current !== requestMemberId) return;
      setError(requestError instanceof Error ? requestError.message : "Agent 运行失败，请稍后重试");
    } finally {
      if (activeMemberIdRef.current === requestMemberId) setSubmitting(false);
    }
  }

  async function confirmNextStep() {
    if (!execution || !selectedMemberId || !confirmationChecked || submitting) return;
    const requestMemberId = selectedMemberId;
    setSubmitting(true);
    setError(null);
    try {
      const result = await api.confirmBusinessTask(execution.task.id, {
        idempotency_key: execution.task.idempotency_key,
        checkpoint_version: execution.checkpoint_version,
        confirmation_version: execution.confirmation_version,
      });
      if (activeMemberIdRef.current !== requestMemberId) return;
      setExecution(result);
      setConfirmationChecked(false);
    } catch (requestError) {
      if (activeMemberIdRef.current !== requestMemberId) return;
      setError(requestError instanceof Error ? requestError.message : "确认续跑失败，请稍后重试");
    } finally {
      if (activeMemberIdRef.current === requestMemberId) setSubmitting(false);
    }
  }

  async function submitClarification() {
    if (!execution || !selectedMemberId || !clarificationInput.trim() || submitting) return;
    const missingSlot = execution.triage_state.missing_slots?.[0];
    if (!missingSlot) return;
    const requestMemberId = selectedMemberId;
    const submittedAnswer = clarificationInput.trim();
    const askedQuestion = execution.final_answer;
    setSubmitting(true);
    setError(null);
    try {
      const result = await api.clarifyBusinessTask(execution.task.id, {
        user_input: clarificationInput.trim(),
        input_payload: { [missingSlot]: clarificationInput.trim() },
        idempotency_key: execution.task.idempotency_key,
        checkpoint_version: execution.checkpoint_version,
      });
      if (activeMemberIdRef.current !== requestMemberId) return;
      setExecution(result);
      setClarificationTurns((turns) => [...turns, { question: askedQuestion, answer: submittedAnswer }]);
      setClarificationInput("");
    } catch (requestError) {
      if (activeMemberIdRef.current !== requestMemberId) return;
      setError(requestError instanceof Error ? requestError.message : "补充信息提交失败，请稍后重试");
    } finally {
      if (activeMemberIdRef.current === requestMemberId) setSubmitting(false);
    }
  }

  async function uploadReportFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || !execution || !selectedMemberId || submitting) return;
    const requestMemberId = selectedMemberId;
    setSubmitting(true);
    setError(null);
    try {
      const uploadRequest = await buildReportUploadRequest(file);
      const uploaded = await api.uploadReport(requestMemberId, uploadRequest);
      if (activeMemberIdRef.current !== requestMemberId) return;
      setReportFileName(file.name);
      // 上传接口现在只负责创建 processing 记录。解析完成后由上面的 effect
      // 继续同一 task；提交按钮会立刻恢复，用户可开始另一条预问诊。
      setPendingReport({
        taskId: execution.task.id,
        taskKey: execution.task.idempotency_key,
        checkpointVersion: execution.checkpoint_version,
        memberId: requestMemberId,
        reportId: uploaded.report.id,
        documentType: uploaded.report.document_type,
        fileName: file.name,
      });
    } catch (requestError) {
      if (activeMemberIdRef.current !== requestMemberId) return;
      setError(requestError instanceof Error ? requestError.message : "报告上传或解析失败，请稍后重试");
    } finally {
      if (activeMemberIdRef.current === requestMemberId) setSubmitting(false);
    }
  }

  const canConfirm = execution !== null && execution.status === "needs_confirmation" &&
    execution.need_human_confirmation;
  const needsClarification = execution?.status === "needs_clarification" &&
    Boolean(execution.triage_state.missing_slots?.length);
  const awaitingReportUpload = execution?.status === "needs_clarification" &&
    execution.task.business_domain === "health_record" && !reportDetail && !pendingReport;
  const reportIsProcessing = pendingReport !== null;

  return (
    <div className="grid gap-5">
      <PageHeader
        description="描述症状、用药、复诊或报告问题，我会先帮你把信息整理清楚。"
        eyebrow="AI 健康助手"
        title="今天想先处理什么？"
      >
        {selectedMember ? <span className="rounded-full bg-[#e2f3ef] px-3 py-1.5 text-sm font-semibold text-[#0f766e]">正在为：{selectedMember.name}</span> : null}
      </PageHeader>

      <section className="mx-auto flex w-full max-w-4xl flex-col overflow-hidden rounded-3xl border border-[#d9e8e2] bg-white shadow-[0_16px_45px_rgba(21,69,62,0.07)]">
        <div className="flex min-h-[360px] flex-col items-center justify-center px-6 py-14 text-center sm:px-12">
          <div aria-hidden="true" className="grid h-16 w-16 place-items-center rounded-[22px] bg-[#e2f3ef] text-xl font-black text-[#0f766e]">问</div>
          <h2 className="mt-6 text-2xl font-black tracking-tight text-[#173c38] sm:text-3xl">你好，想从哪件事开始？</h2>
          <p className="mt-3 max-w-xl text-sm leading-7 text-[#637a74] sm:text-base">
            把你关心的家庭健康问题直接告诉我，我会帮你理清信息和需要准备的内容。
          </p>
          <div className="mt-7 flex flex-wrap justify-center gap-2 text-sm text-[#4d7169]">
            {QUICK_PROMPTS.map((prompt) => (
              <button
                className="rounded-full bg-[#f0f8f5] px-3 py-1.5 transition hover:bg-[#dff3ed] disabled:cursor-not-allowed disabled:opacity-60"
                disabled={!selectedMemberId || submitting}
                key={prompt.label}
                onClick={() => applyQuickPrompt(prompt.text)}
                type="button"
              >
                {prompt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="border-t border-[#e4efeb] bg-[#fbfefd] p-4 sm:p-5">
          <form className="grid gap-3" onSubmit={submitRun}>
            <label className="grid gap-2 text-sm font-semibold text-[#31534f]">
              <span>输入你的问题</span>
              <textarea
                aria-label="输入你的问题"
                className="min-h-32 resize-y rounded-2xl border border-[#cdded8] bg-white px-4 py-3 font-normal leading-6 outline-none transition placeholder:text-[#9aada7] focus:border-[#0f766e] focus:ring-4 focus:ring-[#dff3ee] disabled:cursor-not-allowed disabled:bg-[#f3f7f5]"
                disabled={!selectedMemberId || submitting}
                maxLength={4000}
                onChange={(event) => { setUserInput(event.target.value); startKeyRef.current = null; }}
                placeholder="例如：帮我整理妈妈的复诊材料"
                required
                value={userInput}
              />
            </label>
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs leading-5 text-[#71847f]">正在为 {selectedMember?.name ?? "家庭成员"} 提供帮助</p>
              <button className="w-full rounded-xl bg-[#173c38] px-5 py-3 text-sm font-bold text-white transition hover:bg-[#0f766e] disabled:cursor-not-allowed disabled:bg-[#a8bcb7] sm:w-auto" disabled={!selectedMemberId || !userInput.trim() || submitting} type="submit">
                {submitting ? "正在整理..." : "开始咨询"}
              </button>
            </div>
          </form>
        </div>
      </section>

      {error ? <section className="rounded-2xl border border-[#fecaca] bg-[#fff8f7] p-5 text-sm text-[#9f1d18]" role="alert">{error}</section> : null}

      {execution ? (
        <div aria-label="本次咨询" className="grid gap-3">
          {submittedInput ? (
            <div className="ml-auto max-w-3xl rounded-2xl rounded-br-md bg-[#173c38] px-4 py-3 text-sm leading-6 text-white shadow-sm">
              {submittedInput}
            </div>
          ) : null}
          {clarificationTurns.map((turn, index) => (
            <div className="grid gap-2" key={`${index}-${turn.question}`}>
              <div className="mr-auto max-w-3xl rounded-2xl rounded-bl-md border border-[#cfe3dd] bg-white px-4 py-3 text-sm leading-6 text-[#31534f] shadow-sm">
                <span className="mr-2 text-xs font-bold text-[#0f766e]">AI 追问 {index + 1}</span>
                {turn.question}
              </div>
              <div className="ml-auto max-w-3xl rounded-2xl rounded-br-md bg-[#173c38] px-4 py-3 text-sm leading-6 text-white shadow-sm">
                {turn.answer}
              </div>
            </div>
          ))}
          <AgentRunResult execution={execution}>
            {reportIsProcessing ? (
              <div className="rounded-2xl border border-[#99d5ca] bg-[#f0fbf8] p-5">
                <p className="text-xs font-black uppercase tracking-[0.14em] text-[#0f766e]">报告文件</p>
                <h3 className="mt-1 font-black text-[#173c38]">报告正在后台解析</h3>
                <p className="mt-2 text-sm leading-6 text-[#52706b]">
                  {reportFileName || pendingReport?.fileName} 已上传。解析完成后会自动继续报告解读；你现在也可以继续补充下方的预问诊信息，不需要等待。
                </p>
              </div>
            ) : null}
            {awaitingReportUpload ? (
              <div className="rounded-2xl border border-[#99d5ca] bg-[#f0fbf8] p-5">
                <p className="text-xs font-black uppercase tracking-[0.14em] text-[#0f766e]">报告文件</p>
                <h3 className="mt-1 font-black text-[#173c38]">请上传需要解读的报告</h3>
                <p className="mt-3 text-sm leading-6 text-[#4d7169]">
                  支持带文本层的 PDF，以及 JPG、PNG、WebP 图片。图片会使用本地 OCR 识别；文件按当前家庭成员隔离保存。
                </p>
                <label className="mt-4 flex cursor-pointer items-center justify-center rounded-xl border border-dashed border-[#75b9ab] bg-white px-4 py-6 text-sm font-bold text-[#0f766e] hover:bg-[#f7fcfa]">
                  <input
                    accept={REPORT_FILE_ACCEPT}
                    aria-label="上传待解读报告"
                    className="sr-only"
                    disabled={submitting}
                    onChange={uploadReportFile}
                    type="file"
                  />
                  {submitting ? "正在上传并解析..." : "选择 PDF 或报告图片"}
                </label>
              </div>
            ) : null}
            {needsClarification ? (
              <div className="rounded-2xl border border-[#99d5ca] bg-[#f0fbf8] p-5">
                <p className="text-xs font-black uppercase tracking-[0.14em] text-[#0f766e]">预问诊追问</p>
                <h3 className="mt-1 font-black text-[#173c38]">请补充这一项信息</h3>
                <p className="mt-3 text-sm leading-6 text-[#4d7169]">{execution.final_answer}</p>
                <textarea
                  aria-label="补充预问诊信息"
                  className="mt-4 min-h-24 w-full rounded-xl border border-[#b9d8d1] bg-white px-3 py-2 text-sm outline-none focus:border-[#0f766e]"
                  disabled={submitting}
                  onChange={(event) => setClarificationInput(event.target.value)}
                  value={clarificationInput}
                />
                <button
                  className="mt-3 rounded-xl bg-[#0f766e] px-4 py-2.5 text-sm font-bold text-white disabled:bg-[#a8bcb7]"
                  disabled={!clarificationInput.trim() || submitting}
                  onClick={submitClarification}
                  type="button"
                >
                  {submitting ? "正在继续..." : "提交并继续"}
                </button>
              </div>
            ) : null}
            {canConfirm ? (
              <div className="rounded-2xl border border-[#f2d58a] bg-[#fffbeb] p-5">
                <p className="text-xs font-black uppercase tracking-[0.14em] text-[#b26c09]">下一步</p>
                <h3 className="mt-1 font-black text-[#713f12]">请确认是否继续</h3>
                <p className="mt-3 text-sm leading-6 text-[#785a2f]">
                  我已经把这次咨询的重点整理在上面。请先确认内容无误，再继续完成后续准备；如果需要调整，可以回到上方修改问题。
                </p>
                <label className="mt-4 flex items-start gap-2 text-sm leading-6 text-[#785a2f]">
                  <input
                    aria-label="确认继续"
                    checked={confirmationChecked}
                    className="mt-1"
                    onChange={(event) => setConfirmationChecked(event.target.checked)}
                    type="checkbox"
                  />
                  <span>我已阅读上面的整理内容，确认继续。</span>
                </label>
                <button
                  className="mt-4 rounded-xl bg-[#92400e] px-4 py-2.5 text-sm font-bold text-white disabled:bg-[#cbd5e1]"
                  disabled={!confirmationChecked || submitting}
                  onClick={confirmNextStep}
                  type="button"
                >
                  {submitting ? "正在继续..." : "确认并继续"}
                </button>
              </div>
            ) : null}
            {reportDetail ? (
              <ReportInterpretationPanel detail={reportDetail} fileName={reportFileName} />
            ) : null}
          </AgentRunResult>
        </div>
      ) : null}
    </div>
  );
}

function inferBusinessDomain(input: string): BusinessDomain {
  if (/报告|化验|检查单|检验|影像|体检|指标/.test(input)) return "health_record";
  if (/用药|药品|药物|续方|处方|药店|库存|提醒|服药|购药/.test(input)) return "chronic_care";
  return "preconsultation";
}

function initialInputPayload(
  businessDomain: BusinessDomain,
  input: string,
): Record<string, unknown> {
  if (businessDomain === "preconsultation") {
    return {
      triage_mode: "symptom_assessment",
      chief_complaint: input,
    };
  }
  if (businessDomain === "health_record") {
    return { document_type: "medical_report", analysis_only: true };
  }
  return {};
}

function ReportInterpretationPanel({
  detail,
  fileName,
}: {
  detail: ReportDetail;
  fileName: string;
}) {
  return (
    <div className="rounded-2xl border border-[#b9d8d1] bg-[#f8fcfa] p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs font-black uppercase tracking-[0.14em] text-[#0f766e]">结构化解读</p>
          <h3 className="mt-1 font-black text-[#173c38]">{fileName || detail.report.title}</h3>
        </div>
        <span className="rounded-full bg-[#e2f3ef] px-3 py-1 text-xs font-bold text-[#0f766e]">
          {detail.metrics.length} 项指标
        </span>
      </div>

      <p className="mt-4 text-sm leading-7 text-[#31534f]">{detail.summary.text}</p>

      {detail.metrics.length ? (
        <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {detail.metrics.slice(0, 12).map((metric) => (
            <div className="rounded-xl bg-white p-3" key={metric.id}>
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-bold text-[#71847f]">{metric.name}</p>
                <MetricStatusBadge status={metric.interpretation_status} />
              </div>
              <p className="mt-1 text-lg font-black text-[#173c38]">
                {metric.value ?? "未识别"}{metric.unit ? ` ${metric.unit}` : ""}
              </p>
              {metric.reference_range ? (
                <p className="mt-1 text-xs text-[#71847f]">
                  报告参考范围：{metric.reference_range.display_text}
                </p>
              ) : null}
              <p className="mt-2 text-xs leading-5 text-[#637a74]">{metric.explanation}</p>
            </div>
          ))}
        </div>
      ) : (
        <div className="mt-4 rounded-xl bg-white p-4 text-sm leading-6 text-[#637a74]">
          未识别到标准指标行，已保留报告原文分段供查看。
        </div>
      )}

      {detail.sections.length ? (
        <div className="mt-4 rounded-xl bg-white p-4">
          <p className="text-sm font-bold text-[#31534f]">识别原文</p>
          <div className="mt-2 grid gap-2">
            {detail.sections.slice(0, 4).map((section) => (
              <p className="whitespace-pre-wrap text-sm leading-6 text-[#4d625e]" key={section.id}>
                {section.content}
              </p>
            ))}
          </div>
        </div>
      ) : null}

      <div className="mt-4 flex flex-col gap-3 rounded-xl border border-[#f2d58a] bg-[#fffbeb] p-4 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm leading-6 text-[#785a2f]">
          {detail.safety.notice} {detail.summary.disclaimer}
        </p>
        <Link
          className="shrink-0 rounded-lg bg-[#173c38] px-4 py-2 text-center text-sm font-bold text-white"
          href={`/reports/${encodeURIComponent(detail.report.id)}`}
        >
          查看完整报告
        </Link>
      </div>
    </div>
  );
}

function MetricStatusBadge({ status }: { status: ReportDetail["metrics"][number]["interpretation_status"] }) {
  const labels = {
    within_range: "范围内",
    above_range: "偏高",
    below_range: "偏低",
    not_available: "待结合原报告",
  } as const;
  const className = status === "within_range"
    ? "bg-[#e8f7ed] text-[#18794e]"
    : status === "not_available"
      ? "bg-[#eef2f1] text-[#637a74]"
      : "bg-[#fff3cd] text-[#92400e]";
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${className}`}>{labels[status]}</span>;
}
