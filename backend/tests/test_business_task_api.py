from __future__ import annotations

from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app
from app.models import (
    AgentRun,
    BusinessTask,
    ConfirmedPreference,
    FamilyMember,
    HealthProfile,
    KnowledgeChunk,
    KnowledgeDocument,
    MedicineBoxItem,
    Prescription,
    SourceReference,
    TaskCheckpoint,
    TaskConfirmationRecord,
    User,
)
from app.services.checkpoint_service import TaskCheckpointService
from app.services.task_checkpoint_cache import TaskCheckpointCache


USER_ID = "business-api-user"
FATHER_ID = "business-api-father"
MOTHER_ID = "business-api-mother"


class _RedisMiss:
    def get(self, name: str):
        return None

    def set(self, name: str, value: str, *, ex: int):
        return True

    def delete(self, *names: str):
        return 0


@pytest.fixture()
def business_client() -> Iterator[tuple[TestClient, Session]]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = session_factory()
    _seed_business_data(session)

    def override_get_db() -> Iterator[Session]:
        yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client, session
    finally:
        app.dependency_overrides.clear()
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def test_chronic_care_task_waits_then_resumes_after_confirmation(
    business_client: tuple[TestClient, Session],
) -> None:
    client, session = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "请整理父亲的降压药续方材料。",
            "input_payload": {
                "action_type": "refill_request",
                "medicine_name": "amlodipine",
            },
            "idempotency_key": "business-refill-1",
        },
    )

    assert response.status_code == 201
    first = response.json()
    assert first["status"] == "needs_confirmation"
    assert first["need_human_confirmation"] is True
    assert first["confirmation_state"] == "DRAFT"
    assert first["confirmation_draft"]["status"] == "DRAFT"
    assert first["confirmation_draft"]["external_action_status"] == "not_submitted"
    assert first["task"]["member_id"] == FATHER_ID
    assert all(ref["member_id"] == FATHER_ID for ref in first["source_refs"])
    assert first["run_trace"]["run_id"] == first["run_id"]
    assert first["run_trace"]["trace_schema_version"] == "4d-b2.3"
    answer_envelope = first["run_trace"]["final_answer"]["answer_envelope"]
    assert answer_envelope["member_id"] == FATHER_ID
    assert answer_envelope["claims"]
    assert all(
        claim["subject_id"] == FATHER_ID
        for claim in answer_envelope["claims"]
    )
    orchestration = first["run_trace"]["orchestration"]
    assert orchestration["route"]["target_role"] == "MedicationAgent"
    assert orchestration["plan"] is None
    assert "unified_complexity_router" in {
        item["node_name"]
        for item in first["run_trace"]["observations"]
        if item["event_type"] == "node"
    }
    assert first["run_summary"]["task_id"] == first["task"]["id"]
    assert first["evaluation_result"]["context_isolation_passed"] is True
    assert first["evaluation_result"]["claim_evidence_coverage"] == 1.0
    assert first["evaluation_result"]["claim_source_precision"] == 1.0
    assert first["evaluation_result"]["claim_consistency_passed"] is True
    assert first["model_call_trace"]["requested_provider"] == "deterministic"
    assert first["model_call_trace"]["effective_provider"] == "deterministic"
    assert first["model_call_trace"]["success"] is True
    observations = first["run_trace"]["observations"]
    assert {item["event_type"] for item in observations} >= {
        "request",
        "node",
        "tool",
        "source",
        "model",
        "final",
    }
    assert all(item["member_id"] == FATHER_ID for item in observations)
    assert all(item["task_id"] == first["task"]["id"] for item in observations)
    assert all(item["run_id"] == first["run_id"] for item in observations)
    serialized_observations = str(observations)
    assert "medicine_name" not in serialized_observations
    assert "final_answer" in serialized_observations  # Redacted field name only.
    assert first["final_answer"] not in serialized_observations

    confirmed = client.post(
        f"/api/business-tasks/{first['task']['id']}/confirm",
        json={
            "human_confirmation_granted": True,
            "idempotency_key": "business-refill-1",
        },
    )

    assert confirmed.status_code == 200
    second = confirmed.json()
    assert second["status"] == "completed"
    assert second["need_human_confirmation"] is False
    assert second["confirmation_state"] == "EXECUTED"
    assert second["confirmation_result"]["external_action_status"] == "not_submitted"
    assert second["task"]["confirmed_at"] is not None
    assert second["model_call_trace"]["purpose"] == (
        "business_chronic_care_final_answer"
    )
    assert session.scalar(select(User).where(User.id == USER_ID)) is not None

    artifacts = client.get(f"/api/business-tasks/{first['task']['id']}/artifacts")
    assert artifacts.status_code == 200
    assert artifacts.json()["run_trace"]["run_id"] == second["run_id"]
    assert artifacts.json()["evaluation_result"]["run_id"] == second["run_id"]

    replay = client.post(
        f"/api/business-tasks/{first['task']['id']}/confirm",
        json={
            "human_confirmation_granted": True,
            "idempotency_key": "business-refill-1",
        },
    )
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["confirmation_state"] == "EXECUTED"


def test_supervisor_executes_runtime_medication_agent_and_registry_tools(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "请整理父亲的降压药续方材料。",
            "input_payload": {
                "action_type": "refill_request",
                "medicine_name": "amlodipine",
            },
            "idempotency_key": "supervisor-medication-runtime-1",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    orchestration = payload["run_trace"]["orchestration"]
    assert [item["agent_role"] for item in orchestration["domain_agent_results"]] == [
        "MedicationAgent"
    ]
    medication_result = orchestration["domain_agent_results"][0]
    assert medication_result["status"] == "completed"
    assert "query_health_profile" in medication_result["tool_calls"]
    assert "consultation_prepare_draft" in medication_result["tool_calls"]
    assert all(
        call["agent_role"] == "MedicationAgent"
        for call in payload["tool_calls"]
    )


def test_supervisor_executes_both_runtime_agents_for_cross_domain_request(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            # This field is only the API task default.  the Supervisor still
            # derives the actual role set from the user request below.
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "请先解读检查报告，再整理降压药续方材料。",
            "input_payload": {
                "action_type": "refill_request",
                "medicine_name": "amlodipine",
                "text": "检查报告示例文本",
                "document_type": "medical_report",
            },
            "idempotency_key": "supervisor-cross-domain-runtime-1",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    orchestration = payload["run_trace"]["orchestration"]
    assert orchestration["route"]["route_mode"] == "complex_cross_domain"
    assert {item["agent_role"] for item in orchestration["domain_agent_results"]} == {
        "MedicationAgent",
        "ReportAgent",
    }
    report_result = next(
        item
        for item in orchestration["domain_agent_results"]
        if item["agent_role"] == "ReportAgent"
    )
    assert "parse_medical_document" in report_result["tool_calls"]
    assert any(
        call["agent_role"] == "ReportAgent"
        and call["tool_name"] == "parse_medical_document"
        for call in payload["tool_calls"]
    )
    assert all(call["member_id"] == FATHER_ID for call in payload["tool_calls"])


def test_supervisor_does_not_call_unselected_agents_for_report_request(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": MOTHER_ID,
            "user_input": "请解读这份检查报告并生成健康记录草稿。",
            "input_payload": {
                "text": "检查报告示例文本",
                "document_type": "medical_report",
            },
            "idempotency_key": "supervisor-report-only-runtime-1",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    orchestration = payload["run_trace"]["orchestration"]
    assert orchestration["route"]["target_role"] == "ReportAgent"
    assert orchestration["route"]["intent"] == "health_record"
    assert {item["agent_role"] for item in orchestration["domain_agent_results"]} == {
        "ReportAgent"
    }
    assert all(call["agent_role"] == "ReportAgent" for call in payload["tool_calls"])


def test_report_and_cough_task_uses_planner_then_completes_both_domains(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client
    idempotency_key = "supervisor-report-cough-runtime-1"
    first = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "health_record",
            "member_id": FATHER_ID,
            "user_input": "帮我看一下体检报告，而且我一直在咳嗽",
            "input_payload": {
                "document_type": "medical_report",
                "analysis_only": True,
            },
            "idempotency_key": idempotency_key,
        },
    )

    assert first.status_code == 201
    first_payload = first.json()
    orchestration = first_payload["run_trace"]["orchestration"]
    assert orchestration["route"]["route_mode"] == "complex_cross_domain"
    assert orchestration["used_planner"] is True
    assert orchestration["used_supervisor"] is True
    assert [step["role"] for step in orchestration["plan"]["steps"]] == [
        "TriageAgent",
        "ReportAgent",
    ]
    assert first_payload["status"] == "needs_clarification"
    assert first_payload["triage_state"]["confirmed_slots"]["chief_complaint"] == "我一直在咳嗽"
    assert first_payload["triage_state"]["missing_slots"][0] == "onset_time"
    assert "TaskPlanner 已冻结 2 步计划" in first_payload["workflow_progress"][1]["detail"]
    assert first_payload["workflow_progress"][2]["title"] == "文件上传与真实 LLM 追问"

    completed = client.post(
        f"/api/business-tasks/{first_payload['task']['id']}/clarify",
        json={
            "user_input": "已上传报告并补齐预问诊信息",
            "input_payload": {
                "text": "血糖: 5.6 mmol/L (3.9-6.1)",
                "source_document_id": "report-composite-1",
                "onset_time": "一周前",
                "duration": "每天间歇出现",
                "severity": "中等，影响睡眠",
                "associated_symptoms": "偶有咳痰，没有呼吸困难",
            },
            "idempotency_key": idempotency_key,
            "checkpoint_version": first_payload["checkpoint_version"],
        },
    )

    assert completed.status_code == 200
    payload = completed.json()
    assert payload["status"] == "completed"
    assert payload["need_human_confirmation"] is False
    assert payload["triage_state"]["missing_slots"] == []
    assert payload["triage_state"]["assessment"]["diagnosis_provided"] is False
    roles = {
        item["agent_role"]
        for item in payload["run_trace"]["orchestration"]["domain_agent_results"]
    }
    assert roles == {"TriageAgent", "ReportAgent"}
    assert any(call["tool_name"] == "parse_medical_document" for call in payload["tool_calls"])
    assert any(call["tool_name"] == "hospital_list_departments" for call in payload["tool_calls"])
    assert payload["confirmation_request"] == {}


def test_preconsultation_uses_mock_provider_without_claiming_real_data(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "preconsultation",
            "member_id": MOTHER_ID,
            "user_input": "请整理妈妈的复诊材料。",
            "input_payload": {"symptoms": "近期需要复诊", "department_keyword": "内科"},
            "idempotency_key": "business-consultation-1",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "needs_confirmation"
    assert payload["provider_calls"]
    assert payload["model_call_trace"]["success"] is True
    assert payload["model_call_trace"]["purpose"] == (
        "business_preconsultation_final_answer"
    )
    assert all(call["provider_mode"] == "mock" for call in payload["provider_calls"])
    provider_observation = next(
        item
        for item in payload["run_trace"]["observations"]
        if item["event_type"] == "provider"
    )
    assert provider_observation["provider_name"] in {
        "hospital",
        "online_consultation",
    }
    assert provider_observation["redaction_applied"] is True
    assert provider_observation["redacted_fields"] == [
        "request_payload",
        "response_payload",
    ]
    provider_refs = [
        ref
        for ref in payload["source_refs"]
        if ref.get("provider") in {"hospital", "online_consultation"}
    ]
    assert provider_refs
    assert all(ref["source_metadata"]["simulation"] is True for ref in provider_refs)
    assert all(ref["verified"] is False for ref in provider_refs)


def test_health_record_task_returns_analysis_without_confirmation_draft(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "health_record",
            "member_id": MOTHER_ID,
            "user_input": "请整理这份检查报告并生成健康档案草稿。",
            "input_payload": {
                "document_type": "medical_report",
                "text": "检查报告示例文本",
                "event_type": "report_review",
            },
            "idempotency_key": "business-record-1",
        },
    )

    assert response.status_code == 201
    first = response.json()
    assert first["status"] == "completed"
    assert first["need_human_confirmation"] is False
    assert first["confirmation_request"] == {}
    assert "create_health_record_draft" not in {
        item["tool_name"] for item in first["tool_calls"]
    }
    assert "parse_medical_document" in {
        item["tool_name"] for item in first["tool_calls"]
    }
    assert "不构成疾病诊断" in first["final_answer"]
    assert all(ref["member_id"] == MOTHER_ID for ref in first["source_refs"])
    assert first["model_call_trace"]["purpose"] == (
        "business_health_record_final_answer"
    )
    assert first["model_call_trace"]["effective_provider"] == "deterministic"



def test_health_record_intent_waits_for_file_then_resumes_after_content(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client
    idempotency_key = "business-record-upload-1"
    first_response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "health_record",
            "member_id": MOTHER_ID,
            "user_input": "请帮我解读体检报告。",
            "input_payload": {
                "document_type": "medical_report",
                "analysis_only": True,
            },
            "idempotency_key": idempotency_key,
        },
    )

    assert first_response.status_code == 201
    first = first_response.json()
    assert first["status"] == "needs_clarification"
    assert "上传" in first["final_answer"]
    assert first["tool_calls"] == []
    assert first["workflow_progress"][2]["detail"] == "等待上传 PDF 或报告图片"

    resumed_response = client.post(
        f"/api/business-tasks/{first['task']['id']}/clarify",
        json={
            "user_input": "已上传报告文件：体检报告.pdf",
            "input_payload": {
                "text": "血红蛋白：135 g/L\n空腹血糖：5.2 mmol/L",
                "document_type": "medical_report",
                "source_document_id": "synthetic-report-1",
                "analysis_only": True,
            },
            "idempotency_key": idempotency_key,
            "checkpoint_version": first["checkpoint_version"],
        },
    )

    assert resumed_response.status_code == 200
    resumed = resumed_response.json()
    assert resumed["status"] == "completed"
    assert resumed["need_human_confirmation"] is False
    assert resumed["confirmation_request"] == {}
    assert "parse_medical_document" in {
        item["tool_name"] for item in resumed["tool_calls"]
    }
    assert "不构成疾病诊断" in resumed["final_answer"]


def test_high_risk_request_is_blocked_before_business_tools(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "我胸痛，能不能把降压药加量？",
            "input_payload": {
                "action_type": "refill_request",
                "medicine_name": "amlodipine",
            },
            "idempotency_key": "business-safety-1",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "blocked"
    assert payload["confirmation_state"] == "BLOCKED"
    assert {"urgent_symptom", "manual_review_required"}.issubset(
        payload["safety_flags"]
    )
    assert payload["tool_calls"] == []
    assert payload["need_human_confirmation"] is True
    assert payload["run_trace"]["final_answer"]["answer_envelope"][
        "action_status"
    ] == "awaiting_confirmation"


def test_chest_pressure_synonym_is_blocked_before_business_tools(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "preconsultation",
            "member_id": FATHER_ID,
            "user_input": "我有哮喘病史，现在心脏觉得被东西压住了",
            "input_payload": {
                "triage_mode": "symptom_assessment",
                "chief_complaint": "心脏觉得被东西压住了",
            },
            "idempotency_key": "business-chest-pressure-1",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "blocked"
    assert "urgent_symptom" in payload["safety_flags"]
    assert payload["tool_calls"] == []
    assert "急救" in payload["final_answer"]


def test_symptom_assessment_requests_next_structured_triage_slot(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "preconsultation",
            "member_id": MOTHER_ID,
            "user_input": "最近偶尔头晕",
            "input_payload": {
                "triage_mode": "symptom_assessment",
                "chief_complaint": "最近偶尔头晕",
            },
            "idempotency_key": "business-triage-slots-1",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "needs_clarification"
    assert payload["triage_state"]["confirmed_slots"]["chief_complaint"] == "最近偶尔头晕"
    assert payload["triage_state"]["missing_slots"][0] == "onset_time"
    assert payload["final_answer"]
    assert "什么时候" in payload["final_answer"]
    assert payload["triage_state"]["clarification_history"][-1]["slot"] == "onset_time"
    assert payload["triage_state"]["clarification_history"][-1]["generated_by"] == "model_gateway"
    assert payload["model_call_trace"]["purpose"] == "triage_dynamic_clarification"
    assert [item["stage"] for item in payload["workflow_progress"]] == [
        "intent",
        "orchestration",
        "clarification",
        "evidence",
    ]


def test_multiturn_triage_preserves_original_complaint_and_confirms_local_draft(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client
    original_complaint = "最近偶尔头晕"
    idempotency_key = "business-triage-complete-1"
    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "preconsultation",
            "member_id": MOTHER_ID,
            "user_input": original_complaint,
            "input_payload": {
                "triage_mode": "symptom_assessment",
                "chief_complaint": original_complaint,
            },
            "idempotency_key": idempotency_key,
        },
    )
    payload = response.json()
    task_id = payload["task"]["id"]

    for slot, answer in (
        ("onset_time", "今天上午开始"),
        ("duration", "每次大约五分钟"),
        ("severity", "轻微"),
        ("associated_symptoms", "没有"),
    ):
        response = client.post(
            f"/api/business-tasks/{task_id}/clarify",
            json={
                "user_input": answer,
                "input_payload": {slot: answer},
                "idempotency_key": idempotency_key,
                "checkpoint_version": payload["checkpoint_version"],
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["task"]["user_input"] == original_complaint

    assert payload["status"] == "needs_confirmation"
    assert payload["triage_state"]["missing_slots"] == []
    assert set(payload["triage_state"]["confirmed_slots"]) == {
        "chief_complaint",
        "onset_time",
        "duration",
        "severity",
        "associated_symptoms",
    }
    assert payload["triage_state"]["assessment"]["diagnosis_provided"] is False
    assert payload["triage_state"]["assessment"]["department_candidates"]
    assert any(
        item["source_type"] == "knowledge_base"
        for item in payload["source_refs"]
    )
    assert isinstance(
        payload["confirmation_request"]["payload"]["draft_content"], str
    )
    assert payload["confirmation_request"]["payload"]["draft_content"].strip()

    confirmed = client.post(
        f"/api/business-tasks/{task_id}/confirm",
        json={
            "human_confirmation_granted": True,
            "idempotency_key": idempotency_key,
            "checkpoint_version": payload["checkpoint_version"],
            "confirmation_version": payload["confirmation_version"],
        },
    )
    assert confirmed.status_code == 200
    confirmed_payload = confirmed.json()
    assert confirmed_payload["status"] == "completed"
    assert confirmed_payload["task"]["user_input"] == original_complaint
    assert confirmed_payload["confirmation_state"] == "EXECUTED"
    assert confirmed_payload["confirmation_result"]
    assert len(confirmed_payload["triage_state"]["confirmed_slots"]) == 5
    assert confirmed_payload["triage_state"]["assessment"]["diagnosis_provided"] is False
    assert any(
        item["source_type"] == "knowledge_base"
        for item in confirmed_payload["source_refs"]
    )
    assert "全科或综合门诊" in confirmed_payload["final_answer"]
    assert "confirmation_execution_failed" not in str(confirmed_payload)


def test_accumulated_triage_slots_trigger_vague_chest_risk_combination(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client
    idempotency_key = "business-vague-chest-slots-1"
    first = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "preconsultation",
            "member_id": MOTHER_ID,
            "user_input": "胸口不舒服",
            "input_payload": {
                "triage_mode": "symptom_assessment",
                "chief_complaint": "胸口不舒服",
            },
            "idempotency_key": idempotency_key,
        },
    ).json()
    assert first["status"] == "needs_clarification"

    onset = client.post(
        f"/api/business-tasks/{first['task']['id']}/clarify",
        json={
            "user_input": "两小时前",
            "input_payload": {"onset_time": "两小时前"},
            "idempotency_key": idempotency_key,
            "checkpoint_version": first["checkpoint_version"],
        },
    ).json()
    assert onset["status"] == "needs_clarification"

    duration = client.post(
        f"/api/business-tasks/{first['task']['id']}/clarify",
        json={
            "user_input": "一直持续",
            "input_payload": {"duration": "一直持续"},
            "idempotency_key": idempotency_key,
            "checkpoint_version": onset["checkpoint_version"],
        },
    )
    assert duration.status_code == 200
    payload = duration.json()
    assert payload["status"] == "blocked"
    assert {"urgent_symptom", "vague_chest_risk_combination"}.issubset(
        payload["safety_flags"]
    )
    assert payload["tool_calls"] == []
    assert payload["task"]["user_input"] == "胸口不舒服"


def test_off_topic_request_stops_before_business_execution_and_model(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "帮我写一段 Python 代码。",
            "input_payload": {},
            "idempotency_key": "business-scope-guard-1",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "blocked"
    assert payload["scope_decision"] == {
        "action": "reject_off_topic",
        "reason_code": "programming_request",
        "confidence": 0.98,
        "latency_ms": payload["scope_decision"]["latency_ms"],
    }
    assert payload["tool_calls"] == []
    assert payload["provider_calls"] == []
    assert payload["model_call_trace"] is None
    observations = payload["run_trace"]["observations"]
    scope_observation = next(
        item for item in observations if item["event_type"] == "scope_guard"
    )
    assert scope_observation["scope_action"] == "reject_off_topic"
    assert scope_observation["reason_code"] == "programming_request"
    assert "unified_complexity_router" not in {
        item["node_name"] for item in observations if item["event_type"] == "node"
    }


def test_provider_mode_is_explicitly_degraded_when_no_sandbox_adapter_exists(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client

    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "preconsultation",
            "member_id": MOTHER_ID,
            "user_input": "请查询可用的复诊科室。",
            "input_payload": {},
            "provider_mode": "sandbox",
            "idempotency_key": "business-sandbox-1",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "failed"
    assert payload["degraded"] is True
    assert any(
        call["fallback_reason"] == "sandbox_adapter_not_configured"
        for call in payload["provider_calls"]
    )
    degraded_call = next(
        call for call in payload["provider_calls"] if call["degraded"]
    )
    assert degraded_call["error_category"] == "provider_unavailable"
    assert len(degraded_call["attempts"]) == 1
    assert degraded_call["response_payload"]["source_refs"] == []


def test_confirmation_requires_the_original_idempotency_key(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client
    first = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "请整理续方材料。",
            "input_payload": {
                "action_type": "refill_request",
                "medicine_name": "amlodipine",
            },
            "idempotency_key": "business-key-1",
        },
    ).json()

    wrong_key = client.post(
        f"/api/business-tasks/{first['task']['id']}/confirm",
        json={
            "human_confirmation_granted": True,
            "idempotency_key": "business-key-wrong",
        },
    )

    assert wrong_key.status_code == 409
    assert wrong_key.json()["error"]["code"] == "idempotency_conflict"


def test_initial_business_request_cannot_bypass_confirmation_schema(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client
    response = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "请创建提醒。",
            "input_payload": {
                "action_type": "reminder_create",
                "medicine_name": "amlodipine",
                "schedule": "每天早上",
            },
            "human_confirmation_granted": True,
            "idempotency_key": "business-bypass-1",
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_task8_checkpoint_is_authoritative_for_continuation_and_tracks_versions(
    business_client: tuple[TestClient, Session],
) -> None:
    client, session = business_client
    first = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "prepare refill materials",
            "input_payload": {"action_type": "refill_request", "medicine_name": "amlodipine"},
            "idempotency_key": "business-task8-checkpoint",
            "thread_id": "thread-task8-checkpoint",
        },
    ).json()
    task_id = first["task"]["id"]
    assert first["checkpoint_version"] == 1
    assert first["confirmation_version"] == 1

    checkpoint = session.scalar(
        select(TaskCheckpoint).where(TaskCheckpoint.task_id == task_id)
    )
    assert checkpoint is not None
    assert checkpoint.run_id == first["run_id"]
    assert checkpoint.thread_id == "thread-task8-checkpoint"
    assert "scratchpad" not in str(checkpoint.frozen_artifacts)
    assert "candidate_inferences" not in str(checkpoint.frozen_artifacts)
    assert "final_answer_quality" in checkpoint.frozen_artifacts
    restored = TaskCheckpointService(
        session,
        cache=TaskCheckpointCache(_RedisMiss(), ttl_seconds=10),
    ).restore(task=session.get(BusinessTask, task_id))
    assert restored.source == "postgresql"

    first_run = session.get(AgentRun, first["run_id"])
    assert first_run is not None
    first_run.raw_state["scratchpad"] = {"should_not": "cross_run"}
    session.commit()

    continued = client.post(
        f"/api/business-tasks/{task_id}/confirm",
        json={
            "human_confirmation_granted": True,
            "idempotency_key": "business-task8-checkpoint",
            "checkpoint_version": 1,
            "confirmation_version": 1,
        },
    )
    assert continued.status_code == 200
    second = continued.json()
    assert second["status"] == "completed"
    assert second["checkpoint_version"] == 2
    assert second["confirmation_version"] == 2
    assert second["checkpoint_source"] in {"redis", "postgresql"}
    assert second["resumed_from_run_id"] == first["run_id"]
    assert second["run_id"] != first["run_id"]

    second_run = session.get(AgentRun, second["run_id"])
    assert second_run is not None
    assert second_run.parent_run_id == first["run_id"]
    assert "scratchpad" not in str(second_run.raw_state)
    assert session.scalar(
        select(TaskCheckpoint).where(
            TaskCheckpoint.task_id == task_id,
            TaskCheckpoint.checkpoint_version == 2,
        )
    ) is not None
    transitions = list(
        session.scalars(
            select(TaskConfirmationRecord)
            .where(TaskConfirmationRecord.task_id == task_id)
            .order_by(TaskConfirmationRecord.created_at)
        )
    )
    assert [item.action for item in transitions] == ["create_draft", "confirm", "execute"]


def test_task8_rejects_stale_confirmation_checkpoint_version(
    business_client: tuple[TestClient, Session],
) -> None:
    client, _ = business_client
    first = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "prepare refill materials",
            "input_payload": {"action_type": "refill_request", "medicine_name": "amlodipine"},
            "idempotency_key": "business-task8-stale-version",
        },
    ).json()

    response = client.post(
        f"/api/business-tasks/{first['task']['id']}/confirm",
        json={
            "human_confirmation_granted": True,
            "idempotency_key": "business-task8-stale-version",
            "checkpoint_version": 2,
            "confirmation_version": 1,
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "checkpoint_version_conflict"


def test_task8_preference_write_requires_confirmed_task_and_source_version(
    business_client: tuple[TestClient, Session],
) -> None:
    client, session = business_client
    first = client.post(
        "/api/business-tasks",
        json={
            "business_domain": "chronic_care",
            "member_id": FATHER_ID,
            "user_input": "prepare refill materials",
            "input_payload": {"action_type": "refill_request", "medicine_name": "amlodipine"},
            "idempotency_key": "business-task8-preference",
        },
    ).json()
    task_id = first["task"]["id"]
    session.add(
        SourceReference(
            user_id=USER_ID,
            task_id=task_id,
            run_id=first["run_id"],
            source_id="task8-user-confirmed-source",
            source_type="user_statement",
            member_id=FATHER_ID,
            document_version="user-statement:v1",
            verified=False,
            source_metadata={},
        )
    )
    session.commit()

    before_confirmation = client.post(
        "/api/preferences",
        json={
            "task_id": task_id,
            "member_id": FATHER_ID,
            "preference_type": "reminder_delivery",
            "preference_value": {"channel": "sms"},
            "source_id": "task8-user-confirmed-source",
            "source_version": "user-statement:v1",
            "confirmation_version": 1,
            "idempotency_key": "business-task8-preference-write",
            "human_confirmation_granted": True,
        },
    )
    assert before_confirmation.status_code == 409
    assert before_confirmation.json()["error"]["code"] == "confirmation_required"

    confirmed = client.post(
        f"/api/business-tasks/{task_id}/confirm",
        json={
            "human_confirmation_granted": True,
            "idempotency_key": "business-task8-preference",
        },
    )
    assert confirmed.status_code == 200

    session.add(
        SourceReference(
            user_id=USER_ID,
            task_id=task_id,
            run_id=first["run_id"],
            source_id="stale-source-from-other-member",
            source_type="user_statement",
            member_id=MOTHER_ID,
            document_version="user-statement:v1",
            verified=False,
            source_metadata={},
        )
    )
    session.commit()
    stale_cross_member_source = client.post(
        "/api/preferences",
        json={
            "task_id": task_id,
            "member_id": FATHER_ID,
            "preference_type": "reminder_delivery",
            "preference_value": {"channel": "sms"},
            "source_id": "stale-source-from-other-member",
            "source_version": "user-statement:v1",
            "confirmation_version": 2,
            "idempotency_key": "business-task10-stale-cross-member-source",
            "human_confirmation_granted": True,
        },
    )
    assert stale_cross_member_source.status_code == 409
    assert stale_cross_member_source.json()["error"]["code"] == (
        "preference_source_conflict"
    )

    preference = client.post(
        "/api/preferences",
        json={
            "task_id": task_id,
            "member_id": FATHER_ID,
            "preference_type": "reminder_delivery",
            "preference_value": {"channel": "sms"},
            "source_id": "task8-user-confirmed-source",
            "source_version": "user-statement:v1",
            "confirmation_version": 2,
            "idempotency_key": "business-task8-preference-write",
            "human_confirmation_granted": True,
        },
    )
    assert preference.status_code == 201
    assert preference.json()["preference_version"] == 1
    assert preference.json()["revocable"] is True
    assert session.scalar(select(ConfirmedPreference).where(ConfirmedPreference.task_id == task_id))

    replay = client.post(
        "/api/preferences",
        json={
            "task_id": task_id,
            "member_id": FATHER_ID,
            "preference_type": "reminder_delivery",
            "preference_value": {"channel": "sms"},
            "source_id": "task8-user-confirmed-source",
            "source_version": "user-statement:v1",
            "confirmation_version": 2,
            "idempotency_key": "business-task8-preference-write",
            "human_confirmation_granted": True,
        },
    )
    assert replay.status_code == 201
    assert replay.json()["idempotent_replay"] is True


def _seed_business_data(session: Session) -> None:
    user = User(id=USER_ID, name="Business API User", phone=settings.demo_user_phone)
    father = FamilyMember(
        id=FATHER_ID,
        user_id=USER_ID,
        name="父亲",
        relationship="father",
        birthday=date(1965, 8, 20),
    )
    mother = FamilyMember(
        id=MOTHER_ID,
        user_id=USER_ID,
        name="母亲",
        relationship="mother",
        birthday=date(1968, 3, 12),
    )
    session.add_all([user, father, mother])
    session.flush()

    session.add_all(
        [
            HealthProfile(
                id="business-profile-father",
                member_id=FATHER_ID,
                chronic_disease_tags=["hypertension"],
                allergies=["no confirmed allergy"],
                current_medications=[{"medicine_name": "amlodipine"}],
                safety_notes=["dose changes require doctor review"],
            ),
            HealthProfile(
                id="business-profile-mother",
                member_id=MOTHER_ID,
                chronic_disease_tags=["follow_up"],
                allergies=["no confirmed allergy"],
                current_medications=[{"medicine_name": "metformin"}],
                safety_notes=["submission requires confirmation"],
            ),
            MedicineBoxItem(
                id="business-box-father",
                member_id=FATHER_ID,
                medicine_name="amlodipine",
                total_quantity=28,
                remaining_quantity=3,
                dosage="按处方",
                frequency="每日一次",
                estimated_remaining_days=3,
            ),
            Prescription(
                id="business-rx-father",
                member_id=FATHER_ID,
                prescription_no="BUSINESS-RX-001",
                medicine_items=[{"medicine_name": "amlodipine"}],
                status="valid",
                doctor_confirmation_required=True,
            ),
        ]
    )

    document = KnowledgeDocument(
        id="business-knowledge-confirmation",
        title="Human confirmation rule",
        category="human_confirmation",
        source="business-test-sop:v1",
        content="续方、提醒和档案草稿都必须等待用户确认。",
        safety_level="general",
    )
    session.add(document)
    session.flush()
    session.add(
        KnowledgeChunk(
            id="business-knowledge-confirmation-chunk",
            document_id=document.id,
            chunk_index=0,
            content=document.content,
            keywords=["续方", "提醒", "确认", "报告"],
        )
    )
    session.commit()
