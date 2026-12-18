-- Trident purchase order lines (no join to POHDR, see sales_order_lines.sql).
SELECT
    PD_PONO,
    PD_LINE,
    PD_ITEMNO,
    PD_QTY,
    PD_COST
FROM dbo.PODTL
