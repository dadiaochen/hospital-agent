"""按家庭成员隔离的报告上传、草稿确认与报告历史生命周期。"""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.exceptions import InvalidRequestError, ResourceNotFoundError
from app.models import FamilyMember, MedicalDocument
from app.models.base import new_uuid
from app.schemas.reports import (
    ReportUploadRequest,
    ReportUploadResponse,
)
from app.services.document_parser_service import DocumentParserService
from app.services.report_read_service import ReportReadService
from app.services.report_upload_storage import ReportUploadStorage


class ReportLifecycleService:
    """保存按成员隔离的已解析报告，但不生成医疗结论。"""

    def __init__(
        self,
        db: Session,
        user_id: str,
        *,
        parser: DocumentParserService | None = None,
        storage: ReportUploadStorage | None = None,
    ) -> None:
        self.db = db
        self.user_id = user_id
        self.parser = parser or DocumentParserService()
        self.storage = storage or ReportUploadStorage()
        self.reader = ReportReadService(db, user_id)

    def create_processing_upload(
        self,
        member_id: str,
        request: ReportUploadRequest,
    ) -> ReportUploadResponse:
        """保存上传任务并立即返回，耗时解析交给请求结束后的后台任务。

        这里特意不调用 ``parser.parse``。如果在 HTTP 请求中同步解析 PDF/OCR，
        用户只能一直等待，也会占住 Web 服务的工作线程。先持久化状态能让页面
        立即显示“处理中”，同时用户仍可发起独立的预问诊任务。
        """

        self._scoped_member(member_id)
        content = self._decode_content(request.content_base64)
        if request.input_type == "text" and not request.text.strip():
            raise InvalidRequestError("文本报告内容不能为空")
        if request.input_type in {"pdf", "image"} and content is None:
            raise InvalidRequestError("PDF 或图片报告必须包含文件内容")

        # ID 由服务端生成，文件名不参与路径计算，避免客户端路径穿越。
        report_id = new_uuid()
        object_uri = self.storage.save(report_id, content) if content else None
        document = MedicalDocument(
            id=report_id,
            user_id=self.user_id,
            member_id=member_id,
            document_type=request.document_type,
            title=request.title,
            object_uri=object_uri,
            # 文本或浏览器已有的 OCR 文本可以先安全保存，后台解析时作为回退输入。
            source_text=(request.text or request.extracted_text).strip() or None,
            parser_provider=None,
            status="processing",
            extracted_content={
                "summary": {
                    "text": "报告已上传，正在解析。解析完成后会展示结构化指标和来源。",
                    "disclaimer": "报告解析仅做信息整理，不构成诊断或治疗建议。",
                },
                "input_type": request.input_type,
            },
            document_version="1.0",
            need_human_confirmation=False,
        )
        try:
            self.db.add(document)
            self.db.commit()
            self.db.refresh(document)
        except Exception:
            self.db.rollback()
            if object_uri is not None:
                self.storage.delete(report_id)
            raise
        return ReportUploadResponse(
            report=self.reader._summary(document),
            metric_count=0,
        )

    def process_upload(self, report_id: str) -> None:
        """解析一份已落库的报告，并把状态收口为 ready 或 failed。

        该方法由后台任务用独立 Session 调用。不要复用 HTTP 请求的 Session：
        请求结束后它会被依赖注入关闭，后台任务再使用会导致连接和事务边界混乱。
        """

        document = self.db.scalar(
            select(MedicalDocument).where(
                MedicalDocument.id == report_id,
                MedicalDocument.user_id == self.user_id,
            )
        )
        if document is None or document.status != "processing":
            return

        extracted = (
            dict(document.extracted_content)
            if isinstance(document.extracted_content, dict)
            else {}
        )
        input_type = str(extracted.get("input_type") or "text")
        try:
            content = (
                self.storage.load(document.id, document.object_uri)
                if input_type in {"pdf", "image"}
                else None
            )
            parsed = self.parser.parse(
                input_type=input_type,  # type: ignore[arg-type]
                document_type=document.document_type,
                text=document.source_text or "",
                content=content,
                extracted_text=document.source_text or "",
            )
            document.source_text = parsed.raw_text or document.source_text
            document.parser_provider = parsed.parser_version
            document.status = "ready"
            document.extracted_content = self._extracted_content(parsed)
        except Exception:
            # 原始异常不写给前端，避免泄露文件路径、OCR 细节或第三方响应。
            document.status = "failed"
            document.extracted_content = {
                "summary": {
                    "text": "报告解析失败，请检查文件是否清晰、完整后重新上传。",
                    "disclaimer": "系统没有生成诊断或治疗建议。",
                },
                "safety_notice": "如有明显不适或紧急症状，请及时联系医生或急救服务。",
                "requires_professional_review": True,
            }
        self.db.commit()

    # 保留旧方法名作为服务内部兼容入口；新的 API 路由不再同步调用解析器。
    def upload(self, member_id: str, request: ReportUploadRequest) -> ReportUploadResponse:
        response = self.create_processing_upload(member_id, request)
        self.process_upload(response.report.id)
        document = self.db.scalar(
            select(MedicalDocument).where(MedicalDocument.id == response.report.id)
        )
        if document is None:  # pragma: no cover - 防御性保护
            raise ResourceNotFoundError("medical report was not found")
        return ReportUploadResponse(
            report=self.reader._summary(document),
            metric_count=len((document.extracted_content or {}).get("metrics", [])),
        )

    def _scoped_member(self, member_id: str) -> FamilyMember:
        member = self.db.scalar(select(FamilyMember).where(
            FamilyMember.id == member_id, FamilyMember.user_id == self.user_id,
        ))
        if member is None:
            raise ResourceNotFoundError("family member was not found")
        return member

    @staticmethod
    def _decode_content(content_base64: str | None) -> bytes | None:
        if not content_base64:
            return None
        try:
            return base64.b64decode(content_base64, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise InvalidRequestError("文件内容不是有效的 Base64") from exc

    @staticmethod
    def _extracted_content(parsed: Any) -> dict[str, Any]:
        sections = [
            {"id": item.id, "title": item.title, "content": item.content}
            for item in parsed.sections
        ]
        metrics = [ReportLifecycleService._interpreted_metric(item) for item in parsed.metrics]
        flagged_count = sum(
            item["interpretation_status"] in {"above_range", "below_range"}
            for item in metrics
        )
        summary_text = f"报告中已整理出 {len(metrics)} 项指标"
        if flagged_count:
            summary_text += f"，其中 {flagged_count} 项超出报告所列参考范围"
        summary_text += "。请结合原始报告、个人情况和专业人员意见理解。"
        return {
            "summary": {"text": summary_text, "disclaimer": "这是基于报告参考范围的信息整理和通俗解释，不是诊断或治疗建议。"},
            "sections": sections, "metrics": metrics,
            "tables": [item.model_dump(mode="json") for item in parsed.tables],
            "requires_professional_review": True, "safety_notice": parsed.safety_notice,
            "parser_version": parsed.parser_version, "input_type": parsed.input_type,
        }

    @staticmethod
    def _interpreted_metric(item: Any) -> dict[str, Any]:
        reference_range = ReportLifecycleService._parse_reference_range(item.reference_display)
        status = "not_available"
        if reference_range is not None and item.value is not None:
            try:
                value = float(item.value)
            except (TypeError, ValueError):
                value = None
            if value is not None:
                if reference_range["low"] is not None and value < reference_range["low"]:
                    status = "below_range"
                elif reference_range["high"] is not None and value > reference_range["high"]:
                    status = "above_range"
                else:
                    status = "within_range"

        explanations = {
            "within_range": "该结果位于本报告提供的参考范围内；不同实验室和人群的参考范围可能不同。",
            "above_range": "该结果高于本报告提供的参考范围；单项偏高不等同于疾病结论，建议结合症状和医生意见复核。",
            "below_range": "该结果低于本报告提供的参考范围；单项偏低不等同于疾病结论，建议结合症状和医生意见复核。",
            "not_available": "报告未提供可比较的标准参考范围，当前仅展示识别到的原始数值。",
        }
        return {
            "id": item.id,
            "name": item.name,
            "value": item.value,
            "unit": item.unit,
            "reference_range": (
                {
                    "low": reference_range["low"],
                    "high": reference_range["high"],
                    "display_text": item.reference_display,
                }
                if reference_range is not None
                else None
            ),
            "interpretation_status": status,
            "trend": "unknown",
            "explanation": explanations[status],
        }

    @staticmethod
    def _parse_reference_range(display: str | None) -> dict[str, float | None] | None:
        if not display:
            return None
        matched = re.fullmatch(
            r"\s*(?P<low>[-+]?\d+(?:\.\d+)?)\s*[-~～至]\s*(?P<high>[-+]?\d+(?:\.\d+)?)\s*",
            display,
        )
        if matched is None:
            return None
        return {"low": float(matched.group("low")), "high": float(matched.group("high"))}


def process_report_upload_in_background(*, report_id: str, user_id: str) -> None:
    """FastAPI 后台任务入口：为每次解析创建并关闭独立数据库连接。"""

    db = SessionLocal()
    try:
        ReportLifecycleService(db, user_id).process_upload(report_id)
    finally:
        db.close()


__all__ = ["ReportLifecycleService", "process_report_upload_in_background"]
