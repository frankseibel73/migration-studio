-- =============================================================================
-- PurchaseOrders  Trident dbo.POHDR  ->  Meridian dbo.PurchaseOrder
-- Staging         etl.stg_purchase_orders
-- Runs in ONE transaction; @run_id / @project_id come from SESSION_CONTEXT.
-- Depends on: Vendors.
-- =============================================================================
DECLARE @run_id     int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

-- -----------------------------------------------------------------------------
-- 1) Rejects - one rule per INSERT, in precedence order; a row gets one reason.
-- -----------------------------------------------------------------------------

-- 1a) Status code with no mapping in the OrderStatus lookup.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'PurchaseOrders', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unmapped order status ''', LTRIM(RTRIM(s.PH_STAT)), N'''')
FROM etl.stg_purchase_orders s
WHERE NOT EXISTS (SELECT 1 FROM etl.lookup_map m
                  WHERE m.project_id = @project_id AND m.lookup_type = N'OrderStatus'
                    AND m.source_value = LTRIM(RTRIM(s.PH_STAT)));

-- 1b) Order date that is not a real yyyymmdd date.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'PurchaseOrders', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Invalid order date ''', LTRIM(RTRIM(s.PH_ORDDT)), N'''')
FROM etl.stg_purchase_orders s
WHERE TRY_CONVERT(date, s.PH_ORDDT, 112) IS NULL
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1c) Vendor that is not in Meridian.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'PurchaseOrders', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unknown vendor ''', LTRIM(RTRIM(s.PH_VENDNO)), N'''')
FROM etl.stg_purchase_orders s
WHERE NOT EXISTS (SELECT 1 FROM dbo.Vendor v WHERE v.LegacyCode = LTRIM(RTRIM(s.PH_VENDNO)))
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1d) Warehouse code with no mapping in the Warehouse lookup.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'PurchaseOrders', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unmapped warehouse ''', LTRIM(RTRIM(s.PH_WHSE)), N'''')
FROM etl.stg_purchase_orders s
WHERE NOT EXISTS (SELECT 1 FROM etl.lookup_map m
                  WHERE m.project_id = @project_id AND m.lookup_type = N'Warehouse'
                    AND m.source_value = LTRIM(RTRIM(s.PH_WHSE)))
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- -----------------------------------------------------------------------------
-- 2) PurchaseOrder: MERGE on LegacyCode (= PH_PONO as text, also the OrderNumber).
-- -----------------------------------------------------------------------------
WITH src AS (
    SELECT
        CAST(s.PH_PONO AS nvarchar(20))              AS OrderNumber,
        v.VendorId,
        TRY_CONVERT(date, s.PH_ORDDT, 112)           AS OrderDate,
        CAST(st.target_value AS int)                 AS OrderStatusId,
        CAST(wh.target_value AS int)                 AS WarehouseId
    FROM etl.stg_purchase_orders s
    JOIN dbo.Vendor v ON v.LegacyCode = LTRIM(RTRIM(s.PH_VENDNO))
    JOIN etl.lookup_map st
      ON st.project_id = @project_id AND st.lookup_type = N'OrderStatus'
     AND st.source_value = LTRIM(RTRIM(s.PH_STAT))
    JOIN etl.lookup_map wh
      ON wh.project_id = @project_id AND wh.lookup_type = N'Warehouse'
     AND wh.source_value = LTRIM(RTRIM(s.PH_WHSE))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
MERGE dbo.PurchaseOrder AS t
USING src ON t.LegacyCode = src.OrderNumber
WHEN MATCHED THEN UPDATE SET
    OrderNumber = src.OrderNumber, VendorId = src.VendorId, OrderDate = src.OrderDate,
    OrderStatusId = src.OrderStatusId, WarehouseId = src.WarehouseId
WHEN NOT MATCHED BY TARGET THEN
    INSERT (OrderNumber, LegacyCode, VendorId, OrderDate, OrderStatusId, WarehouseId)
    VALUES (src.OrderNumber, src.OrderNumber, src.VendorId, src.OrderDate, src.OrderStatusId,
            src.WarehouseId);

-- 3) Rows affected for the primary target - must directly follow the MERGE.
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'PurchaseOrders', N'dbo.PurchaseOrder', @@ROWCOUNT);
