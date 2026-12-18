-- =============================================================================
-- Customers   Trident dbo.CUSTMAST  ->  Meridian dbo.Customer
--             also writes dbo.CustomerAddress (billing) and dbo.Contact (primary)
-- Staging     etl.stg_customers
--
-- Migration Studio runs this whole script in ONE transaction (XACT_ABORT ON):
-- any error rolls back every insert below, rejects included.
-- =============================================================================
DECLARE @run_id     int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

-- -----------------------------------------------------------------------------
-- 1) Rejects - one rule per INSERT, in precedence order. Each rule skips rows an
--    earlier rule already rejected, so a staging row carries at most one reason.
-- -----------------------------------------------------------------------------

-- 1a) Duplicate customer: same name and ZIP (trimmed) as a customer with a lower
--     number. Trident never enforced uniqueness; the lowest number is the survivor.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'Customers', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Duplicate of customer ', d.survivor)
FROM etl.stg_customers s
CROSS APPLY (
    SELECT MIN(LTRIM(RTRIM(o.CM_CUSTNO))) AS survivor
    FROM etl.stg_customers o
    WHERE LTRIM(RTRIM(o.CM_NAME))   = LTRIM(RTRIM(s.CM_NAME))
      AND LTRIM(RTRIM(o.CM_ZIP))    = LTRIM(RTRIM(s.CM_ZIP))
      AND LTRIM(RTRIM(o.CM_CUSTNO)) < LTRIM(RTRIM(s.CM_CUSTNO))
) d
WHERE d.survivor IS NOT NULL;

-- 1b) Payment terms code with no mapping in the PaymentTerms lookup.
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'Customers', CAST(s._stg_row_id AS nvarchar(100)),
       CONCAT(N'Unmapped payment term ''', LTRIM(RTRIM(s.CM_TERMS)), N'''')
FROM etl.stg_customers s
WHERE NOT EXISTS (SELECT 1 FROM etl.lookup_map m
                  WHERE m.project_id = @project_id AND m.lookup_type = N'PaymentTerms'
                    AND m.source_value = LTRIM(RTRIM(s.CM_TERMS)))
  AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                  WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));

-- -----------------------------------------------------------------------------
-- 2) Customer: MERGE on LegacyCode (= trimmed CM_CUSTNO) so re-runs update in place.
-- -----------------------------------------------------------------------------
WITH src AS (
    SELECT
        LTRIM(RTRIM(s.CM_CUSTNO))                                  AS CustomerNumber,
        LTRIM(RTRIM(s.CM_NAME))                                    AS Name,
        -- Meridian has CHECK (Email LIKE '%_@_%._%'): a malformed address loads as NULL
        -- instead of failing the whole customer.
        CASE WHEN LTRIM(RTRIM(s.CM_EMAIL)) LIKE N'%_@_%._%'
             THEN LTRIM(RTRIM(s.CM_EMAIL)) END                     AS Email,
        NULLIF(LTRIM(RTRIM(s.CM_PHONE)), N'')                      AS Phone,
        CAST(pt.target_value AS int)                               AS PaymentTermId,
        s.CM_CRLMT                                                 AS CreditLimit,
        CASE WHEN LTRIM(RTRIM(s.CM_ACTIVE)) = N'Y' THEN 1 ELSE 0 END AS IsActive,
        TRY_CONVERT(date, s.CM_OPENDT, 112)                        AS CustomerSince  -- yyyymmdd
    FROM etl.stg_customers s
    JOIN etl.lookup_map pt
      ON pt.project_id = @project_id AND pt.lookup_type = N'PaymentTerms'
     AND pt.source_value = LTRIM(RTRIM(s.CM_TERMS))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
MERGE dbo.Customer AS t
USING src ON t.LegacyCode = src.CustomerNumber
WHEN MATCHED THEN UPDATE SET
    CustomerNumber = src.CustomerNumber,
    Name           = src.Name,
    Email          = src.Email,
    Phone          = src.Phone,
    PaymentTermId  = src.PaymentTermId,
    CreditLimit    = src.CreditLimit,
    IsActive       = src.IsActive,
    CustomerSince  = src.CustomerSince
WHEN NOT MATCHED BY TARGET THEN
    INSERT (CustomerNumber, LegacyCode, Name, Email, Phone, PaymentTermId, CreditLimit, IsActive, CustomerSince)
    VALUES (src.CustomerNumber, src.CustomerNumber, src.Name, src.Email, src.Phone, src.PaymentTermId,
            src.CreditLimit, src.IsActive, src.CustomerSince);

-- 3) Rows affected for the primary target - must directly follow the MERGE.
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'Customers', N'dbo.Customer', @@ROWCOUNT);

-- -----------------------------------------------------------------------------
-- 4) Secondary targets, for customers that are now in Meridian.
-- -----------------------------------------------------------------------------

-- 4a) Billing address: Trident keeps one address on the customer record.
WITH src AS (
    SELECT
        c.CustomerId,
        CONCAT(c.LegacyCode, N'-BILL')               AS LegacyCode,
        ISNULL(LTRIM(RTRIM(s.CM_ADDR1)), N'')        AS Line1,
        NULLIF(LTRIM(RTRIM(s.CM_ADDR2)), N'')        AS Line2,
        NULLIF(LTRIM(RTRIM(s.CM_CITY)), N'')         AS City,
        NULLIF(LTRIM(RTRIM(s.CM_ST)), N'')           AS Region,
        NULLIF(LTRIM(RTRIM(s.CM_ZIP)), N'')          AS PostalCode
    FROM etl.stg_customers s
    JOIN dbo.Customer c ON c.LegacyCode = LTRIM(RTRIM(s.CM_CUSTNO))
    WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
)
MERGE dbo.CustomerAddress AS t
USING src ON t.LegacyCode = src.LegacyCode
WHEN MATCHED THEN UPDATE SET
    CustomerId = src.CustomerId, AddressType = N'Billing', Line1 = src.Line1, Line2 = src.Line2,
    City = src.City, Region = src.Region, PostalCode = src.PostalCode, Country = 'US'
WHEN NOT MATCHED BY TARGET THEN
    INSERT (CustomerId, AddressType, Line1, Line2, City, Region, PostalCode, Country, LegacyCode)
    VALUES (src.CustomerId, N'Billing', src.Line1, src.Line2, src.City, src.Region, src.PostalCode, 'US',
            src.LegacyCode);

INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'Customers', N'dbo.CustomerAddress', @@ROWCOUNT);

-- 4b) Primary contact: CM_CONTACT holds 'LAST, FIRST' in upper case. Split on the
--     comma and title-case each part (simple rule: 'O'BRIEN' becomes 'O'brien').
WITH split AS (
    SELECT
        c.CustomerId,
        c.LegacyCode,
        c.Email,                                     -- already cleaned on the customer
        LTRIM(RTRIM(s.CM_CONTACT))                   AS FullName,
        CHARINDEX(N',', s.CM_CONTACT)                AS Comma,
        s.CM_CONTACT
    FROM etl.stg_customers s
    JOIN dbo.Customer c ON c.LegacyCode = LTRIM(RTRIM(s.CM_CUSTNO))
    WHERE NULLIF(LTRIM(RTRIM(s.CM_CONTACT)), N'') IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM etl.rejects r
                      WHERE r.run_id = @run_id AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)))
), parts AS (
    SELECT
        CustomerId, LegacyCode, Email,
        CASE WHEN Comma > 0 THEN LTRIM(RTRIM(LEFT(CM_CONTACT, Comma - 1))) ELSE FullName END AS LastRaw,
        CASE WHEN Comma > 0 THEN LTRIM(RTRIM(SUBSTRING(CM_CONTACT, Comma + 1, 100))) END     AS FirstRaw
    FROM split
), src AS (
    SELECT
        CustomerId,
        CONCAT(LegacyCode, N'-CONTACT')                                      AS LegacyCode,
        NULLIF(UPPER(LEFT(FirstRaw, 1)) + LOWER(SUBSTRING(FirstRaw, 2, 60)), N'') AS FirstName,
        NULLIF(UPPER(LEFT(LastRaw, 1))  + LOWER(SUBSTRING(LastRaw, 2, 60)), N'')  AS LastName,
        Email
    FROM parts
)
MERGE dbo.Contact AS t
USING src ON t.LegacyCode = src.LegacyCode
WHEN MATCHED THEN UPDATE SET
    CustomerId = src.CustomerId, FirstName = src.FirstName, LastName = src.LastName,
    Email = src.Email, IsPrimary = 1
WHEN NOT MATCHED BY TARGET THEN
    INSERT (CustomerId, FirstName, LastName, Email, IsPrimary, LegacyCode)
    VALUES (src.CustomerId, src.FirstName, src.LastName, src.Email, 1, src.LegacyCode);

INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'Customers', N'dbo.Contact', @@ROWCOUNT);
