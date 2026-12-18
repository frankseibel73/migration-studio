"""The shareable HTML migration report: gathers project state and renders one self-contained file."""
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape
from pydantic import BaseModel

from ..entities import repo as erepo
from ..etl import runs as rruns
from ..etl import validation
from ..lookups import repo as lrepo
from ..mapping import repo as mrepo
from ..projects import repo as prepo
from ..sqlserver import connect

REJECT_SAMPLE_LIMIT = 25
INACTIVE_STOCK_LIMIT = 50


class ReportNotes(BaseModel):
    executive_summary: str = ""
    risks: str = ""


def get_notes(conn, project_id: int) -> ReportNotes:
    r = conn.cursor().execute(
        "SELECT executive_summary, risks FROM report_notes WHERE project_id=?", project_id).fetchone()
    if r is None:
        return ReportNotes()
    return ReportNotes(executive_summary=r[0] or "", risks=r[1] or "")


def put_notes(conn, project_id: int, notes: ReportNotes) -> None:
    prepo._require(conn, project_id)
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE report_notes SET executive_summary=?, risks=?, updated_at=SYSUTCDATETIME() "
            "WHERE project_id=?", notes.executive_summary, notes.risks, project_id)
        if cur.rowcount == 0:
            cur.execute("INSERT INTO report_notes (project_id, executive_summary, risks) VALUES (?,?,?)",
                        project_id, notes.executive_summary, notes.risks)
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def render_notes(text: str) -> Markup:
    """Markdown-lite: escape everything, then blank-line-separated paragraphs -> <p>, and runs of
    lines starting with "- " -> <ul><li>. Nothing else is interpreted; no raw HTML passes through."""
    blocks: list[str] = []
    for chunk in re.split(r"\n[ \t]*\n", (text or "").replace("\r\n", "\n").replace("\r", "\n")):
        para: list[str] = []
        items: list[str] = []

        def flush_para():
            if para:
                blocks.append("<p>" + "\n".join(para) + "</p>")
                para.clear()

        def flush_items():
            if items:
                blocks.append("<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>")
                items.clear()

        for line in chunk.split("\n"):
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("- "):
                flush_para()
                items.append(str(escape(stripped[2:].strip())))
            else:
                flush_items()
                para.append(str(escape(stripped)))
        flush_para()
        flush_items()
    return Markup("\n".join(blocks))


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "project"


def report_filename(project_name: str, generated_at: datetime) -> str:
    return f"{slugify(project_name)}-migration-report-{_utc(generated_at):%Y%m%d}.html"


def _utc(dt: datetime) -> datetime:
    # studio timestamps are SYSUTCDATETIME() (naive UTC)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


# ---- reject reason summary ------------------------------------------------------------------

_QUOTED = re.compile(r"('[^']*')")
_ID_TOKEN = re.compile(r"-?\b[\w-]*\d[\w-]*")
MAX_QUOTED_VARIANTS = 3


@dataclass
class ReasonGroup:
    entity: str
    reason: str
    rows: int
    variants: int


def _strip_ids(reason: str) -> str:
    parts = _QUOTED.split(reason)
    return "".join(p if i % 2 else _ID_TOKEN.sub("…", p) for i, p in enumerate(parts))


def summarize_reasons(reasons: list[tuple[str, str, int]]) -> list[ReasonGroup]:
    """Groups per-row reject reasons into readable templates for the summary table.

    Unquoted tokens containing digits (row ids, parent keys, quantities) become "…". Quoted values
    (usually the offending code) are kept unless one template has more than MAX_QUOTED_VARIANTS
    of them. A group with a single distinct reason keeps its original wording."""
    by_t1: dict[tuple[str, str], dict[str, int]] = {}
    for ent, reason, n in reasons:
        by_t1.setdefault((ent, _strip_ids(reason)), {}).setdefault(reason, 0)
        by_t1[(ent, _strip_ids(reason))][reason] += n
    by_t2: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for ent, t1 in by_t1:
        by_t2.setdefault((ent, _QUOTED.sub("'…'", t1)), []).append((ent, t1))
    final: dict[tuple[str, str], dict[str, int]] = {}
    for (ent, t2), keys in by_t2.items():
        if len(keys) > MAX_QUOTED_VARIANTS:
            merged: dict[str, int] = {}
            for k in keys:
                merged.update(by_t1[k])
            final[(ent, t2)] = merged
        else:
            for k in keys:
                final[k] = by_t1[k]
    out = [ReasonGroup(ent, next(iter(orig)) if len(orig) == 1 else label, sum(orig.values()), len(orig))
           for (ent, label), orig in final.items()]
    out.sort(key=lambda g: (-g.rows, g.entity, g.reason))
    return out


# ---- data gathering ---------------------------------------------------------------------------

@dataclass
class RiskItem:
    kind: str  # "unmapped" | "failed" | "inactive"
    title: str
    detail: str = ""


@dataclass
class LookupSection:
    type: lrepo.LookupType
    values: list[lrepo.LookupValue]


@dataclass
class EntityMappings:
    entity: erepo.Entity
    mappings: list[mrepo.ColumnMapping]


@dataclass
class EntityRejects:
    entity: str
    total: int
    sample: list[validation.Reject]


@dataclass
class TimelineRow:
    run: rruns.Run
    entity: str
    duration: str


@dataclass
class ReportData:
    project: object
    generated_at: datetime
    summary_html: Markup
    risks_html: Markup
    counts: list[validation.EntityCounts]
    totals: dict
    lookups: list[LookupSection]
    entity_mappings: list[EntityMappings]
    lookup_names: dict[int, str]
    reasons: list[ReasonGroup]
    rejects: list[EntityRejects]
    risk_items: list[RiskItem]
    inactive_stock: list[dict] | None
    timeline: list[TimelineRow] = field(default_factory=list)


def _inactive_with_stock(studio, project_id: int) -> list[dict] | None:
    """Inactive products that still have stock on the destination; None if it can't be checked."""
    try:
        info = prepo.get_conn_info(studio, project_id, "destination")
        if info is None:
            return None
        conn = connect(info, autocommit=True)
    except Exception:
        return None
    try:
        cur = conn.cursor()
        if (cur.execute("SELECT OBJECT_ID(N'dbo.Product', N'U')").fetchone()[0] is None
                or cur.execute("SELECT OBJECT_ID(N'dbo.InventoryBalance', N'U')").fetchone()[0] is None):
            return None
        rows = cur.execute(
            "SELECT p.Sku, p.Description, SUM(b.QuantityOnHand) FROM dbo.Product p "
            "JOIN dbo.InventoryBalance b ON b.ProductId = p.ProductId "
            "WHERE p.IsActive = 0 AND b.QuantityOnHand > 0 "
            "GROUP BY p.Sku, p.Description ORDER BY p.Sku").fetchall()
        return [{"sku": r[0], "description": r[1] or "", "qty": r[2]} for r in rows]
    except Exception:
        return None
    finally:
        conn.close()


def _duration(r: rruns.Run) -> str:
    if r.ended_at is None:
        return ""
    secs = (r.ended_at - r.started_at).total_seconds()
    return f"{secs:.1f} s" if secs < 60 else f"{int(secs // 60)} min {int(secs % 60)} s"


def _fmt_qty(q) -> str:
    s = f"{q:,.3f}".rstrip("0").rstrip(".")
    return s


def gather(studio, project_id: int, generated_at: datetime) -> ReportData:
    project = prepo.get_project(studio, project_id)
    notes = get_notes(studio, project_id)
    entities = erepo.list_entities(studio, project_id)
    entity_names = {e.id: e.name for e in entities}
    counts = validation.validation_summary(studio, project_id)
    totals = {
        "entities": len(counts),
        "migrated": sum(1 for c in counts if c.last_load is not None and c.last_load.status == "succeeded"),
        "source": sum(c.source_rows or 0 for c in counts),
        "staged": sum(c.staged for c in counts),
        "loaded": sum(c.loaded for c in counts),
        "rejected": sum(c.rejected for c in counts),
        "balanced": bool(counts) and all(c.balanced for c in counts),
        "balanced_count": sum(1 for c in counts if c.balanced),
    }

    types = lrepo.list_lookup_types(studio, project_id)
    lookups = [LookupSection(t, lrepo.list_values(studio, t.id)) for t in types]
    lookup_names = {t.id: t.name for t in types}
    entity_mappings = [EntityMappings(e, mrepo.get_mappings(studio, e.id)) for e in entities]

    reasons = validation.reject_reasons(studio, project_id)
    per_entity_total: dict[str, int] = {}
    for ent, _reason, n in reasons:
        per_entity_total[ent] = per_entity_total.get(ent, 0) + n
    rejects = []
    for c in counts:
        if c.rejected or per_entity_total.get(c.entity):
            sample = validation.rejects_for(studio, project_id, c.entity_id, REJECT_SAMPLE_LIMIT)
            rejects.append(EntityRejects(c.entity, per_entity_total.get(c.entity, c.rejected), sample))

    all_runs = rruns.list_runs(studio, project_id)
    risk_items: list[RiskItem] = []
    for sec in lookups:
        for v in sec.values:
            if v.status == "unmapped":
                risk_items.append(RiskItem(
                    "unmapped", f"{sec.type.name} code '{v.source_value}' has no target value",
                    "Rows that use this code are rejected until it is mapped."))
    latest: dict[tuple, rruns.Run] = {}
    for r in all_runs:  # newest first
        latest.setdefault((r.entity_id, r.phase), r)
    for r in sorted(latest.values(), key=lambda x: x.id):
        if r.status == "failed":
            who = entity_names.get(r.entity_id, "Project")
            risk_items.append(RiskItem(
                "failed", f"{who}: latest {r.phase} run failed", (r.error_text or "").strip()[:400]))
    inactive = _inactive_with_stock(studio, project_id)
    if inactive:
        risk_items.append(RiskItem(
            "inactive", f"{len(inactive)} inactive product{'s' if len(inactive) != 1 else ''} still hold stock",
            "Confirm whether to reactivate, write off or transfer this inventory before go-live."))

    timeline = [TimelineRow(r, entity_names.get(r.entity_id, "Project"), _duration(r))
                for r in sorted(all_runs, key=lambda x: x.id)]
    return ReportData(
        project=project, generated_at=_utc(generated_at),
        summary_html=render_notes(notes.executive_summary), risks_html=render_notes(notes.risks),
        counts=counts, totals=totals, lookups=lookups, entity_mappings=entity_mappings,
        lookup_names=lookup_names, reasons=summarize_reasons(reasons), rejects=rejects, risk_items=risk_items,
        inactive_stock=inactive, timeline=timeline)


# ---- rendering --------------------------------------------------------------------------------

_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html", "j2"], default_for_string=True, default=True),
    trim_blocks=True, lstrip_blocks=True,
)
_env.filters["num"] = lambda v: "–" if v is None else f"{v:,}"
_env.filters["qty"] = _fmt_qty
_env.filters["ts"] = lambda d: "" if d is None else f"{_utc(d):%Y-%m-%d %H:%M} UTC"
_env.filters["date"] = lambda d: f"{_utc(d):%d %B %Y}".lstrip("0")


def build_report_html(studio, project_id: int, generated_at: datetime) -> str:
    data = gather(studio, project_id, generated_at)
    return _env.get_template("report.html.j2").render(r=data)
