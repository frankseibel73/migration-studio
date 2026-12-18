-- =============================================================================
-- SalesOrderLines  Trident dbo.SODTL  ->  Meridian dbo.SalesOrderLine
-- Staging          etl.stg_sales_order_lines
-- Runs in ONE transaction; @run_id / @project_id come from SESSION_CONTEXT.
-- Depends on: SalesOrders, Products.
-- =============================================================================
DECLARE @run_id     int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

-- -----------------------------------------------------------------------------
-- 1) Rejects - one rule per INSERT, in precedence order; a row gets one reason.
-- -----------------------------------------------------------------------------

-- 1a) Parent order is not in Meridian: either the header was rejected, or the line
--     is an orphan whose header never existed in Trident. Same outcome, same reason.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'SalesOrderLines', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Parent order ', s.SD_ORDNO, N' not loaded')
FROM etl.stg_sales_order_lines s
WHERE NOT EXISTS (SELECT 1 FROM dbo.SalesOrder o
                  WHERE o.LegacyCode = CAST(s.SD_ORDNO AS nvarchar(30)));

-- 1b) Product that is not in Meridian.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'SalesOrderLines', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unknown product ''', LTRIM(RTRIM(s.SD_ITEMNO)), N'''')
FROM etl.stg_sales_order_lines s
WHERE NOT EXISTS (SELECT 1 FROM dbo.Product p WHERE p.LegacyCode = LTRIM(RTRIM(s.SD_ITEMNO)))
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1c) Line unit of measure with no mapping in the UnitOfMeasure lookup.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'SalesOrderLines', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unmapped unit of measure ''', LTRIM(RTRIM(s.SD_UOM)), N'''')
FROM etl.stg_sales_order_lines s
WHERE NOT EXISTS (SELECT 1 FROM etl.lookup_map m
                  WHERE m.project_id = @project_id AND m.lookup_type = N'UnitOfMeasure'
                    AND m.source_value = LTRIM(RTRIM(s.SD_UOM)))
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1d) Quantity must be positive (Meridian CHECK Quantity > 0).
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'SalesOrderLines', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Non-positive quantity ', ISNULL(CAST(s.SD_QTY AS nvarchar(40)), N'NULL'))
FROM etl.stg_sales_order_lines s
WHERE ISNULL(s.SD_QTY, 0) <= 0
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- -----------------------------------------------------------------------------
-- 2) SalesOrderLine: MERGE on LegacyCode = '<order>-<line>'.
-- -----------------------------------------------------------------------------
WITH src AS (
    SELECT
        CONCAT(s.SD_ORDNO, N'-', s.SD_LINE)          AS LegacyCode,
        o.SalesOrderId,
        CAST(s.SD_LINE AS int)                       AS LineNumber,
        p.ProductId,
        s.SD_QTY                                     AS Quantity,
        CAST(uom.target_value AS int)                AS UnitOfMeasureId,
        s.SD_PRICE                                   AS UnitPrice
    FROM etl.stg_sales_order_lines s
    JOIN dbo.SalesOrder o ON o.LegacyCode = CAST(s.SD_ORDNO AS nvarchar(30))
    JOIN dbo.Product p    ON p.LegacyCode = LTRIM(RTRIM(s.SD_ITEMNO))
    JOIN etl.lookup_map uom
      ON uom.project_id = @project_id AND uom.lookup_type = N'UnitOfMeasure'
     AND uom.source_value = LTRIM(RTRIM(s.SD_UOM))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
MERGE dbo.SalesOrderLine AS t
USING src ON t.LegacyCode = src.LegacyCode
WHEN MATCHED THEN UPDATE SET
    SalesOrderId = src.SalesOrderId, LineNumber = src.LineNumber, ProductId = src.ProductId,
    Quantity = src.Quantity, UnitOfMeasureId = src.UnitOfMeasureId, UnitPrice = src.UnitPrice
WHEN NOT MATCHED BY TARGET THEN
    INSERT (SalesOrderId, LineNumber, ProductId, Quantity, UnitOfMeasureId, UnitPrice, LegacyCode)
    VALUES (src.SalesOrderId, src.LineNumber, src.ProductId, src.Quantity, src.UnitOfMeasureId,
            src.UnitPrice, src.LegacyCode);

-- 3) Rows affected for the primary target - must directly follow the MERGE.
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'SalesOrderLines', N'dbo.SalesOrderLine', @@ROWCOUNT);
