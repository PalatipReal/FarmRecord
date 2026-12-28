"""จัดหน้าตารางเดียวกันสำหรับ print preview, เครื่องพิมพ์ และ PDF"""
import os
import tempfile
from dataclasses import replace
from html import escape
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QFont, QPainter, QPageLayout, QPageSize, QTextDocument, QTextLength, QTextOption, QTextTable
from PySide6.QtPrintSupport import QPrinter

from app.core.validate import ValidationError


def html_text(value):
    return escape(str(value)).replace("\n", "<br>")


def report_html(report):
    parts = ["""<html><head><meta charset="utf-8"><style>
    body { font-family:Tahoma; font-size:13px; color:#111; }
    h1 { font-size:20px; margin-bottom:8px; } h2 { font-size:15px; margin-top:18px; }
    p { margin:4px 0; } th { background-color:#eeeeee; font-weight:bold; }
    td, th { padding:5px; vertical-align:top; }
    </style></head><body><h1>บันทึกกิจกรรมสวน</h1>""",
    "<p>สวน / โปรไฟล์: " + html_text(report.profile_name) + "</p>"]
    if report.owner_name:
        parts += ["<p>เจ้าของ: " + html_text(report.owner_name) + "</p>"]
    if report.scope:
        parts += ["<p>ขอบเขตผลค้นหา: " + html_text(report.scope) + "</p>"]
    parts += ["<p>สรุปทั้งรายงาน: " + html_text(report.summary) + "</p>"]
    for section in report.sections:
        parts += ['<p style="margin-top:14px"></p><table width="100%" border="1" cellspacing="0" cellpadding="5" style="border-collapse:collapse"><thead>',
                  f'<tr><th colspan="{len(section.headers)}" style="text-align:left;font-size:15px">{html_text(section.title)}</th></tr><tr>']
        parts += ["<th>" + html_text(caption) + "</th>" for caption in section.headers]
        parts += ["</tr></thead><tbody>"]
        for row in section.rows:
            parts += ["<tr>" + "".join("<td>" + html_text(cell) + "</td>" for cell in row) + "</tr>"]
        parts += ["</tbody></table>"]
    parts += ["</body></html>"]
    return "".join(parts)


def make_printer(landscape=True, pdf=False):
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setResolution(300)
    if pdf:
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageOrientation(QPageLayout.Orientation.Landscape if landscape else QPageLayout.Orientation.Portrait)
    printer.setPageMargins(QMarginsF(12, 12, 12, 12), QPageLayout.Unit.Millimeter)
    printer.setFullPage(True)
    return printer


def prepare_document(report, printer):
    # เอกสารใช้ pixel font บนหน่วย 96 dpi เพื่อให้ layout เหมือนกันทุก output device
    layout = printer.pageLayout()
    margins = layout.marginsPoints()
    rect = layout.fullRectPoints().adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
    scale = 96.0 / 72.0
    area = QRectF(rect.x() * scale, rect.y() * scale, rect.width() * scale, rect.height() * scale)
    document = QTextDocument()
    font = QFont("Tahoma")
    font.setPixelSize(13)
    document.setDefaultFont(font)
    document.setDocumentMargin(0)
    text_option = document.defaultTextOption()
    text_option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    document.setDefaultTextOption(text_option)
    document.setHtml(report_html(report))
    document.setTextWidth(area.width())
    tables = [frame for frame in document.rootFrame().childFrames() if isinstance(frame, QTextTable)]
    widths = {"เลขที่": 8, "วันที่ พ.ศ.": 15, "แปลง": 15, "น้ำ (ลิตร)": 11,
              "วัสดุที่ใช้": 70, "ปุ๋ยที่ใช้": 70, "กิจกรรม": 45,
              "ค่าใช้จ่ายอื่น (บาท)": 22, "หมายเหตุ": 30}
    for table, section in zip(tables, report.sections):
        weights = [widths.get(header, 12) for header in section.headers]
        table_format = table.format()
        table_format.setColumnWidthConstraints([QTextLength(QTextLength.Type.PercentageLength, weight * 100 / sum(weights)) for weight in weights])
        table.setFormat(table_format)
    if document.documentLayout().documentSize().width() > area.width() + 1:
        raise ValidationError("คอลัมน์กว้างเกินหน้ากระดาษ เลือกแนวนอนหรือลดคอลัมน์แล้วลองใหม่")
    return document, area


def prepare_pages(report, printer):
    pages, sections = [], []
    current_document = None
    area = None

    def trial(section, rows, previous):
        candidate = list(previous)
        if candidate and candidate[-1].title == section.title:
            candidate[-1] = replace(candidate[-1], rows=candidate[-1].rows + tuple(rows))
        else:
            candidate.append(replace(section, rows=tuple(rows)))
        document, rect = prepare_document(replace(report, sections=tuple(candidate)), printer)
        fits = document.documentLayout().documentSize().height() <= rect.height() - 26
        return candidate, document, rect, fits

    for section in report.sections:
        for row in section.rows:
            candidate, document, rect, fits = trial(section, (row,), sections)
            if fits:
                sections, current_document, area = candidate, document, rect
                continue
            # หนึ่งกิจกรรมเป็นหนึ่งแถว ย้ายทั้งแถวไปหน้าใหม่ ไม่ตัดวัสดุออกจากกัน
            fresh, fresh_document, rect, fresh_fits = trial(section, (row,), [])
            if not fresh_fits:
                raise ValidationError("ข้อมูลหนึ่งกิจกรรมยาวเกินหน้ากระดาษ ลองแนวกระดาษอื่นหรือลดรายละเอียด/หมายเหตุแล้วลองใหม่")
            if current_document is not None:
                pages.append((current_document, area))
            sections, current_document, area = fresh, fresh_document, rect
    if current_document is not None:
        pages.append((current_document, area))
    if not pages:
        raise ValidationError("ไม่มีข้อมูลกิจกรรมที่จะพิมพ์")
    return tuple(pages)


def paint_report(printer, report):
    documents = prepare_pages(report, printer)
    pages = len(documents)
    first, last = 1, pages
    if printer.printRange() == QPrinter.PrintRange.PageRange:
        first, last = max(1, printer.fromPage()), min(pages, printer.toPage() or pages)
    if first > last:
        raise ValidationError("ช่วงหน้าที่เลือกไม่มีในรายงาน")
    painter = QPainter()
    if not painter.begin(printer):
        raise ValidationError("เริ่มพิมพ์ไม่ได้ กรุณาตรวจเครื่องพิมพ์หรือตำแหน่งไฟล์")
    try:
        for number in range(first, last + 1):
            document, area = documents[number - 1]
            if number != first and not printer.newPage():
                raise ValidationError("เพิ่มหน้าพิมพ์ไม่ได้ กรุณาตรวจเครื่องพิมพ์หรือไฟล์ปลายทาง")
            painter.save()
            painter.scale(printer.resolution() / 96.0, printer.resolution() / 96.0)
            painter.translate(area.left(), area.top())
            clip = QRectF(0, 0, area.width(), area.height() - 26)
            painter.setClipRect(clip)
            context = QAbstractTextDocumentLayout.PaintContext()
            context.clip = clip
            document.documentLayout().draw(painter, context)
            painter.restore()
            painter.save()
            painter.scale(printer.resolution() / 96.0, printer.resolution() / 96.0)
            font = QFont("Tahoma")
            font.setPixelSize(11)
            painter.setFont(font)
            painter.drawText(QRectF(area.left(), area.bottom() - 20, area.width(), 20),
                             Qt.AlignmentFlag.AlignCenter, f"หน้า {number} / {pages}")
            painter.restore()
    finally:
        painter.end()
    if printer.printerState() == QPrinter.PrinterState.Error:
        raise ValidationError("ส่งรายงานไม่สำเร็จ กรุณาตรวจเครื่องพิมพ์หรือพื้นที่จัดเก็บ")
    return pages


def export_pdf(report, path, landscape=True):
    path = Path(path)
    if path.suffix.lower() != ".pdf":
        path = Path(str(path) + ".pdf")
    descriptor, temporary = tempfile.mkstemp(prefix=".farmrecord-", suffix=".pdf", dir=path.parent)
    os.close(descriptor)
    temporary = Path(temporary)
    try:
        printer = make_printer(landscape, pdf=True)
        printer.setOutputFileName(str(temporary))
        pages = paint_report(printer, report)
        with temporary.open("rb") as stream:
            if stream.read(4) != b"%PDF":
                raise ValidationError("สร้าง PDF ไม่สำเร็จ")
        os.replace(temporary, path)
        return path, pages
    finally:
        temporary.unlink(missing_ok=True)
