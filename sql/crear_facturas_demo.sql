-- Base de pruebas del agente de facturas. Todos los datos son ficticios.
-- Simula las tablas de cuentas por pagar de un ERP (maestro de proveedores,
-- órdenes de compra y facturas registradas) más una bitácora de decisiones.
--
-- Uso:  sqlcmd -S .\SQLEXPRESS -E -C -i sql\crear_facturas_demo.sql
-- Se puede volver a correr: borra y recrea la base.

USE master;
GO
IF DB_ID('facturas_demo') IS NOT NULL
BEGIN
    ALTER DATABASE facturas_demo SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
    DROP DATABASE facturas_demo;
END
GO
CREATE DATABASE facturas_demo;
GO
USE facturas_demo;
GO

CREATE TABLE proveedores (
    ruc           CHAR(11)       NOT NULL PRIMARY KEY,
    razon_social  NVARCHAR(200)  NOT NULL,
    activo        BIT            NOT NULL DEFAULT 1
);

CREATE TABLE ordenes_compra (
    numero  VARCHAR(20)    NOT NULL PRIMARY KEY,
    ruc     CHAR(11)       NOT NULL REFERENCES proveedores (ruc),
    moneda  CHAR(3)        NOT NULL,
    monto   DECIMAL(14, 2) NOT NULL,
    estado  VARCHAR(10)    NOT NULL CHECK (estado IN ('abierta', 'cerrada'))
);

-- Facturas ya contabilizadas: sirven para detectar duplicados.
CREATE TABLE facturas_registradas (
    ruc            CHAR(11)       NOT NULL,
    serie_numero   VARCHAR(20)    NOT NULL,
    fecha_emision  DATE           NULL,
    moneda         CHAR(3)        NULL,
    total          DECIMAL(14, 2) NULL,
    orden_compra   VARCHAR(20)    NULL,
    origen         NVARCHAR(30)   NOT NULL DEFAULT N'carga inicial',  -- agente | analista | carga inicial
    registrada_en  DATETIME2(0)   NOT NULL DEFAULT SYSUTCDATETIME(),
    PRIMARY KEY (ruc, serie_numero)
);

-- Una fila por documento procesado: qué decidió el agente y, si se escaló, qué hizo el analista.
CREATE TABLE bitacora (
    id               INT IDENTITY   PRIMARY KEY,
    procesado_en     DATETIME2(0)   NOT NULL DEFAULT SYSUTCDATETIME(),
    archivo          NVARCHAR(260)  NOT NULL,
    correo_id        NVARCHAR(200)  NULL,      -- Message-ID del correo de origen
    ruc              CHAR(11)       NULL,
    serie_numero     VARCHAR(20)    NULL,
    total            DECIMAL(14, 2) NULL,
    decision         VARCHAR(10)    NOT NULL,  -- aprobar | escalar | rechazar
    motivos          NVARCHAR(MAX)  NULL,
    tarea_id         BIGINT         NULL,      -- tarea de Action Center si se escaló
    decision_humana  VARCHAR(10)    NULL,      -- aprobar | rechazar (lo que eligió el analista)
    comentario       NVARCHAR(MAX)  NULL,
    cerrado_en       DATETIME2(0)   NULL
);
GO

INSERT INTO proveedores (ruc, razon_social, activo) VALUES
    ('20512345671', N'Insumos Andinos S.A.C.', 1),
    ('20601234565', N'Empaques del Pacífico S.A.', 1),
    ('20498765433', N'Transportes Rímac E.I.R.L.', 1),
    ('10456789019', N'Pérez Quispe Rosa María', 1),      -- persona natural (RUC 10 = DNI)
    ('20387654322', N'Química Industrial Lima S.A.', 0);  -- proveedor bloqueado

INSERT INTO ordenes_compra (numero, ruc, moneda, monto, estado) VALUES
    ('OC-4500012345', '20512345671', 'PEN', 11800.00, 'abierta'),
    ('OC-4500012346', '20601234565', 'PEN',  5310.00, 'abierta'),
    ('OC-4500012347', '20498765433', 'USD',  2360.00, 'abierta'),
    ('OC-4500012348', '10456789019', 'PEN',  1180.00, 'abierta'),
    ('OC-4500012349', '20512345671', 'PEN',  3540.00, 'cerrada');

INSERT INTO facturas_registradas (ruc, serie_numero, fecha_emision, moneda, total, orden_compra) VALUES
    ('20601234565', 'F001-00004521', '2026-11-10', 'PEN', 5310.00, 'OC-4500012346');
GO
