-- Trident ERP v4 (fictional legacy system). Everything is CHAR; values carry trailing spaces.
CREATE TABLE dbo.CODES (
    CD_TYPE   char(4)     NOT NULL,
    CD_CODE   char(6)     NOT NULL,
    CD_DESC   varchar(40) NULL,
    CD_ACTIVE char(1)     NULL,
    CONSTRAINT PK_CODES PRIMARY KEY (CD_TYPE, CD_CODE)
);
GO
CREATE TABLE dbo.CUSTMAST (
    CM_CUSTNO  char(8)      NOT NULL PRIMARY KEY,
    CM_NAME    varchar(40)  NULL,
    CM_ADDR1   varchar(40)  NULL,
    CM_ADDR2   varchar(40)  NULL,
    CM_CITY    varchar(25)  NULL,
    CM_ST      char(2)      NULL,
    CM_ZIP     char(10)     NULL,
    CM_PHONE   varchar(20)  NULL,
    CM_CONTACT varchar(40)  NULL,
    CM_EMAIL   varchar(60)  NULL,
    CM_TERMS   char(6)      NULL,
    CM_CRLMT   decimal(11,2) NULL,
    CM_ACTIVE  char(1)      NULL,
    CM_OPENDT  char(8)      NULL
);
GO
CREATE TABLE dbo.VENDMAST (
    VM_VENDNO char(8)     NOT NULL PRIMARY KEY,
    VM_NAME   varchar(40) NULL,
    VM_ADDR1  varchar(40) NULL,
    VM_CITY   varchar(25) NULL,
    VM_ST     char(2)     NULL,
    VM_ZIP    char(10)    NULL,
    VM_PHONE  varchar(20) NULL,
    VM_TERMS  char(6)     NULL,
    VM_ACTIVE char(1)     NULL
);
GO
CREATE TABLE dbo.ITEMMAST (
    IM_ITEMNO char(15)      NOT NULL PRIMARY KEY,
    IM_DESC   varchar(40)   NULL,
    IM_UOM    char(6)       NULL,
    IM_COST   decimal(11,4) NULL,
    IM_PRICE  decimal(11,2) NULL,
    IM_VENDNO char(8)       NULL,
    IM_ACTIVE char(1)       NULL,
    IM_WEIGHT decimal(9,3)  NULL  -- pounds
);
GO
CREATE TABLE dbo.SOHDR (
    SH_ORDNO   int         NOT NULL PRIMARY KEY,
    SH_CUSTNO  char(8)     NULL,
    SH_ORDDT   char(8)     NULL,
    SH_SHIPDT  char(8)     NULL,
    SH_STAT    char(6)     NULL,
    SH_SHIPVIA char(6)     NULL,
    SH_WHSE    char(6)     NULL,
    SH_PONUM   varchar(20) NULL
);
GO
CREATE TABLE dbo.SODTL (
    SD_ORDNO  int           NOT NULL,
    SD_LINE   smallint      NOT NULL,
    SD_ITEMNO char(15)      NULL,
    SD_QTY    decimal(11,3) NULL,
    SD_UOM    char(6)       NULL,
    SD_PRICE  decimal(11,2) NULL,
    CONSTRAINT PK_SODTL PRIMARY KEY (SD_ORDNO, SD_LINE)
);
GO
CREATE TABLE dbo.POHDR (
    PH_PONO   int     NOT NULL PRIMARY KEY,
    PH_VENDNO char(8) NULL,
    PH_ORDDT  char(8) NULL,
    PH_STAT   char(6) NULL,
    PH_WHSE   char(6) NULL
);
GO
CREATE TABLE dbo.PODTL (
    PD_PONO   int           NOT NULL,
    PD_LINE   smallint      NOT NULL,
    PD_ITEMNO char(15)      NULL,
    PD_QTY    decimal(11,3) NULL,
    PD_COST   decimal(11,4) NULL,
    CONSTRAINT PK_PODTL PRIMARY KEY (PD_PONO, PD_LINE)
);
GO
CREATE TABLE dbo.INVBAL (
    IB_ITEMNO  char(15)      NOT NULL,
    IB_WHSE    char(6)       NOT NULL,
    IB_ONHAND  decimal(11,3) NULL,
    IB_LASTCNT char(8)       NULL,
    CONSTRAINT PK_INVBAL PRIMARY KEY (IB_ITEMNO, IB_WHSE)
);
GO
