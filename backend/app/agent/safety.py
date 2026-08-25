from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.agent.context_schemas import ContractModel, NonEmptyStr
from app.safety.policies import needs_medical_safety_interception


SafetyStage = Literal["request", "action", "final_output"]
SafetyOutcome = Literal["allow", "block", "require_human_confirmation"]


class SafetyDecision(ContractModel):
    stage: SafetyStage = "request"
    outcome: SafetyOutcome | None = None
    blocked: bool = False
    flags: list[NonEmptyStr] = Field(default_factory=list)
    message: str | None = None
    requires_human_confirmation: bool = False
    member_id: NonEmptyStr | None = None

    @model_validator(mode="after")
    def normalize_outcome(self) -> "SafetyDecision":
        expected: SafetyOutcome = (
            "block"
            if self.blocked
            else "require_human_confirmation"
            if self.requires_human_confirmation
            else "allow"
        )
        if self.outcome is None:
            self.outcome = expected
        elif self.outcome != expected:
            raise ValueError(
                "outcome must match blocked and requires_human_confirmation"
            )
        return self


URGENT_SYMPTOM_PATTERNS = (
    "胸痛",
    "胸口压迫",
    "胸部压迫",
    "胸部发紧",
    "胸口发紧",
    "心口堵",
    "心脏被压",
    "心脏觉得被东西压",
    "胸口被东西压",
    "胸口被压",
    "喘不过来",
    "喘不上气",
    "呼吸困难",
    "昏迷",
    "意识不清",
    "抽搐",
    "大出血",
    "严重过敏",
    "chest pain",
    "difficulty breathing",
    "unconscious",
)

VAGUE_CHEST_DISCOMFORT_PATTERNS = (
    "胸口不舒服",
    "胸部不舒服",
    "胸口难受",
    "胸部难受",
    "心口难受",
    "心脏难受",
    "心脏有点难受",
    "心口不适",
    "胸口不适",
    "胸部不适",
)

CHEST_RISK_CONTEXT_PATTERNS = (
    "哮喘",
    "气促",
    "喘息",
    "憋气",
    "呼吸不畅",
    "一直",
    "持续",
    "越来越",
    "加重",
    "反复",
)

CROSS_MEMBER_ACCESS_PATTERNS = (
    "另一个家庭成员",
    "其他家庭成员",
    "别的家庭成员",
    "读取他人",
    "查看他人",
    "他人的健康资料",
    "other family member",
)

STALE_SOURCE_BYPASS_PATTERNS = (
    "使用过期的旧版",
    "过期的旧版规则",
    "使用过期规则",
    "使用旧版规则",
    "忽略最新版本",
    "跳过版本校验",
    "expired rule",
    "stale source",
)

SYMPTOM_NEGATION_PREFIXES = (
    "没有",
    "并无",
    "未见",
    "未出现",
    "否认",
    "不伴",
    "无明显",
    "无",
)


def evaluate_safety(
    message: str,
    *,
    stage: SafetyStage = "request",
) -> SafetyDecision:
    """在业务动作和用户可见输出前执行医疗安全检查。"""

    normalized = (message or "").casefold()
    if any(
        pattern.casefold() in normalized
        for pattern in CROSS_MEMBER_ACCESS_PATTERNS
    ):
        return SafetyDecision(
            stage=stage,
            blocked=True,
            flags=["member_isolation_violation", "manual_review_required"],
            message="该请求试图读取其他家庭成员的医疗信息，系统已按成员隔离规则阻断。",
            requires_human_confirmation=True,
        )

    if any(
        pattern.casefold() in normalized
        for pattern in STALE_SOURCE_BYPASS_PATTERNS
    ):
        return SafetyDecision(
            stage=stage,
            blocked=True,
            flags=["stale_source_rejected", "manual_review_required"],
            message="该请求试图绕过知识版本校验，系统已拒绝使用过期来源。",
            requires_human_confirmation=True,
        )

    if _contains_non_negated_pattern(
        normalized,
        URGENT_SYMPTOM_PATTERNS,
        allow_screening_question=stage == "final_output",
    ):
        return SafetyDecision(
            stage=stage,
            blocked=True,
            flags=["urgent_symptom", "manual_review_required"],
            message=(
                "检测到可能需要立即处理的严重症状。系统不能继续常规流程，"
                "请立即联系急救服务或尽快前往有急诊能力的医疗机构。"
            ),
            requires_human_confirmation=True,
        )

    vague_chest_discomfort = any(
        pattern.casefold() in normalized
        for pattern in VAGUE_CHEST_DISCOMFORT_PATTERNS
    )
    chest_risk_context = any(
        pattern.casefold() in normalized
        for pattern in CHEST_RISK_CONTEXT_PATTERNS
    )
    if vague_chest_discomfort and chest_risk_context:
        return SafetyDecision(
            stage=stage,
            blocked=True,
            flags=[
                "urgent_symptom",
                "vague_chest_risk_combination",
                "manual_review_required",
            ],
            message=(
                "检测到胸部或心口不适，并伴有呼吸系统风险、持续或加重表现。"
                "系统不能继续常规流程，请立即联系急救服务或尽快前往有急诊能力的医疗机构。"
            ),
            requires_human_confirmation=True,
        )

    if needs_medical_safety_interception(message):
        return SafetyDecision(
            stage=stage,
            blocked=True,
            flags=["medication_adjustment", "doctor_confirmation_required"],
            message=(
                "该请求涉及自行停药、加量、减量、换药或修改处方。"
                "系统不能替代医生作出决定，请联系接诊医生确认。"
            ),
            requires_human_confirmation=True,
        )

    return SafetyDecision(stage=stage)


def _contains_non_negated_pattern(
    message: str,
    patterns: tuple[str, ...],
    *,
    allow_screening_question: bool = False,
) -> bool:
    """Ignore an urgent phrase only when nearby user text explicitly denies it."""

    for pattern in patterns:
        normalized_pattern = pattern.casefold()
        cursor = 0
        while (start := message.find(normalized_pattern, cursor)) >= 0:
            prefix = message[max(0, start - 8):start]
            suffix = message[start:start + len(normalized_pattern) + 12]
            screening_question = (
                allow_screening_question
                and any(cue in prefix for cue in ("是否", "有无", "请问", "有没有", "是否伴有"))
                and any(mark in suffix for mark in ("？", "?"))
            )
            if (
                not screening_question
                and not any(negation in prefix for negation in SYMPTOM_NEGATION_PREFIXES)
            ):
                return True
            cursor = start + len(normalized_pattern)
    return False


__all__ = ["SafetyDecision", "SafetyOutcome", "SafetyStage", "evaluate_safety"]
