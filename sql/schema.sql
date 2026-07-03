-- ============================================================
-- Supply Chain Analytics Dashboard — PostgreSQL Schema
-- Tables: suppliers, inventory, purchase_orders, shipments, deliveries
-- Idempotent: safe to re-run (drops and recreates).
-- ============================================================

DROP VIEW IF EXISTS v_duplicate_po_detection CASCADE;
DROP VIEW IF EXISTS v_low_stock_alerts CASCADE;
DROP VIEW IF EXISTS v_inventory_turnover CASCADE;
DROP VIEW IF EXISTS v_supplier_delay_analysis CASCADE;

DROP TABLE IF EXISTS deliveries CASCADE;
DROP TABLE IF EXISTS shipments CASCADE;
DROP TABLE IF EXISTS purchase_orders CASCADE;
DROP TABLE IF EXISTS inventory CASCADE;
DROP TABLE IF EXISTS suppliers CASCADE;

DROP TYPE IF EXISTS po_status;
DROP TYPE IF EXISTS shipment_status;

CREATE TYPE po_status AS ENUM ('open', 'shipped', 'delivered', 'cancelled');
CREATE TYPE shipment_status AS ENUM ('in_transit', 'delivered', 'delayed', 'lost');

-- ------------------------------------------------------------
-- Suppliers
-- ------------------------------------------------------------
CREATE TABLE suppliers (
    supplier_id       SERIAL PRIMARY KEY,
    supplier_name     VARCHAR(120) NOT NULL,
    country           VARCHAR(60)  NOT NULL,
    city              VARCHAR(80),
    contact_email     VARCHAR(120),
    reliability_score NUMERIC(3,2) CHECK (reliability_score BETWEEN 0 AND 5),
    quoted_lead_days  INTEGER      NOT NULL CHECK (quoted_lead_days > 0),
    created_at        TIMESTAMP    NOT NULL DEFAULT NOW()
);

-- ------------------------------------------------------------
-- Inventory (also serves as the item master / catalog)
-- ------------------------------------------------------------
CREATE TABLE inventory (
    item_id          SERIAL PRIMARY KEY,
    sku              VARCHAR(20)  NOT NULL UNIQUE,
    item_name        VARCHAR(120) NOT NULL,
    category         VARCHAR(60)  NOT NULL,
    unit_cost        NUMERIC(10,2) NOT NULL CHECK (unit_cost >= 0),
    quantity_on_hand INTEGER      NOT NULL DEFAULT 0 CHECK (quantity_on_hand >= 0),
    reorder_point    INTEGER      NOT NULL CHECK (reorder_point >= 0),
    safety_stock     INTEGER      NOT NULL CHECK (safety_stock >= 0),
    warehouse        VARCHAR(40)  NOT NULL,
    last_counted_at  DATE
);

-- ------------------------------------------------------------
-- Purchase orders
-- ------------------------------------------------------------
CREATE TABLE purchase_orders (
    po_id                  SERIAL PRIMARY KEY,
    po_number              VARCHAR(20) NOT NULL UNIQUE,
    supplier_id            INTEGER NOT NULL REFERENCES suppliers(supplier_id),
    item_id                INTEGER NOT NULL REFERENCES inventory(item_id),
    order_date             DATE    NOT NULL,
    expected_delivery_date DATE    NOT NULL,
    quantity               INTEGER NOT NULL CHECK (quantity > 0),
    unit_price             NUMERIC(10,2) NOT NULL CHECK (unit_price >= 0),
    status                 po_status NOT NULL DEFAULT 'open',
    created_at             TIMESTAMP NOT NULL DEFAULT NOW(),
    CHECK (expected_delivery_date >= order_date)
);

CREATE INDEX idx_po_supplier ON purchase_orders(supplier_id);
CREATE INDEX idx_po_item     ON purchase_orders(item_id);
CREATE INDEX idx_po_status   ON purchase_orders(status);

-- ------------------------------------------------------------
-- Shipments (one shipment per PO in this model; see README assumptions)
-- ------------------------------------------------------------
CREATE TABLE shipments (
    shipment_id       SERIAL PRIMARY KEY,
    po_id             INTEGER NOT NULL REFERENCES purchase_orders(po_id),
    carrier           VARCHAR(60) NOT NULL,
    tracking_number   VARCHAR(30) NOT NULL UNIQUE,
    ship_date         DATE NOT NULL,
    estimated_arrival DATE NOT NULL,
    status            shipment_status NOT NULL DEFAULT 'in_transit',
    freight_cost      NUMERIC(10,2) NOT NULL CHECK (freight_cost >= 0),
    CHECK (estimated_arrival >= ship_date)
);

CREATE INDEX idx_ship_po ON shipments(po_id);

-- ------------------------------------------------------------
-- Deliveries (goods receipt against a shipment)
-- ------------------------------------------------------------
CREATE TABLE deliveries (
    delivery_id       SERIAL PRIMARY KEY,
    shipment_id       INTEGER NOT NULL REFERENCES shipments(shipment_id),
    delivered_date    DATE NOT NULL,
    quantity_received INTEGER NOT NULL CHECK (quantity_received >= 0),
    quantity_rejected INTEGER NOT NULL DEFAULT 0 CHECK (quantity_rejected >= 0),
    received_by       VARCHAR(80),
    notes             TEXT
);

CREATE INDEX idx_del_shipment ON deliveries(shipment_id);
