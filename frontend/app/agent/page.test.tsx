import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import AgentPage from "@/app/agent/page";
import { MemberSwitcher } from "@/components/MemberSwitcher";
import { MemberProvider } from "@/components/providers/MemberProvider";
import { makeBusinessExecution, testMembers } from "@/lib/agentTestFixtures";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AgentPage", () => {
  it("starts with an empty state and submits a natural-language question", async () => {
    const userInput = "我爸的降压药快吃完了，帮我看看能不能续方。";
    const fetchMock = runtimeFetch(makeBusinessExecution());
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    expect(await screen.findByText("你好，想从哪件事开始？")).toBeTruthy();
    await screen.findByText("正在为：陈父");
    const submitButton = await screen.findByRole("button", { name: "开始咨询" });
    const input = screen.getByRole("textbox", { name: "输入你的问题" });
    expect(submitButton).toHaveProperty("disabled", true);

    await userEvent.click(screen.getByRole("button", { name: "用药与续方" }));
    expect(input).toHaveProperty("value", "家人的药快吃完了，帮我整理续方需要准备的信息。");
    await userEvent.clear(input);
    await userEvent.type(input, userInput);
    expect(submitButton).toHaveProperty("disabled", false);
    await userEvent.click(submitButton);

    await screen.findByText("整理结果");
    expect(screen.getAllByText(userInput).length).toBeGreaterThan(0);
    const postCall = fetchMock.mock.calls.find(
      ([, init]) => (init as RequestInit | undefined)?.method === "POST",
    );
    const body = JSON.parse(String((postCall?.[1] as RequestInit).body));
    expect(body).toMatchObject({
      member_id: "member-father",
      user_input: userInput,
      human_confirmation_granted: false,
      business_domain: "chronic_care",
    });
    expect(body.medication_name).toBeUndefined();
    expect(body.city).toBeUndefined();
  });

  it("renders a grounded answer and sends the initial unconfirmed contract", async () => {
    const execution = makeBusinessExecution();
    const fetchMock = runtimeFetch(execution);
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    await submitPrompt("我爸的降压药快吃完了，帮我看看能不能续方。");

    expect(await screen.findByText("整理结果")).toBeTruthy();
    expect(screen.getByText("信息已经整理好了")).toBeTruthy();
    expect(screen.getByText(execution.final_answer)).toBeTruthy();
    expect(screen.getByText("参考信息")).toBeTruthy();
    expect(screen.getByText("安全提示")).toBeTruthy();
    expect(screen.queryByText("DRAFT")).toBeNull();
    expect(screen.queryByText("task-3b-demo")).toBeNull();
    expect(screen.queryByText(/source_id:/)).toBeNull();
    expect(screen.getByText("请确认是否继续")).toBeTruthy();
    expect(screen.getByRole("button", { name: "确认并继续" })).toBeTruthy();
    expect(screen.queryByText(/本地草稿|外部提交|continuation run/)).toBeNull();

    const postCall = fetchMock.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === "POST");
    const body = JSON.parse(String((postCall?.[1] as RequestInit).body));
    expect(body).toMatchObject({
      member_id: "member-father",
      human_confirmation_granted: false,
      user_input: "我爸的降压药快吃完了，帮我看看能不能续方。",
    });
  });

  it("continues only after the user-readable acknowledgement", async () => {
    const initial = makeBusinessExecution({ intent: "reminder" });
    const continued = makeBusinessExecution({
      runId: "run-3b-continued",
      status: "completed",
      confirmationPresent: true,
      intent: "reminder",
      finalAnswer: "用药提醒准备已完成，未执行外部操作。",
    });
    const fetchMock = runtimeFetch(initial, continued);
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    await submitPrompt("帮我给妈妈设置每天早晚的用药提醒。");
    const confirmButton = await screen.findByRole("button", { name: "确认并继续" });
    expect(confirmButton).toHaveProperty("disabled", true);

    await userEvent.click(screen.getByRole("checkbox", { name: "确认继续" }));
    await userEvent.click(confirmButton);

    expect(await screen.findByText("用药提醒准备已完成，未执行外部操作。")).toBeTruthy();
    expect(screen.getByText("这次咨询已完成")).toBeTruthy();
    expect(screen.getByText("这次整理已经完成，可以回看这次咨询结果。")).toBeTruthy();
    expect(screen.queryByText("相关信息已经整理好，下一步需要你确认后才能继续。")).toBeNull();
    expect(screen.queryByRole("button", { name: "确认并继续" })).toBeNull();
    expect(screen.queryByText(/外部提交状态：/)).toBeNull();
    expect(screen.queryByText(/本地提醒草稿|外部系统/)).toBeNull();

    const postBodies = fetchMock.mock.calls
      .filter(([, init]) => (init as RequestInit | undefined)?.method === "POST")
      .map(([, init]) => JSON.parse(String((init as RequestInit).body)));
    expect(postBodies).toHaveLength(2);
    expect(postBodies[1].human_confirmation_granted).toBe(true);
  });

  it("clears the previous result when the selected member changes", async () => {
    const execution = makeBusinessExecution();
    vi.stubGlobal("fetch", runtimeFetch(execution));
    renderPage();

    await submitPrompt("我爸的降压药快吃完了，帮我看看能不能续方。");
    expect(await screen.findByText(execution.final_answer)).toBeTruthy();

    await userEvent.selectOptions(screen.getByLabelText("当前家庭成员"), "member-mother");
    await waitFor(() => expect(screen.queryByText(execution.final_answer)).toBeNull());
  });

  it("ignores an in-flight response after the member changes", async () => {
    const execution = makeBusinessExecution();
    let resolveRun: ((response: Response) => void) | undefined;
    const pendingRun = new Promise<Response>((resolve) => { resolveRun = resolve; });
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = requestUrl(input);
      if (url.endsWith("/api/family-members")) {
        return Promise.resolve(jsonResponse({ items: testMembers }));
      }
      if (url.endsWith("/api/business-tasks") && init?.method === "POST") {
        return pendingRun;
      }
      throw new Error(`unexpected request: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    await submitPrompt("我爸的降压药快吃完了，帮我看看能不能续方。");
    await userEvent.selectOptions(screen.getByLabelText("当前家庭成员"), "member-mother");

    await act(async () => {
      resolveRun?.(jsonResponse(execution, 201));
      await pendingRun;
    });

    expect(screen.queryByText(execution.final_answer)).toBeNull();
    expect(screen.getByText("正在为：陈母")).toBeTruthy();
  });

  it("does not offer a business confirmation after a safety block", async () => {
    const blocked = makeBusinessExecution({
      status: "blocked",
      blocked: true,
      waitingForConfirmation: false,
      finalAnswer: "该请求涉及自行加量，已停止业务执行，请联系医生。",
    });
    vi.stubGlobal("fetch", runtimeFetch(blocked));
    renderPage();

    await submitPrompt("我爸这个降压药能不能加量？");

    expect(await screen.findByText("安全提示")).toBeTruthy();
    expect(screen.getByText("这件事需要专业人员确认")).toBeTruthy();
    expect(screen.queryByText("dosage_change_request")).toBeNull();
    expect(screen.queryByRole("button", { name: "确认并继续" })).toBeNull();
  });

  it("projects internal backend answer language into a user-readable result", async () => {
    const internalAnswer = "Prepared a local refill result from sources: health_profiles, prescriptions, medicine_box_items. No hospital, purchase, payment, or reminder action was submitted.";
    vi.stubGlobal("fetch", runtimeFetch(makeBusinessExecution({
      finalAnswer: internalAnswer,
      degraded: true,
    })));
    renderPage();

    await submitPrompt("请帮我整理父亲最近的用药记录");

    expect(await screen.findByText("本次回答生成发生降级，系统没有把内部结果作为医疗答复展示。请稍后重试或联系人工服务。")).toBeTruthy();
    expect(screen.queryByText(internalAnswer)).toBeNull();
    expect(screen.queryByText(/Prepared a local|No hospital, purchase/)).toBeNull();
  });

  it("shows a successful local-draft answer when backend state is not degraded", async () => {
    const completedAnswer = "已记录为本地草稿，未向外部医院、药店或通知服务提交动作。";
    vi.stubGlobal("fetch", runtimeFetch(makeBusinessExecution({
      status: "completed",
      finalAnswer: completedAnswer,
      degraded: false,
    })));
    renderPage();

    await submitPrompt("请整理一份健康记录草稿");

    expect(await screen.findByText(completedAnswer)).toBeTruthy();
    expect(screen.queryByText(/本次回答生成发生降级/)).toBeNull();
  });

  it("shows the four-stage pre-consultation flow and structured triage result", async () => {
    const execution = makeBusinessExecution({ finalAnswer: "建议先由全科门诊评估；如症状加重请及时就医。" });
    execution.task.business_domain = "preconsultation";
    execution.triage_state = {
      confirmed_slots: {
        chief_complaint: "间歇咳嗽",
        onset_time: "两天前",
        duration: "每次几分钟",
        severity: "轻微",
        associated_symptoms: "没有",
      },
      missing_slots: [],
      assessment: {
        urgency: "非急诊信息整理；如症状加重应及时就医",
        diagnosis_provided: false,
        department_candidates: [{ department: "general_medicine" }],
      },
    };
    vi.stubGlobal("fetch", runtimeFetch(execution));
    renderPage();

    await submitPrompt("我最近间歇咳嗽，想做预问诊整理。");

    expect(await screen.findByText("Agent 执行流程")).toBeTruthy();
    expect(screen.getByText("意图识别")).toBeTruthy();
    expect(screen.getByText("任务编排与 Agent 分配")).toBeTruthy();
    expect(screen.getByText("真实 LLM 追问与回答生成")).toBeTruthy();
    expect(screen.getByText("工具与 RAG 证据")).toBeTruthy();
    expect(screen.getByText("已收集的预问诊信息")).toBeTruthy();
    expect(screen.getByText("间歇咳嗽")).toBeTruthy();
    expect(screen.getByText("全科/综合门诊")).toBeTruthy();
    expect(screen.getByText("该结果来自规则与证据整理，不代表疾病诊断。")).toBeTruthy();
  });

  it("shows Planner, Supervisor, report upload, and triage for a report-plus-symptom task", async () => {
    const execution = makeBusinessExecution({
      waitingForConfirmation: false,
      finalAnswer: "这些不适最早大约从什么时候开始？",
    });
    execution.status = "needs_clarification";
    execution.task.status = "needs_clarification";
    execution.task.business_domain = "health_record";
    execution.need_human_confirmation = false;
    execution.confirmation_request = {};
    execution.triage_state = {
      confirmed_slots: { chief_complaint: "我一直在咳嗽" },
      missing_slots: ["onset_time", "duration", "severity", "associated_symptoms"],
    };
    execution.workflow_progress = [
      { stage: "intent", title: "意图识别", status: "completed", detail: "识别为 health_record，路由模式 complex_cross_domain" },
      { stage: "orchestration", title: "任务编排与 Agent 分配", status: "completed", detail: "TaskPlanner 已冻结 2 步计划（TriageAgent、ReportAgent）；Supervisor 已调度 TriageAgent" },
      { stage: "clarification", title: "文件上传与真实 LLM 追问", status: "running", detail: "等待上传报告，并继续补齐预问诊信息" },
      { stage: "evidence", title: "工具与 RAG 证据", status: "pending", detail: "补齐问诊信息后检索" },
    ];
    vi.stubGlobal("fetch", runtimeFetch(execution));
    renderPage();

    await submitPrompt("帮我看一下体检报告，而且我一直在咳嗽");

    expect(await screen.findByText(/路由模式 complex_cross_domain/)).toBeTruthy();
    expect(screen.getByText(/TaskPlanner 已冻结 2 步计划/)).toBeTruthy();
    expect(screen.getByText(/Supervisor 已调度 TriageAgent/)).toBeTruthy();
    expect(screen.getByText("文件上传与真实 LLM 追问")).toBeTruthy();
    expect(screen.getByText("请上传需要解读的报告")).toBeTruthy();
    expect(screen.getByText("预问诊追问")).toBeTruthy();
    expect(screen.getAllByText("这些不适最早大约从什么时候开始？").length).toBeGreaterThan(0);
    expect(screen.getByText("已收集的预问诊信息")).toBeTruthy();
    expect(screen.getByText("我一直在咳嗽")).toBeTruthy();
  });

  it("waits for a report file, uploads it, and shows parsed metrics without a draft confirmation", async () => {
    const awaiting = makeBusinessExecution({
      waitingForConfirmation: false,
      finalAnswer: "请上传需要解读的 PDF 或报告图片，收到文件后再开始解析。",
    });
    awaiting.status = "needs_clarification";
    awaiting.task.business_domain = "health_record";
    awaiting.task.status = "needs_clarification";
    awaiting.need_human_confirmation = false;
    awaiting.confirmation_request = {};
    awaiting.triage_state = {};
    awaiting.workflow_progress[2] = {
      stage: "clarification",
      title: "文件交互与回答生成",
      status: "running",
      detail: "等待上传 PDF 或报告图片",
    };

    const completed = makeBusinessExecution({
      status: "completed",
      waitingForConfirmation: false,
      finalAnswer: "报告文件已完成解析和结构化整理，不构成疾病诊断。",
    });
    completed.task.business_domain = "health_record";
    completed.need_human_confirmation = false;
    completed.confirmation_request = {};

    const report = {
      id: "report-upload-1",
      member_id: "member-father",
      title: "体检报告.pdf",
      document_type: "medical_report",
      status: "ready",
      reported_at: null,
      updated_at: "2026-08-25T01:00:00Z",
      document_version: "1.0",
      source_name: "medical_documents",
      metric_count: 1,
    };
    const detail = {
      report,
      summary: { text: "报告已解析为可查看的结构化指标。", disclaimer: "这是信息整理，不是诊断或治疗建议。" },
      metrics: [{
        id: "metric-1",
        name: "血红蛋白",
        value: "135",
        unit: "g/L",
        reference_range: { low: 120, high: 160, display_text: "120-160" },
        interpretation_status: "within_range",
        trend: "unknown",
        measured_at: null,
        explanation: "指标来自上传报告的结构化整理，需结合原始报告和专业人员意见。",
        source_ref: "source-report-upload-1",
      }],
      sections: [{ id: "section-1", title: "报告内容", content: "血红蛋白：135 g/L", source_ref: "source-report-upload-1" }],
      sources: [{ id: "source-report-upload-1", source_type: "medical_report", display_name: "体检报告.pdf", document_version: "1.0", page_number: 1, excerpt: "血红蛋白：135 g/L", verified: true }],
      safety: { requires_professional_review: true, notice: "请结合原始报告咨询专业人员。" },
    };

    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = requestUrl(input);
      if (url.endsWith("/api/family-members")) return Promise.resolve(jsonResponse({ items: testMembers }));
      if (url.endsWith("/api/business-tasks") && init?.method === "POST") return Promise.resolve(jsonResponse(awaiting, 201));
      if (url.endsWith("/api/family-members/member-father/reports") && init?.method === "POST") {
        return Promise.resolve(jsonResponse({ report, metric_count: 1 }, 201));
      }
      if (url.endsWith("/api/family-members/member-father/reports/report-upload-1")) {
        return Promise.resolve(jsonResponse(detail));
      }
      if (url.endsWith(`/api/business-tasks/${awaiting.task.id}/clarify`) && init?.method === "POST") {
        return Promise.resolve(jsonResponse(completed));
      }
      throw new Error(`unexpected request: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderPage();

    await submitPrompt("请帮我解读这份体检报告。");
    expect(await screen.findByText("请上传需要解读的报告")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "确认并继续" })).toBeNull();

    const file = new File(["%PDF synthetic"], "体检报告.pdf", { type: "application/pdf" });
    Object.defineProperty(file, "arrayBuffer", {
      value: async () => new TextEncoder().encode("%PDF synthetic").buffer,
    });
    await userEvent.upload(screen.getByLabelText("上传待解读报告"), file);

    expect(await screen.findByText("结构化解读")).toBeTruthy();
    expect(screen.getByText("血红蛋白")).toBeTruthy();
    expect(screen.getByText("范围内")).toBeTruthy();
    expect(screen.getByText("报告参考范围：120-160")).toBeTruthy();
    expect(screen.getByText("135 g/L")).toBeTruthy();
    expect(screen.getByRole("link", { name: "查看完整报告" }).getAttribute("href")).toBe("/reports/report-upload-1");
    expect(screen.queryByRole("button", { name: "确认并继续" })).toBeNull();

    const initialBody = JSON.parse(String((fetchMock.mock.calls.find(([input, init]) =>
      requestUrl(input).endsWith("/api/business-tasks") && (init as RequestInit | undefined)?.method === "POST",
    )?.[1] as RequestInit).body));
    expect(initialBody.input_payload).toEqual({ document_type: "medical_report", analysis_only: true });
  });
});

function renderPage() {
  render(
    <MemberProvider>
      <MemberSwitcher />
      <AgentPage />
    </MemberProvider>,
  );
}

async function submitPrompt(userInput: string) {
  await screen.findByText("正在为：陈父");
  await userEvent.type(screen.getByRole("textbox", { name: "输入你的问题" }), userInput);
  await userEvent.click(screen.getByRole("button", { name: "开始咨询" }));
}

function runtimeFetch(initial: ReturnType<typeof makeBusinessExecution>, continued?: ReturnType<typeof makeBusinessExecution>) {
  let postCount = 0;
  return vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = requestUrl(input);
    if (url.endsWith("/api/family-members")) {
      return Promise.resolve(jsonResponse({ items: testMembers }));
    }
    if (url.endsWith("/api/business-tasks") && init?.method === "POST") {
      postCount += 1;
      return Promise.resolve(jsonResponse(initial, 201));
    }
    if (url.endsWith("/confirm") && init?.method === "POST" && continued) {
      postCount += 1;
      return Promise.resolve(jsonResponse(continued, 201));
    }
    throw new Error(`unexpected request ${postCount}: ${url}`);
  });
}

function requestUrl(input: RequestInfo | URL): string {
  if (typeof input === "string") return input;
  if (input instanceof URL) return input.toString();
  return input.url;
}

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response;
}
