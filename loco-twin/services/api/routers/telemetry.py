"""
routers/telemetry.py — Historical data + Export
=================================================
Supplement §1.1 — OpenAPI spec verbatim.

GET /telemetry/{source_id}/history
  ?from_ms, ?to_ms, ?downsample_hz, ?format (json|csv)
  → Array of TelemetryFrame objects from TimescaleDB.
  If DB unavailable → 503 with clear message.

GET /telemetry/{source_id}/export
  ?from_ms, ?to_ms, ?format (pdf|csv)
  → File download (Content-Disposition: attachment).
  PDF: reportlab A4 summary report.
  CSV: flat frame data.
  413 if window > 24 hours.
"""
import csv
import io
import json
import logging
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse

from auth import require_auth
from db import fetch_history

log = logging.getLogger("api.telemetry")
router = APIRouter(tags=["Telemetry"])

_MAX_HISTORY_SPAN_MS = 72 * 3600 * 1000   # 72h
_MAX_EXPORT_SPAN_MS  = 24 * 3600 * 1000   # 24h (§1.1 — 413 if larger)
_MAX_POINTS          = 5000


# ─── History ──────────────────────────────────────────────────────────────────

@router.get(
    "/telemetry/{source_id}/history",
    summary="Historical telemetry window (supports replay)",
    description=(
        "Returns raw or down-sampled telemetry frames for the given source and time window. "
        "Maximum window: 72 hours. Use `downsample_hz=0.1` for 10-second averages from the "
        "1-minute continuous aggregate. "
        "Supplement A §1.1, §2.1 (replay buffer server-side query)."
    ),
    responses={
        200: {"description": "Array of telemetry frames"},
        503: {"description": "Database unavailable"},
    },
)
async def get_history(
    source_id:     str,
    from_ms:       int   = Query(...,  description="Start of window — Unix epoch ms"),
    to_ms:         int   = Query(...,  description="End of window — Unix epoch ms"),
    downsample_hz: float = Query(1.0, description="Output sample rate (0.1 = 10s averages)"),
    format:        str   = Query("json", enum=["json", "csv"]),
    claims:        dict  = Depends(require_auth),
):
    """
    **GET /telemetry/{source_id}/history** — Supplement §1.1

    Supports the replay feature (§2.1): the client ring buffer holds 15 minutes,
    but longer history requires this endpoint.

    - `format=json` → array of frame objects
    - `format=csv` → flat CSV with header row
    - `downsample_hz=0.1` → pre-aggregated 1-min buckets (fast for long windows)
    """
    from db import get_pool
    if get_pool() is None:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "Database unavailable",
                "hint": "Start TimescaleDB container: docker compose up db",
                "ws_fallback": "ws://localhost:8765/ws/telemetry — client ring buffer holds 900 frames (15 min)",
            },
        )

    span = to_ms - from_ms
    if span > _MAX_HISTORY_SPAN_MS:
        raise HTTPException(
            status_code=400,
            detail=f"Window too large: {span/3600000:.1f}h > 72h maximum",
        )
    if span <= 0:
        raise HTTPException(status_code=400, detail="to_ms must be greater than from_ms")

    rows = await fetch_history(source_id, from_ms, to_ms, downsample_hz, _MAX_POINTS)

    if format == "csv":
        return _to_csv_response(rows, source_id)

    # Default: JSON (serialize datetime/UUID objects)
    return {
        "source_id":    source_id,
        "from_ms":      from_ms,
        "to_ms":        to_ms,
        "count":        len(rows),
        "downsample_hz": downsample_hz,
        "frames":       [_serialize_row(r) for r in rows],
    }


# ─── Export (PDF / CSV) ───────────────────────────────────────────────────────

@router.get(
    "/telemetry/{source_id}/export",
    summary="Export mini-report (PDF or CSV)",
    description=(
        "Triggers a browser file download. "
        "PDF: A4 summary report built with ReportLab. "
        "CSV: flat frame data with header. "
        "Maximum window: 24 hours (HTTP 413 if larger). "
        "Supplement §1.1 + §4.2."
    ),
    responses={
        200: {"description": "File download"},
        413: {"description": "Window too large (max 24h)"},
        503: {"description": "Database unavailable"},
    },
)
async def export_telemetry(
    source_id: str,
    from_ms:   int = Query(...),
    to_ms:     int = Query(...),
    format:    str = Query(..., enum=["pdf", "csv"]),
    claims:    dict = Depends(require_auth),
):
    """
    **GET /telemetry/{source_id}/export** — Supplement §1.1 + §4.2

    Returns a downloadable file.
    - `format=pdf` → A4 PDF report (ReportLab)
    - `format=csv` → CSV with all extracted columns
    """
    from db import get_pool
    if get_pool() is None:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable — export requires TimescaleDB",
        )

    span = to_ms - from_ms
    if span > _MAX_EXPORT_SPAN_MS:
        raise HTTPException(
            status_code=413,
            detail=f"Window too large: {span/3600000:.1f}h > 24h maximum for export",
        )

    rows = await fetch_history(source_id, from_ms, to_ms, 1.0, _MAX_POINTS)

    if format == "csv":
        return _to_csv_response(rows, source_id, download=True)
    else:
        # PDF export
        pdf_bytes = _build_pdf(rows, source_id, from_ms, to_ms)
        filename = f"loco_report_{source_id}_{from_ms}_{to_ms}.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _serialize_row(row: dict) -> dict:
    """Convert asyncpg Row dict to JSON-serializable dict."""
    return {
        k: (v.isoformat() if hasattr(v, "isoformat") else v)
        for k, v in row.items()
        if k != "raw_frame"  # Exclude JSONB blob from history endpoint (bandwidth)
    }


def _to_csv_response(rows: list[dict], source_id: str, download: bool = False) -> Response:
    """Serialize rows to CSV string."""
    if not rows:
        csv_content = "source_id,event_time_ms,hi_value,grade,speed_kmh\n"
    else:
        output = io.StringIO()
        # Use all keys from first row (excluding raw_frame)
        keys = [k for k in rows[0].keys() if k != "raw_frame"]
        writer = csv.DictWriter(output, fieldnames=keys, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k) for k in keys})
        csv_content = output.getvalue()

    headers = {}
    if download:
        filename = f"loco_{source_id}_{int(time.time())}.csv"
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'

    return Response(
        content=csv_content,
        media_type="text/csv; charset=utf-8",
        headers=headers,
    )


def _build_pdf(rows: list[dict], source_id: str, from_ms: int, to_ms: int) -> bytes:
    """Build A4 PDF summary report using ReportLab. Supplement §4.2."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
        )
        from reportlab.lib.styles import getSampleStyleSheet
        import datetime

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4,
                                topMargin=20*mm, bottomMargin=20*mm,
                                leftMargin=20*mm, rightMargin=20*mm)
        styles = getSampleStyleSheet()
        story  = []

        # Cover
        story.append(Paragraph("loco-twin — Отчёт о состоянии локомотива", styles["Title"]))
        story.append(Spacer(1, 6*mm))
        story.append(Paragraph(f"Источник: <b>{source_id}</b>", styles["Normal"]))

        from_dt = datetime.datetime.fromtimestamp(from_ms/1000).strftime("%d.%m.%Y %H:%M:%S")
        to_dt   = datetime.datetime.fromtimestamp(to_ms  /1000).strftime("%d.%m.%Y %H:%M:%S")
        story.append(Paragraph(f"Период: {from_dt} — {to_dt}", styles["Normal"]))
        story.append(Paragraph(f"Кадров: {len(rows)}", styles["Normal"]))
        story.append(Spacer(1, 8*mm))

        # Summary stats
        if rows:
            his = [r.get("hi_value") for r in rows if r.get("hi_value") is not None]
            spd = [r.get("speed_kmh") for r in rows if r.get("speed_kmh") is not None]

            stats = [
                ["Параметр", "Минимум", "Среднее", "Максимум"],
                ["ИЗ (HI)", f"{min(his):.3f}", f"{sum(his)/len(his):.3f}", f"{max(his):.3f}"],
            ]
            if spd:
                stats.append(["Скорость (км/ч)", f"{min(spd):.1f}", f"{sum(spd)/len(spd):.1f}", f"{max(spd):.1f}"])

            # Grade distribution
            from collections import Counter
            grades = [r.get("grade", "?") for r in rows]
            grade_dist = Counter(grades)
            stats.append(["Оценки (ABCDE)", "", "", str(dict(grade_dist))])

            t = Table(stats, colWidths=[60*mm, 35*mm, 35*mm, 40*mm])
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1A3D2B")),
                ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
                ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F0F4F0"), colors.white]),
                ("GRID",       (0, 0), (-1, -1), 0.5, colors.HexColor("#CCCCCC")),
                ("FONTSIZE",   (0, 0), (-1, -1), 9),
                ("PADDING",    (0, 0), (-1, -1), 4),
            ]))
            story.append(t)
            story.append(Spacer(1, 6*mm))

            # Critical events
            critical = [r for r in rows if r.get("grade") in ("D", "E")]
            if critical:
                story.append(Paragraph("Критические события:", styles["Heading2"]))
                crit_data = [["Время (мс)", "Оценка", "ИЗ"]]
                for r in critical[:20]:
                    crit_data.append([
                        str(r.get("event_time_ms", "")),
                        str(r.get("grade", "?")),
                        f"{r.get('hi_value', 0):.3f}",
                    ])
                ct = Table(crit_data, colWidths=[70*mm, 40*mm, 60*mm])
                ct.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#3D0000")),
                    ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE",   (0, 0), (-1, -1), 8),
                    ("GRID",       (0, 0), (-1, -1), 0.5, colors.HexColor("#CCCCCC")),
                ]))
                story.append(ct)

        story.append(Spacer(1, 10*mm))
        story.append(Paragraph(
            "Документ сгенерирован системой loco-twin v2.0. "
            "Whitepaper v2.0 | JSON Schema v2.0.0",
            styles["Normal"]
        ))

        doc.build(story)
        return buf.getvalue()

    except ImportError:
        # reportlab not available — return minimal PDF stub
        return (
            b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj "
            b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj "
            b"3 0 obj<</Type/Page/MediaBox[0 0 595 842]>>endobj\n"
            b"xref\n0 4\n0000000000 65535 f\ntrailer<</Root 1 0 R>>\n%%EOF"
        )
