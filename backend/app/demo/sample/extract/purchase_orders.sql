-- Trident purchase order headers.
SELECT
    PH_PONO,
    PH_VENDNO,
    PH_ORDDT,   -- yyyymmdd as char(8)
    PH_STAT,    -- status code -> OrderStatus lookup
    PH_WHSE     -- warehouse code -> Warehouse lookup
FROM dbo.POHDR
