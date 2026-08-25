"""私有报告文件存储。

报告的 PDF/图片不适合长期塞进数据库 JSON。这里仅保存到本机或 Docker
挂载目录；数据库只保存不可直接访问的 ``object_uri`` 指针。后续接入对象
存储时，可以保持相同接口替换实现，而不影响报告生命周期服务。
"""

from __future__ import annotations

from pathlib import Path

from app.core.config import settings
from app.core.exceptions import InvalidRequestError


class ReportUploadStorage:
    """按报告 ID 保存和读取私有上传文件。"""

    _URI_PREFIX = "local-report://"

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or settings.report_upload_dir).resolve()

    def save(self, report_id: str, content: bytes) -> str:
        """原子写入文件，并返回不会暴露真实磁盘路径的内部指针。"""

        self.root.mkdir(parents=True, exist_ok=True)
        target = self._path_for(report_id)
        temporary = target.with_suffix(".uploading")
        temporary.write_bytes(content)
        temporary.replace(target)
        return self.uri_for(report_id)

    def load(self, report_id: str, object_uri: str | None) -> bytes:
        """只接受由本存储生成的 URI，避免路径穿越读取任意文件。"""

        if object_uri != self.uri_for(report_id):
            raise InvalidRequestError("报告文件存储指针无效")
        target = self._path_for(report_id)
        if not target.is_file():
            raise InvalidRequestError("报告原文件不存在，无法继续解析")
        return target.read_bytes()

    def delete(self, report_id: str) -> None:
        self._path_for(report_id).unlink(missing_ok=True)

    @classmethod
    def uri_for(cls, report_id: str) -> str:
        return f"{cls._URI_PREFIX}{report_id}"

    def _path_for(self, report_id: str) -> Path:
        # report_id 由服务端 UUID 生成，不接受客户端提供的文件名作为路径。
        return self.root / f"{report_id}.bin"


__all__ = ["ReportUploadStorage"]
