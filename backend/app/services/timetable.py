"""Instructor weekly timetable (Mon–Sun) as a branded, downloadable PDF.

The timetable merges two sources for the requested week:
  * dated class_sessions (the week's actual occurrences — includes moved
    and reschedule-pending classes; cancelled ones are excluded)
  * the instructor's active weekly pattern (class_schedules) shown as the
    "usually unchanged" fixed schedule

Branding: ChankArts logo, gold/ink palette, validity line for the exact
Mon–Sun week, generation timestamp (IST) and a reschedule notice.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import (
    Image,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.class_schedule import ClassSchedule
from app.models.enrollment import Enrollment
from app.models.instructor import Instructor
from app.models.session import ClassSession
from app.models.student import Student
from app.static_frontend import frontend_dir

GOLD = colors.HexColor("#B58A35")
GOLD_SOFT = colors.HexColor("#F3E7CD")
INK = colors.HexColor("#10110F")
TEXT_2 = colors.HexColor("#706B60")
ROW_ALT = colors.HexColor("#FBF8F1")
LINE = colors.HexColor("#E2D4B4")

_WEEKDAY_ORDER = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_ACTIVE_STATUSES = ("scheduled", "completed", "rescheduling_required")


def monday_of(week: Optional[str]) -> date:
    """Monday of the week containing `week` (YYYY-MM-DD); default = today's week."""
    if week:
        try:
            d = date.fromisoformat(week)
        except ValueError:
            raise ValueError("week must be YYYY-MM-DD")
        return d - timedelta(days=d.weekday())
    today = date.today()
    return today - timedelta(days=today.weekday())


def _t12(t) -> str:
    """5:00 PM style label."""
    if t is None:
        return ""
    h = t.hour % 12 or 12
    mer = "AM" if t.hour < 12 else "PM"
    return f"{h}:{t.minute:02d} {mer}"


def _time_range(start, end) -> str:
    if start is None or end is None:
        return ""
    same_mer = (start.hour < 12) == (end.hour < 12)
    if same_mer and (start.hour % 12 or 12) == (end.hour % 12 or 12):
        # same clock hour: 5:00 –6:00 PM
        return f"{start.hour % 12 or 12}:{start.minute:02d} –{end.hour % 12 or 12}:{end.minute:02d} {_t12(end).split()[-1]}"
    if same_mer:
        return f"{start.hour % 12 or 12}:{start.minute:02d} –{end.hour % 12 or 12}:{end.minute:02d} {_t12(end).split()[-1]}"
    return f"{_t12(start)} –{_t12(end)}"


def _mode(is_online: Optional[bool], location: Optional[str]) -> str:
    if is_online:
        return "Online"
    return f"Offline · {location.strip()}" if location and location.strip() else "Offline · Academy"


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "instructor"


async def weekly_timetable_payload(db: AsyncSession, instructor: Instructor, week: Optional[str]) -> dict:
    """Assemble the timetable data for the Mon–Sun week (IST dates)."""
    start = monday_of(week)
    end = start + timedelta(days=6)

    sessions = (await db.execute(
        select(ClassSession).where(
            ClassSession.instructor_id == instructor.id,
            ClassSession.scheduled_date >= start,
            ClassSession.scheduled_date <= end,
            ClassSession.status.in_(_ACTIVE_STATUSES),
        ).order_by(ClassSession.scheduled_date, ClassSession.scheduled_start))).scalars().all()

    student_ids = {s.student_id for s in sessions}
    enrollment_ids = {s.enrollment_id for s in sessions}
    students = {}
    if student_ids:
        for st in (await db.execute(select(Student).where(Student.id.in_(student_ids)))).scalars():
            students[st.id] = st
    enrollments = {}
    if enrollment_ids:
        for en in (await db.execute(select(Enrollment).where(Enrollment.id.in_(enrollment_ids)))).scalars():
            enrollments[en.id] = en

    rows = []
    for s in sessions:
        st = students.get(s.student_id)
        en = enrollments.get(s.enrollment_id)
        rows.append({
            "day": s.scheduled_date.strftime("%A"),
            "date": s.scheduled_date.isoformat(),
            "date_label": f"{s.scheduled_date.day} {s.scheduled_date.strftime('%b')}",
            "time": _time_range(s.scheduled_start, s.scheduled_end),
            "student": (st.full_name if st else "Student"),
            "programme": (en.programme_name if en else "Class"),
            "mode": _mode(s.is_online, s.location),
            "note": "Reschedule pending" if s.status == "rescheduling_required" else "",
        })

    pattern_rows = []
    pattern = (await db.execute(
        select(ClassSchedule).where(
            ClassSchedule.instructor_id == instructor.id,
            ClassSchedule.is_active.is_(True),
        ))).scalars().all()
    if pattern:
        enr_ids = {p.enrollment_id for p in pattern}
        p_students, p_enrols = {}, {}
        for en in (await db.execute(select(Enrollment).where(Enrollment.id.in_(enr_ids)))).scalars():
            p_enrols[en.id] = en
        p_st_ids = {en.student_id for en in p_enrols.values()}
        if p_st_ids:
            for st in (await db.execute(select(Student).where(Student.id.in_(p_st_ids)))).scalars():
                p_students[st.id] = st
        order = {d: i for i, d in enumerate(_WEEKDAY_ORDER)}
        for p in sorted(pattern, key=lambda r: (order.get(r.day_of_week, 99), r.start_time)):
            en = p_enrols.get(p.enrollment_id)
            st = p_students.get(en.student_id) if en else None
            pattern_rows.append({
                "day": p.day_of_week.capitalize(),
                "time": _time_range(p.start_time, p.end_time),
                "student": (st.full_name if st else "Student"),
                "programme": (en.programme_name if en else "Class"),
                "mode": _mode(p.is_online, p.location),
            })

    now_ist = datetime.now(ZoneInfo("Asia/Kolkata"))
    first_name = (instructor.first_name or "").strip()
    last_name = (instructor.last_name or "").strip()
    full_name = (f"{first_name} {last_name}".strip() or "Instructor")
    return {
        "instructor_name": full_name,
        "week_start": start.isoformat(),
        "week_end": end.isoformat(),
        "week_label": f"{start.strftime('%a %d %b %Y')} –{end.strftime(' %a %d %b %Y')}",
        "generated_label": now_ist.strftime("%d %b %Y, %I:%M %p IST").lstrip("0"),
        "sessions": rows,
        "pattern": pattern_rows,
        "filename": (f"ChankArts-Timetable-{_slug(full_name)}-"
                     f"{start.isoformat()}-to-{end.isoformat()}.pdf"),
    }


def _styles():
    base = getSampleStyleSheet()
    return {
        "brand": ParagraphStyle("brand", parent=base["Normal"], fontName="Helvetica-Bold",
                                fontSize=16, leading=19, textColor=INK),
        "sub": ParagraphStyle("sub", parent=base["Normal"], fontName="Helvetica-Bold",
                              fontSize=11, leading=14, textColor=GOLD),
        "meta": ParagraphStyle("meta", parent=base["Normal"], fontName="Helvetica",
                               fontSize=8.5, leading=12, textColor=TEXT_2, alignment=TA_LEFT),
        "h2": ParagraphStyle("h2", parent=base["Normal"], fontName="Helvetica-Bold",
                             fontSize=11, leading=14, textColor=INK, spaceBefore=10, spaceAfter=4),
        "cell": ParagraphStyle("cell", parent=base["Normal"], fontName="Helvetica",
                               fontSize=8.5, leading=11, textColor=INK),
        "cellb": ParagraphStyle("cellb", parent=base["Normal"], fontName="Helvetica-Bold",
                                fontSize=8.5, leading=11, textColor=INK),
        "head": ParagraphStyle("head", parent=base["Normal"], fontName="Helvetica-Bold",
                               fontSize=8.5, leading=11, textColor=colors.white),
        "empty": ParagraphStyle("empty", parent=base["Normal"], fontName="Helvetica-Oblique",
                                fontSize=9.5, leading=13, textColor=TEXT_2),
        "note": ParagraphStyle("note", parent=base["Normal"], fontName="Helvetica",
                               fontSize=8.5, leading=12.5, textColor=INK),
    }


def _logo_image():
    """ChankArts logo scaled to a fixed header height, if the asset exists."""
    path = frontend_dir() / "assets" / "ChankArts Music Academy.png"
    if not path.is_file():
        return None
    try:
        from reportlab.lib.utils import ImageReader
        iw, ih = ImageReader(str(path)).getSize()
    except Exception:
        return None
    height = 16 * mm
    width = height * (iw / float(ih))
    return Image(str(path), width=width, height=height)


def build_timetable_pdf(payload: dict) -> bytes:
    """Render the branded Mon–Sun timetable PDF and return its bytes."""
    st = _styles()
    import io
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=15 * mm, rightMargin=15 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm,
        title=f"ChankArts Weekly Timetable — {payload['instructor_name']}",
        author="ChankArts Music Academy",
    )
    page_w = A4[0] - doc.leftMargin - doc.rightMargin

    def page_furniture(canvas, _doc):
        canvas.saveState()
        canvas.setStrokeColor(GOLD)
        canvas.setLineWidth(1.2)
        canvas.line(doc.leftMargin, 11 * mm, A4[0] - doc.rightMargin, 11 * mm)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(TEXT_2)
        canvas.drawString(doc.leftMargin, 7.5 * mm,
                          "ChankArts Music Academy · chankarts.com · Weekly Timetable")
        canvas.drawRightString(A4[0] - doc.rightMargin, 7.5 * mm, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    story = []

    # ---- branded header ----
    logo = _logo_image()
    title_block = [
        Paragraph("ChankArts Music Academy", st["brand"]),
        Paragraph(f"Weekly Timetable — {payload['instructor_name']}", st["sub"]),
        Spacer(1, 2),
        Paragraph(f"<b>Valid for:</b> Monday {payload['week_start']} to Sunday {payload['week_end']}"
                  f" &nbsp;·&nbsp; Week: {payload['week_label']}", st["meta"]),
        Paragraph(f"<b>Generated:</b> {payload['generated_label']}", st["meta"]),
    ]
    if logo:
        logo_w = logo.drawWidth
        header = Table([[logo, title_block]], colWidths=[logo_w + 6, page_w - logo_w - 6])
    else:
        header = Table([[title_block]], colWidths=[page_w])
    header.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (0, 0), 0),
        ("LEFTPADDING", (1, 0), (1, 0), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, -1), 1.4, GOLD),
    ]))
    story.append(header)
    story.append(Spacer(1, 8))

    # ---- this week's classes ----
    story.append(Paragraph("This week's classes", st["h2"]))
    if payload["sessions"]:
        data = [[Paragraph(h, st["head"]) for h in
                 ("Day", "Date", "Time", "Student", "Instrument", "Mode", "Note")]]
        for r in payload["sessions"]:
            data.append([
                Paragraph(r["day"][:3], st["cell"]),
                Paragraph(r["date_label"], st["cell"]),
                Paragraph(r["time"], st["cellb"]),
                Paragraph(r["student"], st["cellb"]),
                Paragraph(r["programme"], st["cell"]),
                Paragraph(r["mode"], st["cell"]),
                Paragraph(r["note"], st["cell"]),
            ])
        tbl = Table(data, colWidths=[34, 44, 74, 92, 84, 84, page_w - 412], repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), GOLD),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("BACKGROUND", (0, 1), (-1, -1), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, LINE),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]
        for i in range(1, len(data)):
            if i % 2 == 0:
                style.append(("BACKGROUND", (0, i), (-1, i), ROW_ALT))
        # highlight reschedule-pending rows
        for i, r in enumerate(payload["sessions"], start=1):
            if r["note"]:
                style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#FDECEC")))
        tbl.setStyle(TableStyle(style))
        story.append(tbl)
    else:
        story.append(Paragraph("No classes are scheduled for this week.", st["empty"]))

    # ---- fixed weekly pattern ----
    if payload["pattern"]:
        story.append(Paragraph("Fixed weekly pattern (usually unchanged)", st["h2"]))
        data = [[Paragraph(h, st["head"]) for h in
                 ("Day", "Time", "Student", "Instrument", "Mode")]]
        for r in payload["pattern"]:
            data.append([
                Paragraph(r["day"], st["cellb"]),
                Paragraph(r["time"], st["cell"]),
                Paragraph(r["student"], st["cellb"]),
                Paragraph(r["programme"], st["cell"]),
                Paragraph(r["mode"], st["cell"]),
            ])
        tbl = Table(data, colWidths=[64, 84, 110, 100, page_w - 358], repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), INK),
            ("BACKGROUND", (0, 1), (-1, -1), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, LINE),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]
        for i in range(1, len(data)):
            if i % 2 == 0:
                style.append(("BACKGROUND", (0, i), (-1, i), ROW_ALT))
        tbl.setStyle(TableStyle(style))
        story.append(tbl)

    # ---- reschedule notice ----
    story.append(Spacer(1, 10))
    notice = Table([[Paragraph(
        "<b>Please note:</b> most of this schedule is fixed and repeats every week. "
        "A few classes may be rescheduled for illness, holidays or academy events — "
        "always confirm the latest times in your ChankArts portal before travelling.",
        st["note"])]], colWidths=[page_w])
    notice.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), GOLD_SOFT),
        ("BOX", (0, 0), (-1, -1), 0.8, GOLD),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(KeepTogether(notice))

    doc.build(story, onFirstPage=page_furniture, onLaterPages=page_furniture)
    return buf.getvalue()


async def weekly_timetable_pdf(db: AsyncSession, instructor: Instructor, week: Optional[str]) -> tuple[bytes, str]:
    payload = await weekly_timetable_payload(db, instructor, week)
    return build_timetable_pdf(payload), payload["filename"]
