from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.dependencies import DbSession, DemoUser
from app.agent.context_schemas import RunSummary
from app.agent.eval_schemas import EvaluationResult
from app.agent.model_gateway_schemas import ModelCallTrace
from app.agent.run_trace_schemas import RunTrace
from app.schemas.business import BusinessDomain, SourceRef
from app.schemas.business_task import (
    BusinessTaskClarificationRequest,
    BusinessTaskConfirmRequest,
    BusinessTaskCreateRequest,
    BusinessTaskExecutionResponse,
    BusinessTaskListResponse,
    BusinessTaskSummaryResponse,
    SourceReferenceResponse,
)
from app.schemas.common import ApiErrorResponse
from app.services.business_task_service import BusinessTaskExecution, BusinessTaskService


router = APIRouter(prefix="/business-tasks")


def _workflow_progress(state: dict) -> list[dict[str, object]]:
    orchestration = state.get("orchestration_run")
    orchestration = orchestration if isinstance(orchestration, dict) else {}
    route = orchestration.get("route")
    route = route if isinstance(route, dict) else {}
    results = orchestration.get("results")
    results = results if isinstance(results, list) else []
    executed_roles = [
        str(item.get("agent_role"))
        for item in results
        if isinstance(item, dict) and item.get("agent_role")
    ]
    plan = orchestration.get("plan")
    plan = plan if isinstance(plan, dict) else {}
    steps = plan.get("steps")
    steps = steps if isinstance(steps, list) else []
    planned_roles = [
        str(item.get("role"))
        for item in steps
        if isinstance(item, dict) and item.get("role")
    ]
    display_roles = planned_roles or executed_roles
    route_mode = str(route.get("route_mode") or "simple_single_domain")
    intent = str(state.get("intent") or route.get("intent") or "unknown")
    model_trace = state.get("model_call_trace")
    model_trace = model_trace if isinstance(model_trace, dict) else {}
    model_ok = bool(model_trace.get("success"))
    source_count = len(state.get("source_refs", []))
    awaiting_report = (
        state.get("business_domain") == "health_record"
        and state.get("status") == "needs_clarification"
    )
    complex_route = route_mode == "complex_cross_domain"
    return [
        {
            "stage": "intent",
            "title": "意图识别",
            "status": "completed",
            "detail": f"识别为 {intent}，路由模式 {route_mode}",
        },
        {
            "stage": "orchestration",
            "title": "任务编排与 Agent 分配",
            "status": "completed" if display_roles else "running",
            "detail": (
                (
                    f"TaskPlanner 已冻结 {len(planned_roles)} 步计划（{'、'.join(planned_roles)}）；"
                    f"Supervisor 已调度 {'、'.join(executed_roles) if executed_roles else '等待中的领域 Agent'}"
                )
                if complex_route
                else "简单任务由 Router 直达：" + ("、".join(executed_roles) if executed_roles else "等待领域 Agent")
            ),
        },
        {
            "stage": "clarification",
            "title": (
                "文件上传与真实 LLM 追问"
                if awaiting_report and complex_route
                else "文件交互与回答生成"
                if state.get("business_domain") == "health_record"
                else "真实 LLM 追问与回答生成"
            ),
            "status": "running" if state.get("status") == "needs_clarification" else ("completed" if model_ok else "pending"),
            "detail": (
                "等待上传报告，并继续补齐预问诊信息"
                if awaiting_report and complex_route
                else "等待上传 PDF 或报告图片"
                if awaiting_report
                else "已通过结构化输出契约生成"
                if model_ok
                else "等待模型生成"
            ),
        },
        {
            "stage": "evidence",
            "title": "工具与 RAG 证据",
            "status": "completed" if source_count else "pending",
            "detail": f"已绑定 {source_count} 条可追溯来源" if source_count else "补齐问诊信息后检索",
        },
    ]


def _summary(task: object) -> BusinessTaskSummaryResponse:
    return BusinessTaskSummaryResponse.model_validate(task)


def _execution_response(
    execution: BusinessTaskExecution,
) -> BusinessTaskExecutionResponse:
    state = execution.state
    source_refs = [
        SourceRef.model_validate(item)
        for item in state.get("source_refs", [])
        if isinstance(item, dict)
    ]
    return BusinessTaskExecutionResponse(
        task=_summary(execution.task),
        run_id=execution.run.id if execution.run is not None else state.get("run_id"),
        final_answer=str(state.get("final_answer") or ""),
        status=str(state.get("status") or execution.task.status),
        need_human_confirmation=bool(
            state.get("need_human_confirmation", execution.task.need_human_confirmation)
        ),
        confirmation_request=state.get("confirmation_request") or {},
        confirmation_result=state.get("confirmation_result") or {},
        confirmation_state=str(state.get("confirmation_state") or "NONE"),
        confirmation_draft=state.get("confirmation_draft") or {},
        safety_flags=[str(item) for item in state.get("safety_flags", [])],
        triage_state=(
            state.get("triage_state")
            if isinstance(state.get("triage_state"), dict)
            else {}
        ),
        workflow_progress=_workflow_progress(state),
        scope_decision=(
            state.get("scope_decision")
            if isinstance(state.get("scope_decision"), dict)
            else None
        ),
        source_refs=source_refs,
        tool_calls=[item for item in state.get("tool_calls", []) if isinstance(item, dict)],
        provider_calls=[
            item for item in state.get("provider_calls", []) if isinstance(item, dict)
        ],
        model_call_trace=(
            ModelCallTrace.model_validate(state["model_call_trace"])
            if isinstance(state.get("model_call_trace"), dict)
            and state.get("model_call_trace")
            else None
        ),
        degraded=bool(state.get("degraded", execution.task.degraded)),
        run_trace=(
            RunTrace.model_validate(state["run_trace"])
            if isinstance(state.get("run_trace"), dict)
            else None
        ),
        run_summary=(
            RunSummary.model_validate(state["run_summary"])
            if isinstance(state.get("run_summary"), dict)
            else None
        ),
        evaluation_result=(
            EvaluationResult.model_validate(state["evaluation_result"])
            if isinstance(state.get("evaluation_result"), dict)
            else None
        ),
        idempotent_replay=execution.idempotent_replay,
        checkpoint_version=execution.checkpoint_version,
        confirmation_version=execution.confirmation_version,
        checkpoint_source=execution.checkpoint_source,
        resumed_from_run_id=execution.resumed_from_run_id,
        restored_source_ids=execution.restored_source_ids,
    )


@router.post(
    "",
    response_model=BusinessTaskExecutionResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        404: {"model": ApiErrorResponse},
        409: {"model": ApiErrorResponse},
        422: {"model": ApiErrorResponse},
        503: {"model": ApiErrorResponse},
    },
)
def create_business_task(
    request: BusinessTaskCreateRequest,
    db: DbSession,
    demo_user: DemoUser,
) -> BusinessTaskExecutionResponse:
    # API 层只做“HTTP DTO -> Service”的转换。路由不直接调用 Agent、数据库
    # 或 RAG，避免同一条业务规则散落在多个 endpoint 里。
    execution = BusinessTaskService(db, user_id=demo_user.id).create_task(
        business_domain=request.business_domain,
        member_id=request.member_id,
        user_input=request.user_input,
        input_payload=request.input_payload,
        idempotency_key=request.idempotency_key,
        provider_mode=request.provider_mode,
        thread_id=request.thread_id,
        human_confirmation_granted=request.human_confirmation_granted,
    )
    return _execution_response(execution)


@router.get("", response_model=BusinessTaskListResponse)
def list_business_tasks(
    db: DbSession,
    demo_user: DemoUser,
    member_id: Annotated[str | None, Query(min_length=1)] = None,
    task_status: Annotated[str | None, Query(alias="status", min_length=1)] = None,
    business_domain: BusinessDomain | None = None,
) -> BusinessTaskListResponse:
    tasks = BusinessTaskService(db, user_id=demo_user.id).list_tasks(
        member_id=member_id,
        status=task_status,
        business_domain=business_domain,
    )
    return BusinessTaskListResponse(
        items=[_summary(task) for task in tasks],
        total=len(tasks),
    )


@router.get(
    "/{task_id}/sources",
    response_model=list[SourceReferenceResponse],
    responses={404: {"model": ApiErrorResponse}},
)
def list_business_task_sources(
    task_id: str,
    db: DbSession,
    demo_user: DemoUser,
) -> list[SourceReferenceResponse]:
    sources = BusinessTaskService(db, user_id=demo_user.id).list_sources(task_id)
    return [SourceReferenceResponse.model_validate(source) for source in sources]


@router.get(
    "/{task_id}/artifacts",
    response_model=BusinessTaskExecutionResponse,
    responses={404: {"model": ApiErrorResponse}},
)
def get_business_task_artifacts(
    task_id: str,
    db: DbSession,
    demo_user: DemoUser,
) -> BusinessTaskExecutionResponse:
    execution = BusinessTaskService(db, user_id=demo_user.id).get_execution(task_id)
    return _execution_response(execution)


@router.post(
    "/{task_id}/confirm",
    response_model=BusinessTaskExecutionResponse,
    responses={
        404: {"model": ApiErrorResponse},
        409: {"model": ApiErrorResponse},
        422: {"model": ApiErrorResponse},
        503: {"model": ApiErrorResponse},
    },
)
def confirm_business_task(
    task_id: str,
    request: BusinessTaskConfirmRequest,
    db: DbSession,
    demo_user: DemoUser,
) -> BusinessTaskExecutionResponse:
    execution = BusinessTaskService(db, user_id=demo_user.id).confirm_task(
        task_id=task_id,
        idempotency_key=request.idempotency_key,
        checkpoint_version=request.checkpoint_version,
        confirmation_version=request.confirmation_version,
    )
    return _execution_response(execution)


@router.post(
    "/{task_id}/clarify",
    response_model=BusinessTaskExecutionResponse,
    responses={
        404: {"model": ApiErrorResponse},
        409: {"model": ApiErrorResponse},
        422: {"model": ApiErrorResponse},
        503: {"model": ApiErrorResponse},
    },
)
def clarify_business_task(
    task_id: str,
    request: BusinessTaskClarificationRequest,
    db: DbSession,
    demo_user: DemoUser,
) -> BusinessTaskExecutionResponse:
    execution = BusinessTaskService(db, user_id=demo_user.id).clarify_task(
        task_id=task_id,
        user_input=request.user_input,
        input_payload=request.input_payload,
        idempotency_key=request.idempotency_key,
        checkpoint_version=request.checkpoint_version,
    )
    return _execution_response(execution)


@router.get(
    "/{task_id}",
    response_model=BusinessTaskSummaryResponse,
    responses={404: {"model": ApiErrorResponse}},
)
def get_business_task(
    task_id: str,
    db: DbSession,
    demo_user: DemoUser,
) -> BusinessTaskSummaryResponse:
    task = BusinessTaskService(db, user_id=demo_user.id).get_task(task_id)
    return _summary(task)
