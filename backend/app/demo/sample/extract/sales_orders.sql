-- Trident sales order headers.
SELECT
    SH_ORDNO,
    SH_CUSTNO,
    SH_ORDDT,    -- yyyymmdd as char(8); a few values are not real dates
    SH_SHIPDT,   -- requested ship date, yyyymmdd
    SH_STAT,     -- status code -> OrderStatus lookup
    SH_SHIPVIA,  -- carrier code -> ShippingMethod lookup
    SH_WHSE,     -- warehouse code -> Warehouse lookup
    SH_PONUM     -- customer's PO number
FROM dbo.SOHDR
