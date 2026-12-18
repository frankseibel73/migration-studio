-- =============================================================================
-- PurchaseOrderLines  Trident dbo.PODTL  ->  Meridian dbo.PurchaseOrderLine
-- Staging             etl.stg_purchase_order_lines
-- Runs in ONE transaction; @run_id / @project_id come from SESSION_CONTEXT.
-- Depends on: PurchaseOrders, Products.
-- =============================================================================
DECLARE @run_id     int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

-- -----------------------------------------------------------------------------
-- 1) Rejects - one rule per INSERT, in precedence order; a row gets one reason.
-- -----------------------------------------------------------------------------

-- 1a) Parent purchase order is not in Meridian (rejected header or orphan line).
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'PurchaseOrderLines', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Parent purchase order ', s.PD_PONO, N' not loaded')
FROM etl.stg_purchase_order_lines s
WHERE NOT EXISTS (SELECT 1 FROM dbo.PurchaseOrder o
                  WHERE o.LegacyCode = CAST(s.PD_PONO AS nvarchar(30)));

-- 1b) Product that is not in Meridian.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'PurchaseOrderLines', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unknown product ''', LTRIM(RTRIM(s.PD_ITEMNO)), N'''')
FROM etl.stg_purchase_order_lines s
WHERE NOT EXISTS (SELECT 1 FROM dbo.Product p WHERE p.LegacyCode = LTRIM(RTRIM(s.PD_ITEMNO)))
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1c) Quantity must be positive (Meridian CHECK Quantity > 0).
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'PurchaseOrderLines', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Non-positive quantity ', ISNULL(CAST(s.PD_QTY AS nvarchar(40)), N'NULL'))
FROM etl.stg_purchase_order_lines s
WHERE ISNULL(s.PD_QTY, 0) <= 0
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- -----------------------------------------------------------------------------
-- 2) PurchaseOrderLine: MERGE on LegacyCode = '<po>-<line>'.
--    Trident stores no UoM on PO lines; quantities are in the product's unit.
-- -----------------------------------------------------------------------------
WITH src AS (
    SELECT
        CONCAT(s.PD_PONO, N'-', s.PD_LINE)           AS LegacyCode,
        o.PurchaseOrderId,
        CAST(s.PD_LINE AS int)                       AS LineNumber,
        p.ProductId,
        s.PD_QTY                                     AS Quantity,
        ISNULL(s.PD_COST, 0)                         AS UnitCost
    FROM etl.stg_purchase_order_lines s
    JOIN dbo.PurchaseOrder o ON o.LegacyCode = CAST(s.PD_PONO AS nvarchar(30))
    JOIN dbo.Product p       ON p.LegacyCode = LTRIM(RTRIM(s.PD_ITEMNO))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
MERGE dbo.PurchaseOrderLine AS t
USING src ON t.LegacyCode = src.LegacyCode
WHEN MATCHED THEN UPDATE SET
    PurchaseOrderId = src.PurchaseOrderId, LineNumber = src.LineNumber, ProductId = src.ProductId,
    Quantity = src.Quantity, UnitCost = src.UnitCost
WHEN NOT MATCHED BY TARGET THEN
    INSERT (PurchaseOrderId, LineNumber, ProductId, Quantity, UnitCost, LegacyCode)
    VALUES (src.PurchaseOrderId, src.LineNumber, src.ProductId, src.Quantity, src.UnitCost,
            src.LegacyCode);

-- 3) Rows affected for the primary target - must directly follow the MERGE.
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'PurchaseOrderLines', N'dbo.PurchaseOrderLine', @@ROWCOUNT);
