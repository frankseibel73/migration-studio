-- Meridian Cloud ERP (fictional modern system).
CREATE TABLE dbo.PaymentTerm (
    PaymentTermId int IDENTITY(1,1) PRIMARY KEY,
    Name          nvarchar(50) NOT NULL UNIQUE,
    DueDays       int NOT NULL,
    LegacyCode    nvarchar(30) NULL
);
GO
CREATE TABLE dbo.UnitOfMeasure (
    UnitOfMeasureId int IDENTITY(1,1) PRIMARY KEY,
    Code            nvarchar(10) NOT NULL UNIQUE,
    Name            nvarchar(50) NOT NULL,
    LegacyCode      nvarchar(30) NULL
);
GO
CREATE TABLE dbo.OrderStatus (
    OrderStatusId int IDENTITY(1,1) PRIMARY KEY,
    Name          nvarchar(30) NOT NULL UNIQUE,
    LegacyCode    nvarchar(30) NULL
);
GO
CREATE TABLE dbo.ShippingMethod (
    ShippingMethodId int IDENTITY(1,1) PRIMARY KEY,
    Name             nvarchar(50) NOT NULL UNIQUE,
    LegacyCode       nvarchar(30) NULL
);
GO
CREATE TABLE dbo.Warehouse (
    WarehouseId int IDENTITY(1,1) PRIMARY KEY,
    Code        nvarchar(10) NOT NULL UNIQUE,
    Name        nvarchar(50) NOT NULL,
    LegacyCode  nvarchar(30) NULL
);
GO
CREATE TABLE dbo.Customer (
    CustomerId     int IDENTITY(1,1) PRIMARY KEY,
    CustomerNumber nvarchar(20) NOT NULL UNIQUE,
    LegacyCode     nvarchar(30) NULL,
    Name           nvarchar(100) NOT NULL,
    Email          nvarchar(254) NULL CONSTRAINT CK_Customer_Email CHECK (Email LIKE '%_@_%._%'),
    Phone          nvarchar(30) NULL,
    PaymentTermId  int NOT NULL CONSTRAINT FK_Customer_Term REFERENCES dbo.PaymentTerm(PaymentTermId),
    CreditLimit    decimal(18,2) NULL CONSTRAINT CK_Customer_Credit CHECK (CreditLimit >= 0),
    IsActive       bit NOT NULL CONSTRAINT DF_Customer_Active DEFAULT 1,
    CustomerSince  date NULL,
    CreatedAt      datetime2 NOT NULL CONSTRAINT DF_Customer_Created DEFAULT sysutcdatetime()
);
GO
CREATE UNIQUE INDEX UX_Customer_Legacy ON dbo.Customer(LegacyCode) WHERE LegacyCode IS NOT NULL;
GO
CREATE TABLE dbo.CustomerAddress (
    CustomerAddressId int IDENTITY(1,1) PRIMARY KEY,
    CustomerId        int NOT NULL CONSTRAINT FK_CustAddr_Customer REFERENCES dbo.Customer(CustomerId),
    AddressType       nvarchar(10) NOT NULL CONSTRAINT CK_CustAddr_Type CHECK (AddressType IN ('Billing','Shipping')),
    Line1             nvarchar(100) NOT NULL,
    Line2             nvarchar(100) NULL,
    City              nvarchar(60) NULL,
    Region            nvarchar(30) NULL,
    PostalCode        nvarchar(20) NULL,
    Country           char(2) NOT NULL CONSTRAINT DF_CustAddr_Country DEFAULT 'US',
    LegacyCode        nvarchar(30) NULL
);
GO
CREATE UNIQUE INDEX UX_CustomerAddress_Legacy ON dbo.CustomerAddress(LegacyCode) WHERE LegacyCode IS NOT NULL;
GO
CREATE TABLE dbo.Contact (
    ContactId  int IDENTITY(1,1) PRIMARY KEY,
    CustomerId int NOT NULL CONSTRAINT FK_Contact_Customer REFERENCES dbo.Customer(CustomerId),
    FirstName  nvarchar(60) NULL,
    LastName   nvarchar(60) NULL,
    Email      nvarchar(254) NULL,
    IsPrimary  bit NOT NULL CONSTRAINT DF_Contact_Primary DEFAULT 0,
    LegacyCode nvarchar(30) NULL
);
GO
CREATE UNIQUE INDEX UX_Contact_Legacy ON dbo.Contact(LegacyCode) WHERE LegacyCode IS NOT NULL;
GO
CREATE TABLE dbo.Vendor (
    VendorId      int IDENTITY(1,1) PRIMARY KEY,
    VendorNumber  nvarchar(20) NOT NULL UNIQUE,
    LegacyCode    nvarchar(30) NULL,
    Name          nvarchar(100) NOT NULL,
    Phone         nvarchar(30) NULL,
    PaymentTermId int NOT NULL CONSTRAINT FK_Vendor_Term REFERENCES dbo.PaymentTerm(PaymentTermId),
    IsActive      bit NOT NULL CONSTRAINT DF_Vendor_Active DEFAULT 1
);
GO
CREATE UNIQUE INDEX UX_Vendor_Legacy ON dbo.Vendor(LegacyCode) WHERE LegacyCode IS NOT NULL;
GO
CREATE TABLE dbo.Product (
    ProductId         int IDENTITY(1,1) PRIMARY KEY,
    Sku               nvarchar(30) NOT NULL UNIQUE,
    LegacyCode        nvarchar(30) NULL,
    Description       nvarchar(200) NULL,
    UnitOfMeasureId   int NOT NULL CONSTRAINT FK_Product_Uom REFERENCES dbo.UnitOfMeasure(UnitOfMeasureId),
    StandardCost      decimal(18,4) NULL,
    ListPrice         decimal(18,2) NULL CONSTRAINT CK_Product_Price CHECK (ListPrice >= 0),
    PreferredVendorId int NULL CONSTRAINT FK_Product_Vendor REFERENCES dbo.Vendor(VendorId),
    IsActive          bit NOT NULL CONSTRAINT DF_Product_Active DEFAULT 1,
    WeightKg          decimal(9,3) NULL
);
GO
CREATE UNIQUE INDEX UX_Product_Legacy ON dbo.Product(LegacyCode) WHERE LegacyCode IS NOT NULL;
GO
CREATE TABLE dbo.SalesOrder (
    SalesOrderId      int IDENTITY(1,1) PRIMARY KEY,
    OrderNumber       nvarchar(20) NOT NULL UNIQUE,
    LegacyCode        nvarchar(30) NULL,
    CustomerId        int NOT NULL CONSTRAINT FK_SO_Customer REFERENCES dbo.Customer(CustomerId),
    OrderDate         date NOT NULL,
    RequestedShipDate date NULL,
    OrderStatusId     int NOT NULL CONSTRAINT FK_SO_Status REFERENCES dbo.OrderStatus(OrderStatusId),
    ShippingMethodId  int NULL CONSTRAINT FK_SO_Ship REFERENCES dbo.ShippingMethod(ShippingMethodId),
    WarehouseId       int NOT NULL CONSTRAINT FK_SO_Whse REFERENCES dbo.Warehouse(WarehouseId),
    CustomerPO        nvarchar(40) NULL
);
GO
CREATE UNIQUE INDEX UX_SalesOrder_Legacy ON dbo.SalesOrder(LegacyCode) WHERE LegacyCode IS NOT NULL;
GO
CREATE TABLE dbo.SalesOrderLine (
    SalesOrderLineId int IDENTITY(1,1) PRIMARY KEY,
    SalesOrderId     int NOT NULL CONSTRAINT FK_SOL_Order REFERENCES dbo.SalesOrder(SalesOrderId),
    LineNumber       int NOT NULL,
    ProductId        int NOT NULL CONSTRAINT FK_SOL_Product REFERENCES dbo.Product(ProductId),
    Quantity         decimal(18,3) NOT NULL CONSTRAINT CK_SOL_Qty CHECK (Quantity > 0),
    UnitOfMeasureId  int NOT NULL CONSTRAINT FK_SOL_Uom REFERENCES dbo.UnitOfMeasure(UnitOfMeasureId),
    UnitPrice        decimal(18,2) NOT NULL,
    LegacyCode       nvarchar(30) NULL,
    CONSTRAINT UX_SOL_Line UNIQUE (SalesOrderId, LineNumber)
);
GO
CREATE UNIQUE INDEX UX_SalesOrderLine_Legacy ON dbo.SalesOrderLine(LegacyCode) WHERE LegacyCode IS NOT NULL;
GO
CREATE TABLE dbo.PurchaseOrder (
    PurchaseOrderId int IDENTITY(1,1) PRIMARY KEY,
    OrderNumber     nvarchar(20) NOT NULL UNIQUE,
    LegacyCode      nvarchar(30) NULL,
    VendorId        int NOT NULL CONSTRAINT FK_PO_Vendor REFERENCES dbo.Vendor(VendorId),
    OrderDate       date NOT NULL,
    OrderStatusId   int NOT NULL CONSTRAINT FK_PO_Status REFERENCES dbo.OrderStatus(OrderStatusId),
    WarehouseId     int NOT NULL CONSTRAINT FK_PO_Whse REFERENCES dbo.Warehouse(WarehouseId)
);
GO
CREATE UNIQUE INDEX UX_PurchaseOrder_Legacy ON dbo.PurchaseOrder(LegacyCode) WHERE LegacyCode IS NOT NULL;
GO
CREATE TABLE dbo.PurchaseOrderLine (
    PurchaseOrderLineId int IDENTITY(1,1) PRIMARY KEY,
    PurchaseOrderId     int NOT NULL CONSTRAINT FK_POL_Order REFERENCES dbo.PurchaseOrder(PurchaseOrderId),
    LineNumber          int NOT NULL,
    ProductId           int NOT NULL CONSTRAINT FK_POL_Product REFERENCES dbo.Product(ProductId),
    Quantity            decimal(18,3) NOT NULL CONSTRAINT CK_POL_Qty CHECK (Quantity > 0),
    UnitCost            decimal(18,4) NOT NULL,
    LegacyCode          nvarchar(30) NULL,
    CONSTRAINT UX_POL_Line UNIQUE (PurchaseOrderId, LineNumber)
);
GO
CREATE UNIQUE INDEX UX_PurchaseOrderLine_Legacy ON dbo.PurchaseOrderLine(LegacyCode) WHERE LegacyCode IS NOT NULL;
GO
CREATE TABLE dbo.InventoryBalance (
    WarehouseId    int NOT NULL CONSTRAINT FK_Inv_Whse REFERENCES dbo.Warehouse(WarehouseId),
    ProductId      int NOT NULL CONSTRAINT FK_Inv_Product REFERENCES dbo.Product(ProductId),
    QuantityOnHand decimal(18,3) NOT NULL CONSTRAINT CK_Inv_Qty CHECK (QuantityOnHand >= 0),
    LastCountedOn  date NULL,
    CONSTRAINT PK_InventoryBalance PRIMARY KEY (WarehouseId, ProductId)
);
GO
