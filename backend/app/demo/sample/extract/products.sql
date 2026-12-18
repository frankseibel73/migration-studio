-- Trident item master.
SELECT
    IM_ITEMNO,  -- SKU, char(15)
    IM_DESC,
    IM_UOM,     -- unit of measure code -> UnitOfMeasure lookup
    IM_COST,
    IM_PRICE,
    IM_VENDNO,  -- preferred vendor
    IM_ACTIVE,  -- 'Y' / 'N'
    IM_WEIGHT   -- pounds; Meridian stores kilograms
FROM dbo.ITEMMAST
