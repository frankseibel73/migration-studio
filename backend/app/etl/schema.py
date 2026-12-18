from ..sqlserver import connect, run_script

_DDL = """
IF SCHEMA_ID(N'etl') IS NULL EXEC(N'CREATE SCHEMA etl')
GO
IF OBJECT_ID(N'etl.lookup_map', N'U') IS NULL
CREATE TABLE etl.lookup_map (
    project_id   INT NOT NULL,
    lookup_type  NVARCHAR(100) NOT NULL,
    source_value NVARCHAR(400) NOT NULL,
    target_value NVARCHAR(400) NULL,
    CONSTRAINT pk_etl_lookup_map PRIMARY KEY (project_id, lookup_type, source_value)
)
GO
IF OBJECT_ID(N'etl.rejects', N'U') IS NULL
CREATE TABLE etl.rejects (
    id          BIGINT IDENTITY(1,1) PRIMARY KEY,
    project_id  INT NOT NULL,
    run_id      INT NOT NULL,
    entity      NVARCHAR(100) NOT NULL,
    staging_key NVARCHAR(100) NULL,
    reason      NVARCHAR(400) NOT NULL,
    at          DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
)
GO
IF OBJECT_ID(N'etl.run_log', N'U') IS NULL
CREATE TABLE etl.run_log (
    project_id    INT NOT NULL,
    run_id        INT NOT NULL,
    entity        NVARCHAR(100) NOT NULL,
    target_table  NVARCHAR(200) NULL,
    rows_affected INT NULL,
    at            DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
)
"""


def ensure_etl_schema(dest) -> None:
    """Idempotently create the etl schema and fixed tables. `dest` is a ConnInfo."""
    conn = connect(dest, autocommit=True)
    try:
        run_script(conn, _DDL)
    finally:
        conn.close()
