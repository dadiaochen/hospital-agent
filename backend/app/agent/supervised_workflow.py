"""由 Supervisor 接管业务执行的患者端工作流。

``FamilyHealthProductWorkflow`` 仍保留给较早的隔离测试兼容使用。本类沿用相同的
安全、确认、Tool Registry 和 Model Gateway 边界，但不会调用旧的
``preconsultation``、``chronic_care``、``health_record`` 业务节点；它会新建
运行时领域 Agent，再由有界 Supervisor 执行本次选中的角色。
"""

from __future__ import annotations

import re
from typing import Any, cast
from uuid import uuid4

from app.agent.orchestration import DeterministicBoundedSupervisor
from app.agent.orchestration_schemas import (
    ComplexityRoutingRequest,
    DomainAgentRole,
    EvalRuntimeOptions,
    OrchestrationRunResult,
)
from app.agent.product_workflow import FamilyHealthProductWorkflow, ProductWorkflowState
from app.agent.runtime_domain_agents import (
    RuntimeAgentContext,
    build_runtime_domain_agent_registry,
)
from app.agent.safety_confirmation import (
    ConfirmationTransitionRequest,
    ConfirmationState,
)
from app.agent.context_schemas import ToolEvidenceRef
from app.schemas.business import BusinessDomain, ProviderMode
from app.tools.tool_schemas import ToolResult


_PRIMARY_ROLE_BY_DOMAIN: dict[BusinessDomain, DomainAgentRole] = {
    "preconsultation": "TriageAgent",
    "chronic_care": "MedicationAgent",
    "health_record": "ReportAgent",
}


class SupervisorAgentRuntime(RuntimeAgentContext):
    """一次运行专属的能力对象，只传给本次创建的一组领域 Agent。"""

    def __init__(
        self,
        workflow: "SupervisorBusinessWorkflow",
        state: ProductWorkflowState,
        *,
        is_confirmation_run: bool,
    ) -> None:
        self.workflow = workflow
        self.state = state
        self.run_id = state["run_id"]
        self.task_id = state["task_id"]
        self.user_id = state["user_id"]
        self.member_id = state["member_id"]
        self.business_domain = state["business_domain"]
        self.input_payload = dict(state.get("input_payload", {}))
        if self.business_domain == "preconsultation":
            self.input_payload.setdefault("chief_complaint", state["user_input"])
        self.human_confirmation_granted = bool(
            state.get("human_confirmation_granted", False)
        )
        self.is_confirmation_run = is_confirmation_run
        self.primary_role: DomainAgentRole = _PRIMARY_ROLE_BY_DOMAIN[
            self.business_domain
        ]
        self._calls: list[ToolResult] = []

    def trace_cursor(self) -> int:
        return len(self._calls)

    def call_tool(
        self,
        *,
        agent_role: DomainAgentRole,
        tool_name: str,
        payload: dict[str, Any],
        step_id: str,
        allowed_tools: tuple[str, ...],
    ) -> ToolResult:
        if not step_id or tool_name not in set(allowed_tools):
            result = ToolResult.failure(
                tool_name=tool_name,
                error_type="tool_not_allowed_by_plan",
                error_message=(
                    f"tool {tool_name!r} is not allowed by plan step {step_id!r}"
                ),
                fallback_action="reject_plan_tool",
                latency_ms=0,
                run_id=self.run_id,
                agent_role=agent_role,
                member_id=self.member_id,
                tool_input=payload,
                permission_scope="plan_step",
            )
            self._calls.append(result)
            return result

        result = self.workflow._call(
            self.state,
            tool_name=tool_name,
            agent_role=agent_role,
            payload=payload,
        )
        self._calls.append(result)
        return result

    def tool_names_since(self, cursor: int) -> tuple[str, ...]:
        return tuple(result.tool_name for result in self._calls[cursor:])

    def evidence_refs_since(self, cursor: int) -> tuple[ToolEvidenceRef, ...]:
        refs: list[ToolEvidenceRef] = []
        for offset, result in enumerate(self._calls[cursor:], start=cursor + 1):
            for source in result.evidence_refs:
                refs.append(
                    ToolEvidenceRef(
                        source_id=source.source_id,
                        run_id=self.run_id,
                        member_id=self.member_id,
                        tool_name=result.tool_name,
                        tool_call_id=f"{self.run_id}:tool:{offset}",
                        success=result.success,
                        schema_valid=result.schema_valid,
                    )
                )
        return tuple(refs)

    def output_since(self, cursor: int) -> dict[str, Any]:
        calls = self._calls[cursor:]
        return {
            "tool_output_count": len(calls),
            "tool_source_ids": [
                source.source_id
                for result in calls
                for source in result.evidence_refs
            ],
        }

    def should_prepare_confirmation(self, agent_role: DomainAgentRole) -> bool:
        """只有主业务角色可以创建本任务唯一的待确认草稿。

        跨领域运行可以由多个 Agent 收集证据，但当前任务 Checkpoint 只有一个确认
        范围。因此由请求所属业务域确定主角色，其余角色仍可完成只读工作并返回证据。
        """

        return (
            not self.is_confirmation_run
            and agent_role == self.primary_role
            and not self.state.get("confirmation_request")
            and not self.state.get("errors")
            and self.state.get("status") not in {"failed", "blocked"}
        )

    def prepare_confirmation(
        self,
        *,
        agent_role: DomainAgentRole,
        action_type: str,
        tool_name: str,
        summary: str,
        payload: dict[str, Any],
    ) -> None:
        self.workflow._set_confirmation(
            self.state,
            action_type=cast(Any, action_type),
            tool_name=tool_name,
            agent_role=agent_role,
            summary=summary,
            payload=payload,
        )
        self.state["final_answer"] = {
            "refill_request": "已整理续方材料，生成续方申请草稿；提交前需要你的确认。",
            "pharmacy_option": "已查询购药候选方案，生成购药草稿；下单前需要你的确认。",
            "reminder_create": "已生成用药提醒草稿；创建前需要你的确认。",
            "consultation_request": "已整理复诊材料，生成复诊申请草稿；提交前需要你的确认。",
            "health_record": "已完成报告内容整理和来源检索，生成健康记录草稿；保存前需要你的确认。",
        }.get(action_type, "已生成待确认草稿；执行前需要你的确认。")

    def is_confirmation_target(self, agent_role: DomainAgentRole) -> bool:
        request = self.state.get("confirmation_request")
        return isinstance(request, dict) and request.get("agent_role") == agent_role

    def execute_confirmed_action(self, agent_role: DomainAgentRole) -> bool:
        """执行 Supervisor 选中 Agent 对应的受保护动作。"""

        if not self.is_confirmation_target(agent_role):
            return True
        request = self.state.get("confirmation_request")
        if not isinstance(request, dict):
            return False
        scope = self.workflow._scope_from_state(self.state)
        if scope is None:
            self.state["status"] = "blocked"
            self.state["confirmation_state"] = "BLOCKED"
            self.state.setdefault("errors", []).append("confirmation_scope_invalid")
            return False

        decision = self.workflow.safety_guard.action(
            message=" ".join(
                [
                    self.workflow._safety_message(self.state),
                    str(request.get("summary", "")),
                ]
            ),
            user_id=self.user_id,
            member_id=self.member_id,
            expected_user_id=scope.user_id,
            expected_member_id=scope.member_id,
            confirmation_state=self.state.get("confirmation_state", "DRAFT"),
            human_confirmation_present=True,
        )
        self.workflow._record_safety_decision(self.state, decision)
        transition = self.workflow.confirmation_machine.transition(
            ConfirmationTransitionRequest(
                current_state=cast(ConfirmationState, self.state.get("confirmation_state", "DRAFT")),
                action="confirm",
                scope=scope,
                current_scope=scope,
                actor_user_id=self.user_id,
                actor_member_id=self.member_id,
                human_confirmation_present=True,
                safety_decision=decision,
            )
        )
        if not transition.allowed:
            self.state["status"] = "blocked"
            self.state["confirmation_state"] = transition.state
            self.state.setdefault("errors", []).append(
                transition.failure_code or "confirmation_blocked"
            )
            return False

        self.state["confirmation_state"] = transition.state
        self.workflow._confirm(self.state)
        return self.state.get("status") == "completed"

    def set_final_answer(self, text: str) -> None:
        self.state["final_answer"] = text

    def set_triage_state(self, triage_state: dict[str, Any]) -> None:
        self.state["triage_state"] = dict(triage_state)

    def generate_triage_clarification(
        self,
        *,
        missing_slot: str,
        triage_state: dict[str, Any],
    ) -> str:
        return self.workflow.generate_triage_clarification(
            self.state,
            missing_slot=missing_slot,
            triage_state=triage_state,
        )


class SupervisorBusinessWorkflow(FamilyHealthProductWorkflow):
    """通过有界 Supervisor 执行真实业务领域 Agent。"""

    def __init__(
        self,
        db,
        *,
        supervisor: DeterministicBoundedSupervisor | None = None,
        runtime_options: EvalRuntimeOptions | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(db, **kwargs)
        self.supervisor_template = supervisor or DeterministicBoundedSupervisor()
        self.runtime_options = runtime_options or EvalRuntimeOptions(
            execution_mode="serial"
        )

    def _runtime_supervisor(
        self,
        runtime: SupervisorAgentRuntime,
    ) -> DeterministicBoundedSupervisor:
        template = self.supervisor_template
        return DeterministicBoundedSupervisor(
            router=template.router,
            planner=template.planner,
            agents=build_runtime_domain_agent_registry(runtime),
            max_supervisor_steps=template.max_supervisor_steps,
            max_role_calls=template.max_role_calls,
            max_parallelism=template.max_parallelism,
            execution_mode="serial",
            context_mode=template.context_mode,
        )

    @staticmethod
    def _initial_state(
        *,
        run_id: str,
        task_id: str,
        user_id: str,
        member_id: str,
        business_domain: BusinessDomain,
        user_input: str,
        input_payload: dict[str, Any] | None,
        provider_mode: ProviderMode,
        human_confirmation_granted: bool,
        idempotency_key: str | None,
    ) -> ProductWorkflowState:
        return {
            "run_id": run_id,
            "task_id": task_id,
            "user_id": user_id,
            "member_id": member_id,
            "business_domain": business_domain,
            "intent": business_domain,
            "user_goal": user_input,
            "user_input": user_input,
            "input_payload": dict(input_payload or {}),
            "provider_mode": provider_mode,
            "human_confirmation_granted": human_confirmation_granted,
            "idempotency_key": idempotency_key or str(uuid4()),
            "status": "created",
            "final_answer": "",
            "final_claims": [],
            "need_human_confirmation": False,
            "safety_flags": [],
            "source_refs": [],
            "tool_calls": [],
            "provider_calls": [],
            "model_call_trace": {},
            "degraded": False,
            "errors": [],
            "confirmation_request": {},
            "confirmation_result": {},
            "confirmation_state": "NONE",
            "confirmation_scope": {},
            "confirmation_draft": {},
            "safety_decisions": [],
            "final_output_safety": {},
            "final_answer_quality": {},
            "visited_nodes": [],
        }

    @staticmethod
    def _primary_role(
        business_domain: BusinessDomain,
        route: Any,
    ) -> DomainAgentRole:
        if route.target_role is not None:
            return route.target_role
        preferred = _PRIMARY_ROLE_BY_DOMAIN[business_domain]
        if preferred in route.target_roles:
            return preferred
        return route.target_roles[0]

    def _run_supervisor(
        self,
        state: ProductWorkflowState,
        *,
        is_confirmation_run: bool,
    ) -> OrchestrationRunResult:
        # business_domain 是服务端提供的唯一粗粒度路由提示。不能从请求体读取
        # Gold 或评测标签，否则会把评测答案当作运行输入，导致意图、工具和最终
        # 回答指标失真。
        # 这是编排层的唯一输入。business_domain 是服务端给的粗粒度上下文；
        # Router 仍以用户原话为主，避免前端字段直接替代意图识别。
        request = ComplexityRoutingRequest(
            task_id=state["task_id"],
            user_id=state["user_id"],
            member_id=state["member_id"],
            user_input=state["user_input"],
            intent=state["business_domain"],
        )
        preview_route = self.supervisor_template.router.route(request)
        if (
            preview_route.route_mode == "complex_cross_domain"
            and "TriageAgent" in preview_route.target_roles
        ):
            payload = dict(state.get("input_payload", {}))
            payload.setdefault("triage_mode", "symptom_assessment")
            if not payload.get("chief_complaint") and not payload.get("symptoms"):
                payload["chief_complaint"] = _triage_complaint(state["user_input"])
            state["input_payload"] = payload
        # 每次 run 新建 runtime 和三个领域 Agent，防止上一个成员的 Tool Trace、
        # 草稿或临时结果被带到下一次执行。
        runtime = SupervisorAgentRuntime(
            self,
            state,
            is_confirmation_run=is_confirmation_run,
        )
        runtime.primary_role = self._primary_role(
            state["business_domain"], preview_route
        )
        supervisor = self._runtime_supervisor(runtime)
        # 正式患者端目前故意使用 serial：运行时 Agent 共享同一份确认/Trace
        # 收集器，医疗写入和确认也必须串行。通用 Supervisor 的只读并行能力
        # 保留给隔离 runtime 后的后续实现与评测。
        result = supervisor.run(
            request,
            runtime_options=self.runtime_options.model_copy(
                update={"execution_mode": "serial"}
            ),
        )
        state["intent"] = result.route.intent
        state["orchestration_run"] = result.model_dump(mode="json")
        state["visited_nodes"].extend(
            [
                "supervisor",
                *[
                    f"domain_agent:{item.agent_role}"
                    for item in result.results
                ],
            ]
        )
        return result

    @staticmethod
    def _apply_orchestration_failure(
        state: ProductWorkflowState,
        result: OrchestrationRunResult,
    ) -> None:
        failed = next(
            (item for item in reversed(result.results) if item.status in {"failed", "blocked"}),
            None,
        )
        clarification = next(
            (item for item in result.results if item.status == "needs_clarification"),
            None,
        )
        if clarification is not None:
            triage_state = clarification.facts.get("triage_state")
            if isinstance(triage_state, dict):
                state["triage_state"] = dict(triage_state)
            state["status"] = "needs_clarification"
            missing_slot = clarification.missing_information[0]
            if not state.get("final_answer"):
                state["final_answer"] = {
                    "chief_complaint": "请描述最主要的不适或症状；系统只做症状整理和就医准备，不作诊断。",
                    "onset_time": "这些不适最早大约从什么时候开始？",
                    "duration": "每次大约持续多久，是间歇出现还是一直存在？",
                    "severity": "目前程度如何？可描述对活动的影响，或按 0～10 分表示。",
                    "associated_symptoms": "是否还伴有其他不适？如果没有，请直接回答“没有”。",
                    "report_text_or_image": "请上传需要解读的 PDF 或报告图片，收到文件后再开始解析。",
                }.get(missing_slot, "请补充预问诊所需信息后再继续。")
            return
        if failed is not None or not result.completed:
            state["status"] = "failed"
            state["degraded"] = True
            reason = (
                failed.failure_reason
                if failed is not None
                else result.termination_reason
            )
            state.setdefault("errors", []).append(str(reason))
            state["final_answer"] = (
                "当前业务 Agent 未能完成信息整理，暂未生成可执行草稿，请稍后重试或转人工处理。"
            )

    def invoke(
        self,
        *,
        run_id: str,
        task_id: str,
        user_id: str,
        member_id: str,
        business_domain: BusinessDomain,
        user_input: str,
        input_payload: dict[str, Any] | None = None,
        provider_mode: ProviderMode = "mock",
        human_confirmation_granted: bool = False,
        idempotency_key: str | None = None,
    ) -> ProductWorkflowState:
        state = self._initial_state(
            run_id=run_id,
            task_id=task_id,
            user_id=user_id,
            member_id=member_id,
            business_domain=business_domain,
            user_input=user_input,
            input_payload=input_payload,
            provider_mode=provider_mode,
            human_confirmation_granted=human_confirmation_granted,
            idempotency_key=idempotency_key,
        )
        self._safety_entry(state)
        if state.get("status") == "blocked":
            self._finalize(state)
            return state

        result = self._run_supervisor(state, is_confirmation_run=False)
        self._apply_orchestration_failure(state, result)
        if state.get("status") not in {"failed", "needs_clarification"}:
            self._safety_review(state)
        self._finalize(state)
        return state

    def resume_confirmation(
        self,
        state: ProductWorkflowState,
        *,
        run_id: str,
        human_confirmation_granted: bool = True,
    ) -> ProductWorkflowState:
        resumed = cast(ProductWorkflowState, dict(state))
        resumed["run_id"] = run_id
        resumed["human_confirmation_granted"] = human_confirmation_granted
        resumed["status"] = "running"
        resumed["final_answer"] = ""
        resumed["final_claims"] = []
        resumed["errors"] = []
        resumed["tool_calls"] = []
        resumed["provider_calls"] = []
        resumed["model_call_trace"] = {}
        resumed["visited_nodes"] = []
        resumed["confirmation_result"] = {}
        if not human_confirmation_granted:
            resumed["status"] = "needs_confirmation"
            resumed["need_human_confirmation"] = True
            self._finalize(resumed)
            return resumed

        decision = self.safety_guard.request(
            message=self._safety_message(resumed),
            member_id=resumed["member_id"],
        )
        self._record_safety_decision(resumed, decision)
        if decision.blocked:
            resumed["status"] = "blocked"
            resumed["confirmation_state"] = "BLOCKED"
            resumed["final_answer"] = decision.message
            self._finalize(resumed)
            return resumed

        result = self._run_supervisor(resumed, is_confirmation_run=True)
        self._apply_orchestration_failure(resumed, result)
        self._finalize(resumed)
        return resumed

    def resume_clarification(
        self,
        state: ProductWorkflowState,
        *,
        run_id: str,
        user_input: str,
        input_payload: dict[str, Any],
    ) -> ProductWorkflowState:
        """基于 Checkpoint 中的槽位创建新的 Triage 运行，不复用 scratchpad。"""

        resumed = cast(ProductWorkflowState, dict(state))
        original_user_input = str(
            resumed.get("user_input") or resumed.get("user_goal") or user_input
        )
        resumed["run_id"] = run_id
        resumed["user_input"] = original_user_input
        resumed["user_goal"] = original_user_input
        resumed["clarification_input"] = user_input
        resumed["input_payload"] = dict(input_payload)
        resumed["human_confirmation_granted"] = False
        resumed["status"] = "running"
        resumed["final_answer"] = ""
        resumed["final_claims"] = []
        resumed["errors"] = []
        resumed["tool_calls"] = []
        resumed["provider_calls"] = []
        resumed["model_call_trace"] = {}
        resumed["visited_nodes"] = []
        resumed["confirmation_request"] = {}
        resumed["confirmation_result"] = {}
        resumed["confirmation_state"] = "NONE"
        resumed["confirmation_scope"] = {}
        resumed["confirmation_draft"] = {}
        self._safety_entry(resumed)
        if resumed.get("status") == "blocked":
            self._finalize(resumed)
            return resumed
        result = self._run_supervisor(resumed, is_confirmation_run=False)
        self._apply_orchestration_failure(resumed, result)
        if resumed.get("status") not in {"failed", "needs_clarification"}:
            self._safety_review(resumed)
        self._finalize(resumed)
        return resumed


_TRIAGE_CLAUSE_SIGNALS = (
    "症状", "不适", "咳嗽", "咳痰", "喘息", "气短", "胸痛", "头晕", "发热",
    "发烧", "头痛", "腹痛", "腹泻", "呕吐", "恶心", "心悸", "乏力",
)


def _triage_complaint(user_input: str) -> str:
    """保留带有症状信息的语句，作为结构化主诉。"""

    clauses = [item.strip() for item in re.split(r"[，。；;,.]", user_input) if item.strip()]
    symptom_clauses = [
        clause for clause in clauses if any(signal in clause for signal in _TRIAGE_CLAUSE_SIGNALS)
    ]
    normalized = [re.sub(r"^(?:而且|同时|另外|并且)", "", clause).strip() for clause in symptom_clauses]
    return "；".join(item for item in normalized if item) or user_input.strip()


__all__ = ["SupervisorAgentRuntime", "SupervisorBusinessWorkflow"]
