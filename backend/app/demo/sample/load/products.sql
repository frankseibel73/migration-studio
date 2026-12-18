-- =============================================================================
-- Products    Trident dbo.ITEMMAST  ->  Meridian dbo.Product
-- Staging     etl.stg_products
-- Runs in ONE transaction; @run_id / @project_id come from SESSION_CONTEXT.
-- =============================================================================
DECLARE @run_id     int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

-- 1) Rejects
-- 1a) Unit of measure code with no mapping in the UnitOfMeasure lookup.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'Products', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unmapped unit of measure ''', LTRIM(RTRIM(s.IM_UOM)), N'''')
FROM etl.stg_products s
WHERE NOT EXISTS (SELECT 1 FROM etl.lookup_map m
                  WHERE m.project_id = @project_id AND m.lookup_type = N'UnitOfMeasure'
                    AND m.source_value = LTRIM(RTRIM(s.IM_UOM)));

-- 2) Product: MERGE on LegacyCode (= trimmed IM_ITEMNO, which is also the Sku).
--    Inactive items are migrated as inactive products, not dropped.
WITH src AS (
    SELECT
        LTRIM(RTRIM(s.IM_ITEMNO))                                  AS Sku,
        NULLIF(LTRIM(RTRIM(s.IM_DESC)), N'')                       AS Description,
        CAST(uom.target_value AS int)                              AS UnitOfMeasureId,
        s.IM_COST                                                  AS StandardCost,
        s.IM_PRICE                                                 AS ListPrice,
        v.VendorId                                                 AS PreferredVendorId,  -- optional
        CASE WHEN LTRIM(RTRIM(s.IM_ACTIVE)) = N'Y' THEN 1 ELSE 0 END AS IsActive,
        ROUND(s.IM_WEIGHT * 0.45359237, 3)                         AS WeightKg  -- lb -> kg
    FROM etl.stg_products s
    JOIN etl.lookup_map uom
      ON uom.project_id = @project_id AND uom.lookup_type = N'UnitOfMeasure'
     AND uom.source_value = LTRIM(RTRIM(s.IM_UOM))
    LEFT JOIN dbo.Vendor v ON v.LegacyCode = LTRIM(RTRIM(s.IM_VENDNO))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
MERGE dbo.Product AS t
USING src ON t.LegacyCode = src.Sku
WHEN MATCHED THEN UPDATE SET
    Sku = src.Sku, Description = src.Description, UnitOfMeasureId = src.UnitOfMeasureId,
    StandardCost = src.StandardCost, ListPrice = src.ListPrice,
    PreferredVendorId = src.PreferredVendorId, IsActive = src.IsActive, WeightKg = src.WeightKg
WHEN NOT MATCHED BY TARGET THEN
    INSERT (Sku, LegacyCode, Description, UnitOfMeasureId, StandardCost, ListPrice,
            PreferredVendorId, IsActive, WeightKg)
    VALUES (src.Sku, src.Sku, src.Description, src.UnitOfMeasureId, src.StandardCost, src.ListPrice,
            src.PreferredVendorId, src.IsActive, src.WeightKg);

-- 3) Rows affected for the primary target - must directly follow the MERGE.
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'Products', N'dbo.Product', @@ROWCOUNT);
