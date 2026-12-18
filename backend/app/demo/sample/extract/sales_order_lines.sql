-- Trident sales order lines. Taken without a join to SOHDR on purpose: orphan lines
-- must reach staging so the load can report them instead of silently dropping them.
SELECT
    SD_ORDNO,
    SD_LINE,
    SD_ITEMNO,
    SD_QTY,
    SD_UOM,    -- unit of measure code -> UnitOfMeasure lookup
    SD_PRICE
FROM dbo.SODTL
