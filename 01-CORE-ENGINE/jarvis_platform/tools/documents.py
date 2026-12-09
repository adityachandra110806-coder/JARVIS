"""documents: PDF / pptx / xlsx output. Libraries imported lazily."""
from __future__ import annotations

import os

from ._common import ToolError, confine, need, workspace


def _out(params: dict, ext: str) -> str:
    name = need(params, "filename")
    if not name.lower().endswith(ext):
        raise ToolError(f"filename must end with {ext}")
    path = confine(workspace(params), name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def make_pdf(params: dict) -> dict:
    title, lines = need(params, "title"), need(params, "lines", list)
    path = _out(params, ".pdf")
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
    except ImportError:
        from capabilities.documents import generate_pdf  # stdlib fallback
        data = generate_pdf(title, [str(x) for x in lines])
        with open(path, "wb") as f:
            f.write(data)
        return {"ok": True, "path": path, "engine": "capabilities", "bytes": len(data)}
    c = canvas.Canvas(path, pagesize=A4)
    y = 800
    c.setFont("Helvetica-Bold", 16); c.drawString(50, y, title); y -= 30
    c.setFont("Helvetica", 11)
    for ln in lines:
        if y < 50:
            c.showPage(); c.setFont("Helvetica", 11); y = 800
        c.drawString(50, y, str(ln)[:110]); y -= 16
    c.save()
    return {"ok": True, "path": path, "engine": "reportlab", "bytes": os.path.getsize(path)}


def make_pptx(params: dict) -> dict:
    slides = need(params, "slides", list)  # [{"title":..,"bullets":[..]}]
    path = _out(params, ".pptx")
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise ToolError("python-pptx not installed") from exc
    prs = Presentation()
    for s in slides:
        sl = prs.slides.add_slide(prs.slide_layouts[1])
        sl.shapes.title.text = str(s.get("title", ""))
        tf = sl.placeholders[1].text_frame
        tf.text = ""
        for i, b in enumerate(s.get("bullets", [])):
            (tf.paragraphs[0] if i == 0 else tf.add_paragraph()).text = str(b)
    prs.save(path)
    return {"ok": True, "path": path, "slides": len(slides)}


def make_xlsx(params: dict) -> dict:
    rows = need(params, "rows", list)  # list of lists
    path = _out(params, ".xlsx")
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise ToolError("openpyxl not installed") from exc
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(list(r))
    wb.save(path)
    return {"ok": True, "path": path, "rows": len(rows)}


TOOLS = [
    {"action": "doc_pdf", "tier": 1, "scopes": ["fs.workspace.write"], "run": make_pdf,
     "description": "Write a PDF into the workspace."},
    {"action": "doc_pptx", "tier": 1, "scopes": ["fs.workspace.write"], "run": make_pptx,
     "description": "Write a pptx deck into the workspace."},
    {"action": "doc_xlsx", "tier": 1, "scopes": ["fs.workspace.write"], "run": make_xlsx,
     "description": "Write an xlsx workbook into the workspace."},
]
