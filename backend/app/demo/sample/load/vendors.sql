-- =============================================================================
-- Vendors     Trident dbo.VENDMAST  ->  Meridian dbo.Vendor
-- Staging     etl.stg_vendors
-- Runs in ONE transaction; @run_id / @project_id come from SESSION_CONTEXT.
-- =============================================================================
DECLARE @run_id     int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

-- 1) Rejects
-- 1a) Payment terms code with no mapping in the PaymentTerms lookup
--     (Vendor.PaymentTermId is NOT NULL in Meridian).
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'Vendors', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unmapped payment term ''', LTRIM(RTRIM(s.VM_TERMS)), N'''')
FROM etl.stg_vendors s
WHERE NOT EXISTS (SELECT 1 FROM etl.lookup_map m
                  WHERE m.project_id = @project_id AND m.lookup_type = N'PaymentTerms'
                    AND m.source_value = LTRIM(RTRIM(s.VM_TERMS)));

-- 2) Vendor: MERGE on LegacyCode (= trimmed VM_VENDNO).
WITH src AS (
    SELECT
        LTRIM(RTRIM(s.VM_VENDNO))                                  AS VendorNumber,
        LTRIM(RTRIM(s.VM_NAME))                                    AS Name,
        NULLIF(LTRIM(RTRIM(s.VM_PHONE)), N'')                      AS Phone,
        CAST(pt.target_value AS int)                               AS PaymentTermId,
        CASE WHEN LTRIM(RTRIM(s.VM_ACTIVE)) = N'Y' THEN 1 ELSE 0 END AS IsActive
    FROM etl.stg_vendors s
    JOIN etl.lookup_map pt
      ON pt.project_id = @project_id AND pt.lookup_type = N'PaymentTerms'
     AND pt.source_value = LTRIM(RTRIM(s.VM_TERMS))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
MERGE dbo.Vendor AS t
USING src ON t.LegacyCode = src.VendorNumber
WHEN MATCHED THEN UPDATE SET
    VendorNumber = src.VendorNumber, Name = src.Name, Phone = src.Phone,
    PaymentTermId = src.PaymentTermId, IsActive = src.IsActive
WHEN NOT MATCHED BY TARGET THEN
    INSERT (VendorNumber, LegacyCode, Name, Phone, PaymentTermId, IsActive)
    VALUES (src.VendorNumber, src.VendorNumber, src.Name, src.Phone, src.PaymentTermId, src.IsActive);

-- 3) Rows affected for the primary target - must directly follow the MERGE.
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'Vendors', N'dbo.Vendor', @@ROWCOUNT);
