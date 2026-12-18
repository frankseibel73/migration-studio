-- Trident customer master, extracted as-is: trimming, splitting and code translation
-- happen in the load script so staging stays a faithful copy of the legacy data.
SELECT
    CM_CUSTNO,   -- customer number, char(8)
    CM_NAME,
    CM_ADDR1,
    CM_ADDR2,
    CM_CITY,
    CM_ST,
    CM_ZIP,
    CM_PHONE,
    CM_CONTACT,  -- 'LAST, FIRST' in upper case
    CM_EMAIL,    -- free text in Trident; some values are malformed
    CM_TERMS,    -- payment terms code -> PaymentTerms lookup
    CM_CRLMT,
    CM_ACTIVE,   -- 'Y' / 'N'
    CM_OPENDT    -- yyyymmdd as char(8)
FROM dbo.CUSTMAST
