"""
Seed the supply_chain database with realistic synthetic data.

Usage:
    DATABASE_URL=postgresql://scdash:scdash@localhost/supply_chain python seed.py

Deterministic (seeded RNG) so every run produces the same dataset.
Row counts: 20 suppliers, 60 inventory items, 320 purchase orders
(including ~8 intentional duplicate pairs), ~290 shipments, ~250
deliveries — ~940 rows total.
"""

import os
import random
from datetime import date, timedelta

import psycopg2
from faker import Faker

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://scdash:scdash@localhost/supply_chain"
)

SEED = 42
random.seed(SEED)
fake = Faker()
Faker.seed(SEED)

TODAY = date(2026, 7, 2)          # fixed "as of" date for reproducibility
HISTORY_START = TODAY - timedelta(days=540)

CATEGORIES = {
    "Raw Materials": ["Steel Coil", "Aluminum Billet", "Copper Wire", "HDPE Resin",
                      "Stainless Rod", "Brass Stock", "Titanium Sheet"],
    "Fasteners": ["Hex Bolt M8", "Lock Nut M8", "Washer 10mm", "Rivet 5mm",
                  "Anchor Bolt", "Set Screw M6"],
    "Tooling": ["Carbide Insert", "End Mill 12mm", "Drill Bit Set", "Boring Bar",
                "Face Mill Cutter", "Tap & Die Set"],
    "Electronics": ["Proximity Sensor", "Servo Drive", "PLC Module", "Encoder",
                    "Relay Board", "HMI Panel"],
    "Packaging": ["Pallet Wrap", "Corrugated Box L", "Foam Insert", "Strapping Band",
                  "Label Roll", "Crate Kit"],
    "MRO Supplies": ["Hydraulic Oil 20L", "Coolant Concentrate", "Grease Cartridge",
                     "Air Filter", "Safety Gloves", "Shop Towels"],
}

CARRIERS = ["FedEx Freight", "UPS Supply Chain", "XPO Logistics", "Old Dominion",
            "R+L Carriers", "Schneider", "J.B. Hunt"]

WAREHOUSES = ["Warren-A", "Warren-B", "Toledo-DC"]

COUNTRIES = [("USA", 0.45), ("Mexico", 0.15), ("Canada", 0.10), ("China", 0.15),
             ("Germany", 0.08), ("Taiwan", 0.07)]


def pick_country():
    r = random.random()
    cum = 0.0
    for c, w in COUNTRIES:
        cum += w
        if r <= cum:
            return c
    return "USA"


def main():
    conn = psycopg2.connect(DATABASE_URL)
    conn.autocommit = False
    cur = conn.cursor()

    here = os.path.dirname(os.path.abspath(__file__))
    for f in ("schema.sql", "views.sql"):
        with open(os.path.join(here, "sql", f)) as fh:
            cur.execute(fh.read())
    print("Schema and views created.")

    # ---------------- Suppliers ----------------
    suppliers = []
    for i in range(20):
        country = pick_country()
        # delay_bias: each supplier's chronic tendency in days (negative = early)
        delay_bias = random.choice([-2, -1, 0, 0, 1, 1, 2, 3, 5, 8])
        reliability = round(max(0.5, min(5.0, 4.5 - delay_bias * 0.35
                                         + random.uniform(-0.3, 0.3))), 2)
        quoted_lead = random.choice([5, 7, 10, 14, 21, 30]) + (
            14 if country in ("China", "Taiwan") else 0
        )
        name = f"{fake.last_name()} {random.choice(['Industrial', 'Metals', 'Components', 'Supply Co', 'Manufacturing', 'Logistics', 'Precision'])}"
        cur.execute(
            """INSERT INTO suppliers (supplier_name, country, city, contact_email,
                                      reliability_score, quoted_lead_days)
               VALUES (%s,%s,%s,%s,%s,%s) RETURNING supplier_id""",
            (name, country, fake.city(), fake.company_email(), reliability, quoted_lead),
        )
        suppliers.append({"id": cur.fetchone()[0], "delay_bias": delay_bias,
                          "quoted_lead": quoted_lead})

    # ---------------- Inventory ----------------
    items = []
    sku_n = 1000
    for category, names in CATEGORIES.items():
        for base in names:
            for variant in range(1, random.choice([1, 2, 3]) + 1):
                if len(items) >= 60:
                    break
                sku_n += 1
                unit_cost = round(random.uniform(2, 480), 2)
                reorder_point = random.randint(20, 200)
                safety = int(reorder_point * random.uniform(0.3, 0.6))
                # ~25% of items seeded at/below reorder point to exercise alerts
                if random.random() < 0.25:
                    qoh = random.randint(0, reorder_point)
                else:
                    qoh = random.randint(reorder_point + 1, reorder_point * 4)
                cur.execute(
                    """INSERT INTO inventory (sku, item_name, category, unit_cost,
                           quantity_on_hand, reorder_point, safety_stock, warehouse,
                           last_counted_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING item_id""",
                    (f"SKU-{sku_n}", f"{base} v{variant}" if variant > 1 else base,
                     category, unit_cost, qoh, reorder_point, safety,
                     random.choice(WAREHOUSES),
                     TODAY - timedelta(days=random.randint(1, 45))),
                )
                items.append({"id": cur.fetchone()[0], "unit_cost": unit_cost})

    # ---------------- Purchase orders ----------------
    pos = []
    po_seq = 5000

    def insert_po(sup, item, order_date, qty, unit_price, status):
        nonlocal po_seq
        po_seq += 1
        expected = order_date + timedelta(
            days=sup["quoted_lead"] + random.randint(-2, 4))
        expected = max(expected, order_date)
        cur.execute(
            """INSERT INTO purchase_orders (po_number, supplier_id, item_id,
                   order_date, expected_delivery_date, quantity, unit_price, status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING po_id""",
            (f"PO-{po_seq}", sup["id"], item["id"], order_date, expected,
             qty, unit_price, status),
        )
        po = {"id": cur.fetchone()[0], "sup": sup, "order_date": order_date,
              "expected": expected, "qty": qty, "status": status}
        pos.append(po)
        return po

    for _ in range(304):
        sup = random.choice(suppliers)
        item = random.choice(items)
        order_date = HISTORY_START + timedelta(
            days=random.randint(0, (TODAY - HISTORY_START).days - 5))
        qty = random.choice([25, 50, 100, 150, 200, 250, 500])
        unit_price = round(item["unit_cost"] * random.uniform(0.85, 1.1), 2)
        age = (TODAY - order_date).days
        if random.random() < 0.04:
            status = "cancelled"
        elif age > 60:
            status = "delivered" if random.random() < 0.95 else "shipped"
        elif age > 20:
            status = random.choices(["delivered", "shipped", "open"],
                                    weights=[0.6, 0.25, 0.15])[0]
        else:
            status = random.choices(["open", "shipped"], weights=[0.7, 0.3])[0]
        insert_po(sup, item, order_date, qty, unit_price, status)

    # Intentional duplicates: 8 pairs sharing supplier/item/date/qty
    dup_sources = random.sample([p for p in pos if p["status"] != "cancelled"], 8)
    for src in dup_sources:
        item = random.choice(items)  # re-pick price; keep the duplicate signature
        cur.execute("SELECT item_id, quantity, unit_price FROM purchase_orders WHERE po_id=%s",
                    (src["id"],))
        item_id, qty, unit_price = cur.fetchone()
        insert_po(src["sup"], {"id": item_id}, src["order_date"], qty,
                  float(unit_price), src["status"] if src["status"] != "delivered" else "open")

    # ---------------- Shipments & deliveries ----------------
    ship_count = del_count = 0
    for po in pos:
        if po["status"] in ("open", "cancelled"):
            continue
        processing = random.randint(1, 5)
        ship_date = po["order_date"] + timedelta(days=processing)
        est_arrival = max(po["expected"], ship_date)
        delay = po["sup"]["delay_bias"] + random.randint(-3, 2)
        actual_arrival = est_arrival + timedelta(days=max(delay, -3))

        if po["status"] == "delivered":
            s_status = "delivered"
        else:  # shipped
            s_status = "delayed" if TODAY > est_arrival else "in_transit"
            if random.random() < 0.02:
                s_status = "lost"

        cur.execute(
            """INSERT INTO shipments (po_id, carrier, tracking_number, ship_date,
                   estimated_arrival, status, freight_cost)
               VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING shipment_id""",
            (po["id"], random.choice(CARRIERS),
             f"TRK{random.randint(10**9, 10**10 - 1)}",
             ship_date, est_arrival, s_status,
             round(random.uniform(45, 1200), 2)),
        )
        shipment_id = cur.fetchone()[0]
        ship_count += 1

        if po["status"] == "delivered":
            rejected = random.choice([0] * 17 + [1, 2, 5])
            rejected = min(rejected, po["qty"])
            cur.execute(
                """INSERT INTO deliveries (shipment_id, delivered_date,
                       quantity_received, quantity_rejected, received_by, notes)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                (shipment_id, min(actual_arrival, TODAY), po["qty"], rejected,
                 fake.name(),
                 "Partial rejection — QC hold" if rejected else None),
            )
            del_count += 1

    conn.commit()

    for t in ("suppliers", "inventory", "purchase_orders", "shipments", "deliveries"):
        cur.execute(f"SELECT COUNT(*) FROM {t}")
        print(f"{t:>18}: {cur.fetchone()[0]} rows")
    cur.execute("""SELECT (SELECT COUNT(*) FROM suppliers) + (SELECT COUNT(*) FROM inventory)
                 + (SELECT COUNT(*) FROM purchase_orders) + (SELECT COUNT(*) FROM shipments)
                 + (SELECT COUNT(*) FROM deliveries)""")
    print(f"{'TOTAL':>18}: {cur.fetchone()[0]} rows")

    cur.close()
    conn.close()
    print("Seed complete.")


if __name__ == "__main__":
    main()
