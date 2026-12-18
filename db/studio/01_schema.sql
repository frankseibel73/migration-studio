-- Migration Studio metadata schema
CREATE TABLE project (
    id          INT IDENTITY(1,1) PRIMARY KEY,
    name        NVARCHAR(100) NOT NULL,
    description NVARCHAR(MAX) NOT NULL DEFAULT N'',
    created_at  DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    updated_at  DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    CONSTRAINT uq_project_name UNIQUE (name)
);
GO
CREATE TABLE [connection] (
    id           INT IDENTITY(1,1) PRIMARY KEY,
    project_id   INT NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    role         NVARCHAR(20) NOT NULL CHECK (role IN ('source','destination')),
    server       NVARCHAR(255) NOT NULL,
    port         INT NOT NULL DEFAULT 1433,
    database_name NVARCHAR(128) NOT NULL,
    username     NVARCHAR(128) NOT NULL,
    password_enc NVARCHAR(MAX) NOT NULL,
    trust_cert   BIT NOT NULL DEFAULT 1,
    CONSTRAINT uq_connection_role UNIQUE (project_id, role)
);
GO
CREATE TABLE csv_file (
    id            INT IDENTITY(1,1) PRIMARY KEY,
    project_id    INT NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    original_name NVARCHAR(260) NOT NULL,
    stored_path   NVARCHAR(500) NOT NULL,
    encoding      NVARCHAR(50) NOT NULL,
    delimiter     NVARCHAR(5) NOT NULL,
    columns_json  NVARCHAR(MAX) NOT NULL,
    row_count     INT NOT NULL DEFAULT 0,
    uploaded_at   DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
CREATE TABLE entity (
    id            INT IDENTITY(1,1) PRIMARY KEY,
    project_id    INT NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    name          NVARCHAR(100) NOT NULL,
    run_order     INT NOT NULL DEFAULT 0,
    source_kind   NVARCHAR(10) NOT NULL CHECK (source_kind IN ('sql','csv')),
    csv_file_id   INT NULL REFERENCES csv_file(id),
    extract_sql   NVARCHAR(MAX) NULL,
    load_sql      NVARCHAR(MAX) NULL,
    staging_table NVARCHAR(128) NOT NULL,
    target_table  NVARCHAR(128) NOT NULL,
    CONSTRAINT uq_entity_name UNIQUE (project_id, name)
);
GO
CREATE TABLE lookup_type (
    id                    INT IDENTITY(1,1) PRIMARY KEY,
    project_id            INT NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    name                  NVARCHAR(100) NOT NULL,
    source_query          NVARCHAR(MAX) NOT NULL,
    target_table          NVARCHAR(128) NOT NULL,
    target_key_column     NVARCHAR(128) NOT NULL,
    target_display_column NVARCHAR(128) NOT NULL,
    CONSTRAINT uq_lookup_type_name UNIQUE (project_id, name)
);
GO
CREATE TABLE lookup_value (
    id             INT IDENTITY(1,1) PRIMARY KEY,
    lookup_type_id INT NOT NULL REFERENCES lookup_type(id) ON DELETE CASCADE,
    source_value   NVARCHAR(400) NOT NULL,
    target_key     NVARCHAR(400) NULL,
    target_display NVARCHAR(400) NULL,
    status         NVARCHAR(20) NOT NULL CHECK (status IN ('unmapped','mapped','ignored')),
    origin         NVARCHAR(20) NOT NULL CHECK (origin IN ('manual','ai','sample')),
    confidence     DECIMAL(4,3) NULL,
    rationale      NVARCHAR(MAX) NULL,
    CONSTRAINT uq_lookup_value UNIQUE (lookup_type_id, source_value)
);
GO
CREATE TABLE column_mapping (
    id                INT IDENTITY(1,1) PRIMARY KEY,
    entity_id         INT NOT NULL REFERENCES entity(id) ON DELETE CASCADE,
    position          INT NOT NULL DEFAULT 0,
    target_table      NVARCHAR(128) NOT NULL,
    target_column     NVARCHAR(128) NOT NULL,
    kind              NVARCHAR(20) NOT NULL CHECK (kind IN ('column','expression','lookup','constant','unmapped')),
    source_expression NVARCHAR(MAX) NULL,
    lookup_type_id    INT NULL REFERENCES lookup_type(id),
    status            NVARCHAR(20) NOT NULL CHECK (status IN ('suggested','accepted','rejected')),
    origin            NVARCHAR(20) NOT NULL CHECK (origin IN ('manual','ai','sample')),
    confidence        DECIMAL(4,3) NULL,
    rationale         NVARCHAR(MAX) NULL
);
GO
CREATE TABLE run (
    id            INT IDENTITY(1,1) PRIMARY KEY,
    project_id    INT NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    entity_id     INT NULL REFERENCES entity(id),
    phase         NVARCHAR(20) NOT NULL CHECK (phase IN ('extract','load')),
    status        NVARCHAR(20) NOT NULL CHECK (status IN ('running','succeeded','failed')),
    started_at    DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    ended_at      DATETIME2 NULL,
    rows_staged   INT NULL,
    rows_loaded   INT NULL,
    rows_rejected INT NULL,
    error_text    NVARCHAR(MAX) NULL
);
GO
CREATE TABLE project_event (
    id          INT IDENTITY(1,1) PRIMARY KEY,
    project_id  INT NOT NULL REFERENCES project(id) ON DELETE CASCADE,
    at          DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    kind        NVARCHAR(50) NOT NULL,
    detail_json NVARCHAR(MAX) NOT NULL DEFAULT N'{}'
);
GO
CREATE TABLE report_notes (
    project_id        INT NOT NULL PRIMARY KEY REFERENCES project(id) ON DELETE CASCADE,
    executive_summary NVARCHAR(MAX) NULL,
    risks             NVARCHAR(MAX) NULL,
    updated_at        DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
);
GO
