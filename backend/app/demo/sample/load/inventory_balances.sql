-- =============================================================================
-- InventoryBalances  warehouse_counts.csv  ->  Meridian dbo.InventoryBalance
-- Staging            etl.stg_inventory_balances (every column NVARCHAR(4000) text)
--                    Warehouse | Item | On_Hand_Qty | Last_Count_Date
-- Runs in ONE transaction; @run_id / @project_id come from SESSION_CONTEXT.
-- Depends on: Products.
--
-- The physical count sheet names warehouses ('Dallas DC'), Trident uses codes ('01');
-- the Warehouse lookup maps both. InventoryBalance has no LegacyCode: its natural key
-- is (WarehouseId, ProductId), so that is what the MERGE matches on.
-- Counts for inactive products are loaded as-is; the migration report flags them.
-- =============================================================================
DECLARE @run_id     int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

-- -----------------------------------------------------------------------------
-- 1) Rejects - one rule per INSERT, in precedence order; a row gets one reason.
-- -----------------------------------------------------------------------------

-- 1a) Warehouse name/code with no mapping in the Warehouse lookup.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'InventoryBalances', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unmapped warehouse ''', LTRIM(RTRIM(s.Warehouse)), N'''')
FROM etl.stg_inventory_balances s
WHERE NOT EXISTS (SELECT 1 FROM etl.lookup_map m
                  WHERE m.project_id = @project_id AND m.lookup_type = N'Warehouse'
                    AND m.source_value = LTRIM(RTRIM(s.Warehouse)));

-- 1b) SKU that is not in Meridian (typo on the count sheet, or a rejected product).
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'InventoryBalances', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unknown product ''', LTRIM(RTRIM(s.Item)), N'''')
FROM etl.stg_inventory_balances s
WHERE NOT EXISTS (SELECT 1 FROM dbo.Product p WHERE p.LegacyCode = LTRIM(RTRIM(s.Item)))
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1c) Quantity that is not a number at all.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'InventoryBalances', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Invalid quantity ''', LTRIM(RTRIM(s.On_Hand_Qty)), N'''')
FROM etl.stg_inventory_balances s
WHERE TRY_CONVERT(decimal(18,3), LTRIM(RTRIM(s.On_Hand_Qty))) IS NULL
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1d) Negative on-hand quantity (Meridian CHECK QuantityOnHand >= 0).
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'InventoryBalances', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Negative quantity ', LTRIM(RTRIM(s.On_Hand_Qty)))
FROM etl.stg_inventory_balances s
WHERE TRY_CONVERT(decimal(18,3), LTRIM(RTRIM(s.On_Hand_Qty))) < 0
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- 1e) A second count for the same warehouse + product: the first row in the file wins.
WITH counted AS (
    SELECT s._stg_row_id, s.Warehouse, s.Item,
           ROW_NUMBER() OVER (PARTITION BY wh.target_value, p.ProductId ORDER BY s._stg_row_id) AS n
    FROM etl.stg_inventory_balances s
    JOIN etl.lookup_map wh
      ON wh.project_id = @project_id AND wh.lookup_type = N'Warehouse'
     AND wh.source_value = LTRIM(RTRIM(s.Warehouse))
    JOIN dbo.Product p ON p.LegacyCode = LTRIM(RTRIM(s.Item))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'InventoryBalances', CAST(c._stg_row_id AS nvarchar(100)),
       CONCAT(N'Duplicate count for ''', LTRIM(RTRIM(c.Item)), N''' in ''', LTRIM(RTRIM(c.Warehouse)), N'''')
FROM counted c
WHERE c.n > 1;

-- -----------------------------------------------------------------------------
-- 2) InventoryBalance: MERGE on (WarehouseId, ProductId).
-- -----------------------------------------------------------------------------
WITH src AS (
    SELECT
        CAST(wh.target_value AS int)                             AS WarehouseId,
        p.ProductId,
        TRY_CONVERT(decimal(18,3), LTRIM(RTRIM(s.On_Hand_Qty)))  AS QuantityOnHand,
        -- the count sheet mixes ISO (2026-03-01) and US (03/01/2026) dates
        COALESCE(TRY_CONVERT(date, LTRIM(RTRIM(s.Last_Count_Date)), 23),
                 TRY_CONVERT(date, LTRIM(RTRIM(s.Last_Count_Date)), 101)) AS LastCountedOn
    FROM etl.stg_inventory_balances s
    JOIN etl.lookup_map wh
      ON wh.project_id = @project_id AND wh.lookup_type = N'Warehouse'
     AND wh.source_value = LTRIM(RTRIM(s.Warehouse))
    JOIN dbo.Product p ON p.LegacyCode = LTRIM(RTRIM(s.Item))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
MERGE dbo.InventoryBalance AS t
USING src ON t.WarehouseId = src.WarehouseId AND t.ProductId = src.ProductId
WHEN MATCHED THEN UPDATE SET
    QuantityOnHand = src.QuantityOnHand, LastCountedOn = src.LastCountedOn
WHEN NOT MATCHED BY TARGET THEN
    INSERT (WarehouseId, ProductId, QuantityOnHand, LastCountedOn)
    VALUES (src.WarehouseId, src.ProductId, src.QuantityOnHand, src.LastCountedOn);

-- 3) Rows affected for the primary target - must directly follow the MERGE.
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'InventoryBalances', N'dbo.InventoryBalance', @@ROWCOUNT);
