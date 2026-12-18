INSERT INTO dbo.PaymentTerm (Name, DueDays) VALUES
 (N'Net 30 Days', 30), (N'Net 45 Days', 45), (N'Net 60 Days', 60),
 (N'Cash on Delivery', 0), (N'2% 10, Net 30', 30), (N'Prepaid', 0);
GO
INSERT INTO dbo.UnitOfMeasure (Code, Name) VALUES
 (N'EA', N'Each'), (N'CASE12', N'Case of 12'), (N'CASE24', N'Case of 24'),
 (N'BOX', N'Box'), (N'LB', N'Pound'), (N'DOZ', N'Dozen');
GO
INSERT INTO dbo.OrderStatus (Name) VALUES
 (N'Open'), (N'Released'), (N'Shipped'), (N'Invoiced'), (N'Cancelled');
GO
INSERT INTO dbo.ShippingMethod (Name) VALUES
 (N'UPS Ground'), (N'FedEx Ground'), (N'Customer Pickup'), (N'LTL Freight');
GO
INSERT INTO dbo.Warehouse (Code, Name) VALUES
 (N'DAL', N'Dallas DC'), (N'ATL', N'Atlanta DC'), (N'RNO', N'Reno DC');
GO
