-- =============================================================================
-- SalesOrders  Trident dbo.SOHDR  ->  Meridian dbo.SalesOrder
-- Staging      etl.stg_sales_orders
-- Runs in ONE transaction; @run_id / @project_id come from SESSION_CONTEXT.
-- Depends on: Customers (CustomerId is resolved through Customer.LegacyCode).
-- =============================================================================
DECLARE @run_id     int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

-- -----------------------------------------------------------------------------
-- 1) Rejects - one rule per INSERT, in precedence order; a row gets one reason.
-- -----------------------------------------------------------------------------

-- 1a) Status code with no mapping in the OrderStatus lookup.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'SalesOrders', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unmapped order status ''', LTRIM(RTRIM(s.SH_STAT)), N'''')
FROM etl.stg_sales_orders s
WHERE NOT EXISTS (SELECT 1 FROM etl.lookup_map m
                  WHERE m.project_id = @project_id AND m.lookup_type = N'OrderStatus'
                    AND m.source_value = LTRIM(RTRIM(s.SH_STAT)));

-- 1b) Order date that is not a real yyyymmdd date (e.g. '00000000', month 13).
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'SalesOrders', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Invalid order date ''', LTRIM(RTRIM(s.SH_ORDDT)), N'''')
FROM etl.stg_sales_orders s
WHERE TRY_CONVERT(date, s.SH_ORDDT, 112) IS NULL
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1c) Customer that is not in Meridian (never existed, or was itself rejected).
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'SalesOrders', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unknown customer ''', LTRIM(RTRIM(s.SH_CUSTNO)), N'''')
FROM etl.stg_sales_orders s
WHERE NOT EXISTS (SELECT 1 FROM dbo.Customer c WHERE c.LegacyCode = LTRIM(RTRIM(s.SH_CUSTNO)))
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1d) Warehouse code with no mapping in the Warehouse lookup (WarehouseId is NOT NULL).
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'SalesOrders', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unmapped warehouse ''', LTRIM(RTRIM(s.SH_WHSE)), N'''')
FROM etl.stg_sales_orders s
WHERE NOT EXISTS (SELECT 1 FROM etl.lookup_map m
                  WHERE m.project_id = @project_id AND m.lookup_type = N'Warehouse'
                    AND m.source_value = LTRIM(RTRIM(s.SH_WHSE)))
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- -----------------------------------------------------------------------------
-- 2) SalesOrder: MERGE on LegacyCode (= SH_ORDNO as text, also the OrderNumber).
-- -----------------------------------------------------------------------------
WITH src AS (
    SELECT
        CAST(s.SH_ORDNO AS nvarchar(20))             AS OrderNumber,
        c.CustomerId,
        TRY_CONVERT(date, s.SH_ORDDT, 112)           AS OrderDate,
        TRY_CONVERT(date, s.SH_SHIPDT, 112)          AS RequestedShipDate,
        CAST(st.target_value AS int)                 AS OrderStatusId,
        CAST(sm.target_value AS int)                 AS ShippingMethodId,  -- optional in Meridian
        CAST(wh.target_value AS int)                 AS WarehouseId,
        NULLIF(LTRIM(RTRIM(s.SH_PONUM)), N'')        AS CustomerPO
    FROM etl.stg_sales_orders s
    JOIN dbo.Customer c ON c.LegacyCode = LTRIM(RTRIM(s.SH_CUSTNO))
    JOIN etl.lookup_map st
      ON st.project_id = @project_id AND st.lookup_type = N'OrderStatus'
     AND st.source_value = LTRIM(RTRIM(s.SH_STAT))
    JOIN etl.lookup_map wh
      ON wh.project_id = @project_id AND wh.lookup_type = N'Warehouse'
     AND wh.source_value = LTRIM(RTRIM(s.SH_WHSE))
    LEFT JOIN etl.lookup_map sm
      ON sm.project_id = @project_id AND sm.lookup_type = N'ShippingMethod'
     AND sm.source_value = LTRIM(RTRIM(s.SH_SHIPVIA))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
MERGE dbo.SalesOrder AS t
USING src ON t.LegacyCode = src.OrderNumber
WHEN MATCHED THEN UPDATE SET
    OrderNumber = src.OrderNumber, CustomerId = src.CustomerId, OrderDate = src.OrderDate,
    RequestedShipDate = src.RequestedShipDate, OrderStatusId = src.OrderStatusId,
    ShippingMethodId = src.ShippingMethodId, WarehouseId = src.WarehouseId, CustomerPO = src.CustomerPO
WHEN NOT MATCHED BY TARGET THEN
    INSERT (OrderNumber, LegacyCode, CustomerId, OrderDate, RequestedShipDate, OrderStatusId,
            ShippingMethodId, WarehouseId, CustomerPO)
    VALUES (src.OrderNumber, src.OrderNumber, src.CustomerId, src.OrderDate, src.RequestedShipDate,
            src.OrderStatusId, src.ShippingMethodId, src.WarehouseId, src.CustomerPO);

-- 3) Rows affected for the primary target - must directly follow the MERGE.
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'SalesOrders', N'dbo.SalesOrder', @@ROWCOUNT);
