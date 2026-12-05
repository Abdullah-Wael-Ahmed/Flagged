"""Shared post query filtering, KPI aggregation, CSV streaming, and PDF report generation."""

from __future__ import annotations

from collections.abc import Iterator
import csv
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import io
import socket
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import Date, Select, cast, func, select, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import InstrumentedAttribute

from app.models import (
    AssignedDepartment,
    Post,
    PostCategory,
    PostPriority,
    PostStatus,
    User,
)
from app.schemas import (
    ANONYMOUS_AUTHOR_NAME,
    OfficialSummaryResponse,
    TopIssueItem,
    TrendPoint,
)

UNASSIGNED_DEPARTMENT_LABEL = "Unassigned"
UNRESOLVED_STATUSES: tuple[PostStatus, ...] = (
    PostStatus.OPEN,
    PostStatus.UNDER_REVIEW,
    PostStatus.IN_PROGRESS,
)
PRIORITY_DISPLAY_ORDER: tuple[PostPriority, ...] = (
    PostPriority.URGENT,
    PostPriority.HIGH,
    PostPriority.MEDIUM,
    PostPriority.LOW,
)
TOP_POSTS_ORDER = (Post.vote_count.desc(), Post.created_at.desc(), Post.id.desc())

CSV_STREAM_YIELD_PER = 250
CSV_FLUSH_BATCH_ROWS = 50
CSV_HEADERS: tuple[str, ...] = (
    "id",
    "title",
    "description",
    "category",
    "location",
    "status",
    "priority",
    "assigned_department",
    "duplicate_of_id",
    "official_note",
    "is_anonymous",
    "is_archived",
    "author_name",
    "vote_count",
    "comment_count",
    "created_at",
    "updated_at",
)


@dataclass(frozen=True)
class PostFilters:
    """Shared filter criteria for public feed, CSV export, and PDF report queries."""

    q: str | None = None
    category: PostCategory | None = None
    status: PostStatus | tuple[PostStatus, ...] | None = None
    priority: PostPriority | None = None
    department: AssignedDepartment | None = None
    include_archived: bool = False

    def _status_tuple(self) -> tuple[PostStatus, ...]:
        if self.status is None:
            return ()
        if isinstance(self.status, PostStatus):
            return (self.status,)
        return tuple(self.status)

    def apply_to(self, stmt: Select) -> Select:
        """Apply standardized WHERE clauses so feed and exports stay strictly aligned."""
        if not self.include_archived:
            stmt = stmt.where(Post.is_archived.is_(False))
        if self.q and self.q.strip():
            stmt = stmt.where(
                Post.search_tsv.op("@@")(func.plainto_tsquery("english", self.q.strip()))
            )
        if self.category is not None:
            stmt = stmt.where(Post.category == self.category)
        statuses = self._status_tuple()
        if len(statuses) == 1:
            stmt = stmt.where(Post.status == statuses[0])
        elif len(statuses) > 1:
            stmt = stmt.where(Post.status.in_(statuses))
        if self.priority is not None:
            stmt = stmt.where(Post.priority == self.priority)
        if self.department is not None:
            stmt = stmt.where(Post.assigned_department == self.department.value)
        return stmt

    def summary_label(self) -> str:
        """Render a concise human-readable summary of active filters."""
        parts: list[str] = []
        if self.q and self.q.strip():
            parts.append(f'q="{self.q.strip()}"')
        if self.category is not None:
            parts.append(f"category={self.category.value}")
        statuses = self._status_tuple()
        if statuses:
            parts.append(f"status={','.join(s.value for s in statuses)}")
        if self.priority is not None:
            parts.append(f"priority={self.priority.value}")
        if self.department is not None:
            parts.append(f"department={self.department.value}")
        if self.include_archived:
            parts.append("include_archived=true")
        return " | ".join(parts) if parts else "None (All non-archived issues)"


def _grouped_counts(
    db: Session,
    column: InstrumentedAttribute,
    initial: dict[str, int],
    *,
    filters: PostFilters | None = None,
    null_key: str | None = None,
) -> dict[str, int]:
    """Run a SQL GROUP BY aggregation and populate a zero-initialized count dict."""
    counts = dict(initial)
    stmt = select(column, func.count(Post.id)).group_by(column)
    if filters is not None:
        stmt = filters.apply_to(stmt)
    else:
        stmt = stmt.where(Post.is_archived.is_(False))

    for key, count in db.execute(stmt).all():
        resolved_key = null_key if key is None else str(key)
        if resolved_key is None:
            continue
        counts[resolved_key] = int(count)
    return counts


def get_official_summary(db: Session) -> OfficialSummaryResponse:
    """Compute live SQL KPI aggregations across all non-archived posts."""
    total_posts, fixed_this_week, urgent_unassigned = db.execute(
        select(
            func.count(Post.id),
            func.count(Post.id).filter(
                Post.status == PostStatus.FIXED,
                Post.updated_at >= func.now() - text("INTERVAL '7 days'"),
            ),
            func.count(Post.id).filter(
                Post.priority == PostPriority.URGENT,
                Post.assigned_department.is_(None),
                Post.status.in_(UNRESOLVED_STATUSES),
            ),
        ).where(Post.is_archived.is_(False))
    ).one()

    by_status = _grouped_counts(db, Post.status, {s.value: 0 for s in PostStatus})
    by_category = _grouped_counts(db, Post.category, {c.value: 0 for c in PostCategory})
    by_priority = _grouped_counts(db, Post.priority, {p.value: 0 for p in PostPriority})
    department_seed = {dept.value: 0 for dept in AssignedDepartment}
    department_seed[UNASSIGNED_DEPARTMENT_LABEL] = 0
    by_department = _grouped_counts(
        db,
        Post.assigned_department,
        department_seed,
        null_key=UNASSIGNED_DEPARTMENT_LABEL,
    )

    top_rows = db.execute(
        select(
            Post.id,
            Post.title,
            Post.category,
            Post.location,
            Post.status,
            Post.priority,
            Post.assigned_department,
            Post.vote_count,
            Post.comment_count,
            Post.created_at,
        )
        .where(
            Post.is_archived.is_(False),
            Post.status.in_(UNRESOLVED_STATUSES),
        )
        .order_by(*TOP_POSTS_ORDER)
        .limit(10)
    ).all()
    top_unresolved = [TopIssueItem.model_validate(row) for row in top_rows]

    today_db: date | None = db.scalar(select(func.current_date()))
    assert today_db is not None
    start_date = today_db - timedelta(days=6)
    trend_rows = db.execute(
        select(
            cast(Post.created_at, Date).label("day"),
            func.count(Post.id),
        )
        .where(
            Post.is_archived.is_(False),
            Post.created_at >= datetime.combine(start_date, time.min),
            Post.created_at < datetime.combine(today_db + timedelta(days=1), time.min),
        )
        .group_by(cast(Post.created_at, Date))
    ).all()
    counts_by_day = {row[0]: int(row[1]) for row in trend_rows}
    trend_7d = [
        TrendPoint(
            date=start_date + timedelta(days=offset),
            count=counts_by_day.get(start_date + timedelta(days=offset), 0),
        )
        for offset in range(7)
    ]

    return OfficialSummaryResponse(
        total_posts=int(total_posts),
        by_status=by_status,
        by_category=by_category,
        by_department=by_department,
        by_priority=by_priority,
        fixed_this_week=int(fixed_this_week),
        urgent_unassigned=int(urgent_unassigned),
        top_unresolved=top_unresolved,
        trend_7d=trend_7d,
    )


def _export_posts_select(filters: PostFilters) -> Select:
    stmt = select(
        Post.id,
        Post.title,
        Post.description,
        Post.category,
        Post.location,
        Post.status,
        Post.priority,
        Post.assigned_department,
        Post.duplicate_of_id,
        Post.official_note,
        Post.is_anonymous,
        Post.is_archived,
        User.full_name.label("author_full_name"),
        Post.vote_count,
        Post.comment_count,
        Post.created_at,
        Post.updated_at,
    ).join(User, Post.author_id == User.id)
    return filters.apply_to(stmt).order_by(*TOP_POSTS_ORDER)


def _visible_author_name(is_anonymous: bool, full_name: str) -> str:
    return ANONYMOUS_AUTHOR_NAME if is_anonymous else full_name


def stream_posts_csv(db: Session, filters: PostFilters) -> Iterator[bytes]:
    """Stream all matching filtered posts lazily via a PostgreSQL server-side cursor."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_HEADERS)
    yield buf.getvalue().encode("utf-8")
    buf.seek(0)
    buf.truncate(0)

    stmt = _export_posts_select(filters)
    result = db.execute(
        stmt,
        execution_options={
            "stream_results": True,
            "yield_per": CSV_STREAM_YIELD_PER,
        },
    )
    pending_rows = 0
    try:
        for row in result:
            writer.writerow(
                [
                    row.id,
                    row.title,
                    row.description,
                    row.category,
                    row.location,
                    row.status,
                    row.priority,
                    row.assigned_department or "",
                    row.duplicate_of_id if row.duplicate_of_id is not None else "",
                    row.official_note or "",
                    row.is_anonymous,
                    row.is_archived,
                    _visible_author_name(row.is_anonymous, row.author_full_name),
                    row.vote_count,
                    row.comment_count,
                    row.created_at.isoformat(),
                    row.updated_at.isoformat(),
                ]
            )
            pending_rows += 1
            if pending_rows >= CSV_FLUSH_BATCH_ROWS:
                yield buf.getvalue().encode("utf-8")
                buf.seek(0)
                buf.truncate(0)
                pending_rows = 0

        if pending_rows > 0:
            yield buf.getvalue().encode("utf-8")
    finally:
        result.close()


def _kpi_table_style() -> TableStyle:
    return TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#F8FAFC")),
            ("FONTNAME", (0, 1), (0, -1), "Helvetica-Bold"),
            ("FONTNAME", (1, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 1), (-1, -1), 8.5),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]
    )


def build_status_report_pdf(
    db: Session,
    filters: PostFilters,
    limit: int = 100,
    host: str | None = None,
) -> bytes:
    """Build an in-memory ReportLab PDF report with full KPIs and capped issue rows."""
    resolved_host = host or socket.gethostname()
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    total_matched = db.scalar(filters.apply_to(select(func.count(Post.id)))) or 0
    status_counts = _grouped_counts(
        db,
        Post.status,
        {s.value: 0 for s in PostStatus},
        filters=filters,
    )
    priority_counts = _grouped_counts(
        db,
        Post.priority,
        {p.value: 0 for p in PostPriority},
        filters=filters,
    )
    top_rows = db.execute(_export_posts_select(filters).limit(limit)).all()

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        leftMargin=32,
        rightMargin=32,
        topMargin=28,
        bottomMargin=28,
        title="Flagged — Campus Issue Status Report",
    )

    base_styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=base_styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        leading=20,
        textColor=colors.HexColor("#0F172A"),
        spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "ReportMeta",
        parent=base_styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#334155"),
        spaceAfter=2,
    )
    section_style = ParagraphStyle(
        "SectionHeading",
        parent=base_styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=colors.HexColor("#0F172A"),
        spaceBefore=8,
        spaceAfter=4,
    )
    cell_style = ParagraphStyle(
        "TableCell",
        parent=base_styles["Normal"],
        fontName="Helvetica",
        fontSize=7.5,
        leading=9.5,
        textColor=colors.HexColor("#0F172A"),
    )
    header_cell_style = ParagraphStyle(
        "TableHeaderCell",
        parent=base_styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10,
        textColor=colors.white,
    )

    story = [
        Paragraph("Flagged — Campus Issue Status Report", title_style),
        Paragraph(
            f"Generated: {escape(generated_utc)} &nbsp;|&nbsp; Served by: {escape(resolved_host)}",
            meta_style,
        ),
        Paragraph(
            f"Active Filters: {escape(filters.summary_label())}",
            meta_style,
        ),
        Spacer(1, 6),
        Paragraph(
            f"KPI Summary (100% of Matching Filtered Issues — Total Matched: {total_matched})",
            section_style,
        ),
    ]

    status_table = Table(
        [
            [
                Paragraph(label, header_cell_style)
                for label in (
                    "Total Matched",
                    *(s.value.replace("_", " ").title() for s in PostStatus),
                )
            ],
            [
                str(total_matched),
                *(str(status_counts[s.value]) for s in PostStatus),
            ],
        ],
        colWidths=[148, 116, 116, 116, 116, 116],
    )
    status_table.setStyle(_kpi_table_style())

    priority_table = Table(
        [
            [
                Paragraph(label, header_cell_style)
                for label in (
                    "Priority Breakdown",
                    *(p.value.title() for p in PRIORITY_DISPLAY_ORDER),
                )
            ],
            [
                "Matching Issues",
                *(str(priority_counts[p.value]) for p in PRIORITY_DISPLAY_ORDER),
            ],
        ],
        colWidths=[148, 145, 145, 145, 145],
    )
    priority_table.setStyle(_kpi_table_style())

    story.extend([status_table, Spacer(1, 4), priority_table, Spacer(1, 8)])

    story.append(
        Paragraph(
            f"Top Filtered Issues (Showing {len(top_rows)} of {total_matched} matching rows, "
            "sorted by votes)",
            section_style,
        )
    )

    if not top_rows:
        story.append(Paragraph("No issues match the selected filters.", meta_style))
    else:
        issue_rows: list[list[object]] = [
            [
                Paragraph(label, header_cell_style)
                for label in (
                    "ID",
                    "Title",
                    "Category",
                    "Status",
                    "Priority",
                    "Department",
                    "Author",
                    "Votes",
                    "Created",
                )
            ]
        ]
        for row in top_rows:
            author_name = _visible_author_name(row.is_anonymous, row.author_full_name)
            department_name = row.assigned_department or UNASSIGNED_DEPARTMENT_LABEL
            issue_rows.append(
                [
                    Paragraph(str(row.id), cell_style),
                    Paragraph(escape(row.title), cell_style),
                    Paragraph(escape(str(row.category)), cell_style),
                    Paragraph(escape(str(row.status)), cell_style),
                    Paragraph(escape(str(row.priority)), cell_style),
                    Paragraph(escape(department_name), cell_style),
                    Paragraph(escape(author_name), cell_style),
                    Paragraph(str(row.vote_count), cell_style),
                    Paragraph(row.created_at.strftime("%Y-%m-%d"), cell_style),
                ]
            )

        issues_table = Table(
            issue_rows,
            colWidths=[38, 224, 72, 74, 54, 86, 88, 36, 56],
            repeatRows=1,
        )
        issues_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(issues_table)

    doc.build(story)
    return buffer.getvalue()
