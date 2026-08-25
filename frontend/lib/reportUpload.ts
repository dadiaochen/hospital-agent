import type { ReportDetail, ReportUploadRequest } from "@/lib/api/types";

export const REPORT_FILE_ACCEPT = "application/pdf,image/jpeg,image/png,image/webp,.pdf,.jpg,.jpeg,.png,.webp";
export const MAX_REPORT_FILE_BYTES = 10 * 1024 * 1024;

export function isSupportedReportFile(file: File): boolean {
  return (
    file.type === "application/pdf" ||
    ["image/jpeg", "image/png", "image/webp"].includes(file.type) ||
    /\.(pdf|jpe?g|png|webp)$/i.test(file.name)
  );
}

export async function buildReportUploadRequest(file: File): Promise<ReportUploadRequest> {
  if (!isSupportedReportFile(file)) {
    throw new Error("请选择 PDF、JPG、PNG 或 WebP 报告文件。");
  }
  if (file.size > MAX_REPORT_FILE_BYTES) {
    throw new Error("报告文件不能超过 10 MB。");
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  const chunkSize = 0x8000;
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
  }
  const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
  return {
    title: file.name,
    document_type: "medical_report",
    input_type: isPdf ? "pdf" : "image",
    content_base64: btoa(binary),
  };
}

export function reportTextForAgent(detail: ReportDetail): string {
  const sections = detail.sections
    .map((section) => `${section.title}：${section.content}`)
    .filter(Boolean);
  const metrics = detail.metrics.map((metric) =>
    `${metric.name}：${metric.value ?? "未识别"}${metric.unit ?? ""}` +
    `${metric.reference_range ? `，报告参考范围 ${metric.reference_range.display_text}` : ""}` +
    `，${metric.explanation}`,
  );
  return [...sections, ...metrics].join("\n").trim();
}
