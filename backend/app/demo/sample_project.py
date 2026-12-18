"""The "Trident to Meridian (sample)" project, defined in sample/project.yaml.

`create_sample_project` sets up connections, the CSV upload, entities, lookup types and
column-mapping grids (no extraction). The lookup value mappings in the YAML are applied by
`apply_sample_lookup_mappings` once the values exist, i.e. after a lookup refresh.
"""
from functools import lru_cache
from pathlib import Path

import yaml

from ..config import get_settings
from ..entities import repo as erepo
from ..lookups import repo as lrepo
from ..mapping import repo as mrepo
from ..projects import repo as prepo
from ..source import csvfiles

SAMPLE_DIR = Path(__file__).parent / "sample"
SAMPLE_EVENT = "sample_created"


class SampleConflict(Exception):
    """The sample cannot be created (e.g. its staging tables are owned by another project)."""


@lru_cache
def load_sample() -> dict:
    return yaml.safe_load((SAMPLE_DIR / "project.yaml").read_text(encoding="utf-8"))


SAMPLE_NAME: str = load_sample()["name"]


def _sql(rel: str) -> str:
    return (SAMPLE_DIR / rel).read_text(encoding="utf-8")


def _unique_name(studio, base: str) -> str:
    taken = {r[0].casefold() for r in studio.cursor().execute("SELECT name FROM project").fetchall()}
    name, n = base, 1
    while name.casefold() in taken:
        n += 1
        name = f"{base} {n}"
    return name


def create_sample_project(studio, name: str = SAMPLE_NAME) -> int:
    spec = load_sample()
    pid = prepo.create_project(studio, _unique_name(studio, name), spec.get("description", ""),
                               with_demo_connections=True)
    try:
        prepo.log_event(studio, pid, SAMPLE_EVENT, {"sample": "trident-meridian"})
        db_dir = get_settings().db_dir
        csv_ids = {}
        for fname in spec.get("csv_files", []):
            rec = csvfiles.save_upload(studio, pid, fname, (db_dir / "csv" / fname).read_bytes())
            csv_ids[fname] = rec.id
        lookup_ids = {}
        for lk in spec["lookups"]:
            lookup_ids[lk["name"]] = lrepo.create_lookup_type(studio, pid, lrepo.LookupTypeIn(
                name=lk["name"], source_query=lk["source_query"].strip(), target_table=lk["target_table"],
                target_key_column=lk["target_key_column"],
                target_display_column=lk["target_display_column"]))
        for order, ent in enumerate(spec["entities"], start=1):
            eid = erepo.create_entity(studio, pid, erepo.EntityIn(
                name=ent["name"], run_order=order, source_kind=ent["source"],
                csv_file_id=csv_ids[ent["csv_file"]] if ent["source"] == "csv" else None,
                extract_sql=_sql(ent["extract"]) if ent.get("extract") else None,
                load_sql=_sql(ent["load"]), target_table=ent["target_table"]))
            mrepo.replace_mappings(studio, eid, [
                mrepo.ColumnMappingIn(
                    target_table=ent["target_table"], target_column=c["col"], kind=c["kind"],
                    source_expression=c.get("expr"),
                    lookup_type_id=lookup_ids[c["lookup"]] if c.get("lookup") else None,
                    status="accepted", origin="sample", rationale=c.get("note"))
                for c in ent["columns"]])
    except Exception as e:
        studio.rollback()
        prepo.delete_project(studio, pid)
        if isinstance(e, erepo.StagingConflict):
            raise SampleConflict(f"{e}. Delete the existing sample project, or point it at another "
                                 "destination, before creating a new one.") from e
        raise
    return pid


def is_sample_project(studio, project_id: int) -> bool:
    return studio.cursor().execute(
        "SELECT 1 FROM project_event WHERE project_id=? AND kind=?", project_id, SAMPLE_EVENT
    ).fetchone() is not None


def apply_sample_lookup_mappings(studio, project_id: int, lookup_type_id: int | None = None) -> int:
    """Map still-unmapped values of a sample project from the YAML (by target display value).

    Only touches values that are 'unmapped' and listed in the YAML (of one lookup type, or of all
    when `lookup_type_id` is None); returns how many were set. No-op for non-sample projects.
    """
    if not is_sample_project(studio, project_id):
        return 0
    wanted = {lk["name"]: {str(k).casefold(): str(v) for k, v in (lk.get("mappings") or {}).items()}
              for lk in load_sample()["lookups"]}
    applied = 0
    for lt in lrepo.list_lookup_types(studio, project_id):
        mapping = wanted.get(lt.name)
        if not mapping or (lookup_type_id is not None and lt.id != lookup_type_id):
            continue
        todo = [v for v in lrepo.list_values(studio, lt.id)
                if v.status == "unmapped" and v.source_value.casefold() in mapping]
        if not todo:
            continue
        by_display = {o.display.casefold(): o.key for o in lrepo.list_target_options(studio, lt.id)}
        for v in todo:
            key = by_display.get(mapping[v.source_value.casefold()].casefold())
            if key is not None:
                lrepo.set_value(studio, v.id, key, "mapped", origin="sample")
                applied += 1
    return applied
