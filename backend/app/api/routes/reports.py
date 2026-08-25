from fastapi import APIRouter, BackgroundTasks

from app.api.dependencies import DbSession, DemoUser
from app.schemas.common import ApiErrorResponse
from app.schemas.reports import (
    ReportDetailResponse,
    ReportListResponse,
    ReportUploadRequest,
    ReportUploadResponse,
)
from app.services.report_lifecycle_service import (
    ReportLifecycleService,
    process_report_upload_in_background,
)
from app.services.report_read_service import ReportReadService


router = APIRouter(prefix="/family-members/{member_id}/reports")


@router.post("", response_model=ReportUploadResponse, status_code=201)
async def upload_report(
    member_id: str,
    payload: ReportUploadRequest,
    background_tasks: BackgroundTasks,
    db: DbSession,
    demo_user: DemoUser,
) -> ReportUploadResponse:
    # ``async`` 让路由可以尽快归还事件循环；真正的 PDF/OCR 解析是阻塞型
    # 库调用，所以交给 FastAPI 的后台线程，而不是在这里直接 ``await``。
    response = ReportLifecycleService(db, demo_user.id).create_processing_upload(
        member_id,
        payload,
    )
    background_tasks.add_task(
        process_report_upload_in_background,
        report_id=response.report.id,
        user_id=demo_user.id,
    )
    return response


@router.get(
    "",
    response_model=ReportListResponse,
    responses={404: {"model": ApiErrorResponse}},
)
def list_reports(
    member_id: str,
    db: DbSession,
    demo_user: DemoUser,
) -> ReportListResponse:
    return ReportReadService(db, demo_user.id).list_reports(member_id)


@router.get(
    "/{report_id}",
    response_model=ReportDetailResponse,
    responses={404: {"model": ApiErrorResponse}},
)
def get_report(
    member_id: str,
    report_id: str,
    db: DbSession,
    demo_user: DemoUser,
) -> ReportDetailResponse:
    return ReportReadService(db, demo_user.id).get_report(member_id, report_id)
