-- Trident vendor master.
SELECT
    VM_VENDNO,
    VM_NAME,
    VM_ADDR1,
    VM_CITY,
    VM_ST,
    VM_ZIP,
    VM_PHONE,
    VM_TERMS,   -- payment terms code -> PaymentTerms lookup
    VM_ACTIVE   -- 'Y' / 'N'
FROM dbo.VENDMAST
