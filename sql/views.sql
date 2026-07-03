-- ============================================================
-- Analytical views
-- ============================================================

-- ------------------------------------------------------------
-- 1. Supplier delay analysis
--    Delay = delivered_date - expected_delivery_date (per delivered PO).
--    On-time = delivered on or before the expected date.
-- ------------------------------------------------------------
CREATE OR REPLACE VIEW v_supplier_delay_analysis AS
WITH delivered AS (
    SELECT
        po.supplier_id,
        po.po_id,
        po.order_date,
        po.expected_delivery_date,
        d.delivered_date,
        (d.delivered_date - po.expected_delivery_date) AS delay_days,
        (d.delivered_date - po.order_date)             AS actual_lead_days
    FROM purchase_orders po
    JOIN shipments s  ON s.po_id = po.po_id
    JOIN deliveries d ON d.shipment_id = s.shipment_id
)
SELECT
    sup.supplier_id,
    sup.supplier_name,
    sup.country,
    sup.quoted_lead_days,
    COUNT(po.po_id)                                        AS total_pos,
    COUNT(dl.po_id)                                        AS delivered_pos,
    ROUND(AVG(dl.delay_days)::numeric, 1)                  AS avg_delay_days,
    MAX(dl.delay_days)                                     AS worst_delay_days,
    ROUND(AVG(dl.actual_lead_days)::numeric, 1)            AS avg_actual_lead_days,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE dl.delay_days <= 0)
        / NULLIF(COUNT(dl.po_id), 0), 1
    )                                                      AS on_time_pct
FROM suppliers sup
LEFT JOIN purchase_orders po ON po.supplier_id = sup.supplier_id
LEFT JOIN delivered dl       ON dl.po_id = po.po_id
GROUP BY sup.supplier_id, sup.supplier_name, sup.country, sup.quoted_lead_days
ORDER BY avg_delay_days DESC NULLS LAST;

-- ------------------------------------------------------------
-- 2. Inventory turnover
--    ASSUMPTION: units received in the trailing 365 days proxy for
--    annual consumption (no sales table exists in this model).
--    turnover_ratio = annual units consumed / quantity on hand.
-- ------------------------------------------------------------
CREATE OR REPLACE VIEW v_inventory_turnover AS
WITH received AS (
    SELECT
        po.item_id,
        SUM(d.quantity_received - d.quantity_rejected) AS units_received_365d,
        SUM((d.quantity_received - d.quantity_rejected) * po.unit_price) AS value_received_365d
    FROM deliveries d
    JOIN shipments s        ON s.shipment_id = d.shipment_id
    JOIN purchase_orders po ON po.po_id = s.po_id
    WHERE d.delivered_date >= CURRENT_DATE - INTERVAL '365 days'
    GROUP BY po.item_id
)
SELECT
    i.item_id,
    i.sku,
    i.item_name,
    i.category,
    i.warehouse,
    i.quantity_on_hand,
    i.unit_cost,
    ROUND(i.quantity_on_hand * i.unit_cost, 2)        AS on_hand_value,
    COALESCE(r.units_received_365d, 0)                AS units_received_365d,
    ROUND(
        COALESCE(r.units_received_365d, 0)::numeric
        / NULLIF(i.quantity_on_hand, 0), 2
    )                                                 AS turnover_ratio,
    CASE
        WHEN COALESCE(r.units_received_365d, 0) = 0 THEN 'dead stock'
        WHEN COALESCE(r.units_received_365d, 0)::numeric
             / NULLIF(i.quantity_on_hand, 0) >= 6 THEN 'fast mover'
        WHEN COALESCE(r.units_received_365d, 0)::numeric
             / NULLIF(i.quantity_on_hand, 0) >= 2 THEN 'steady'
        ELSE 'slow mover'
    END                                               AS velocity_class
FROM inventory i
LEFT JOIN received r ON r.item_id = i.item_id
ORDER BY turnover_ratio DESC NULLS LAST;

-- ------------------------------------------------------------
-- 3. Low stock alerts
--    Alert when on-hand <= reorder point; severity escalates when
--    on-hand <= safety stock. Includes inbound coverage from open POs.
-- ------------------------------------------------------------
CREATE OR REPLACE VIEW v_low_stock_alerts AS
WITH inbound AS (
    SELECT item_id, SUM(quantity) AS open_po_qty
    FROM purchase_orders
    WHERE status IN ('open', 'shipped')
    GROUP BY item_id
)
SELECT
    i.item_id,
    i.sku,
    i.item_name,
    i.category,
    i.warehouse,
    i.quantity_on_hand,
    i.reorder_point,
    i.safety_stock,
    COALESCE(b.open_po_qty, 0)                          AS inbound_qty,
    (i.quantity_on_hand + COALESCE(b.open_po_qty, 0))   AS projected_position,
    CASE
        WHEN i.quantity_on_hand <= i.safety_stock  THEN 'CRITICAL'
        WHEN i.quantity_on_hand <= i.reorder_point THEN 'REORDER'
    END                                                 AS severity
FROM inventory i
LEFT JOIN inbound b ON b.item_id = i.item_id
WHERE i.quantity_on_hand <= i.reorder_point
ORDER BY (i.quantity_on_hand - i.safety_stock) ASC;

-- ------------------------------------------------------------
-- 4. Duplicate PO detection
--    Flags PO groups with the same supplier, item, order date, and
--    quantity — the classic accidental double-entry signature.
-- ------------------------------------------------------------
CREATE OR REPLACE VIEW v_duplicate_po_detection AS
SELECT
    po.supplier_id,
    s.supplier_name,
    po.item_id,
    i.sku,
    i.item_name,
    po.order_date,
    po.quantity,
    COUNT(*)                                   AS po_count,
    STRING_AGG(po.po_number, ', ' ORDER BY po.po_number) AS po_numbers,
    ROUND(SUM(po.quantity * po.unit_price), 2) AS combined_value,
    ROUND(SUM(po.quantity * po.unit_price)
          * (COUNT(*) - 1) / COUNT(*), 2)      AS potential_overspend
FROM purchase_orders po
JOIN suppliers s ON s.supplier_id = po.supplier_id
JOIN inventory i ON i.item_id = po.item_id
WHERE po.status <> 'cancelled'
GROUP BY po.supplier_id, s.supplier_name, po.item_id, i.sku, i.item_name,
         po.order_date, po.quantity
HAVING COUNT(*) > 1
ORDER BY potential_overspend DESC;
