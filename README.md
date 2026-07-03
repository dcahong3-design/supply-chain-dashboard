# Supply Chain Analytics Dashboard

A full-stack demo: PostgreSQL schema → deterministic synthetic seed data → analytical SQL views → Streamlit dashboard.

## Stack

- **PostgreSQL 14+** — schema, data, and all four analytical views
- **Python 3.10+** — seed script (Faker + psycopg2) and dashboard (Streamlit + Plotly + SQLAlchemy)

## Quick start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Create a database and user (adjust to taste)
createdb supply_chain
# or: psql -c "CREATE USER scdash WITH PASSWORD 'scdash';" && createdb -O scdash supply_chain

# 3. Point the app at it (defaults to postgresql://scdash:scdash@localhost/supply_chain)
export DATABASE_URL=postgresql://scdash:scdash@localhost/supply_chain

# 4. Seed — creates schema + views + ~930 rows of data (idempotent, safe to re-run)
python seed.py

# 5. Launch the dashboard
streamlit run app.py
```

## Repo layout

```
├── sql/
│   ├── schema.sql      # 5 tables: suppliers, inventory, purchase_orders, shipments, deliveries
│   └── views.sql       # 4 analytical views (below)
├── seed.py             # deterministic synthetic data generator (seed = 42)
├── app.py              # Streamlit dashboard
├── .streamlit/config.toml
└── requirements.txt
```

## Data model

```
suppliers ──< purchase_orders >── inventory
                    │
                    └──< shipments ──< deliveries
```

| Table | Rows | Notes |
|---|---|---|
| suppliers | 20 | Each has a hidden "delay bias" driving realistic performance spread |
| inventory | 60 | Doubles as the item master; ~25% seeded at/below reorder point |
| purchase_orders | 312 | Includes 8 intentional duplicate pairs |
| shipments | 284 | One shipment per non-open PO |
| deliveries | 257 | Goods receipts, incl. occasional QC rejections |
| **Total** | **~933** | |

## Analytical views

| View | Question it answers |
|---|---|
| `v_supplier_delay_analysis` | Which suppliers deliver late, by how much, and how often are they on time? |
| `v_inventory_turnover` | Which items move fast vs. sit as dead stock, and what's tied up in them? |
| `v_low_stock_alerts` | What's at or below reorder point, how severe, and is inbound supply already covering it? |
| `v_duplicate_po_detection` | Which PO groups share supplier + item + date + quantity (double-entry signature), and what's the overspend exposure? |

## Assumptions & design decisions

1. **Inventory doubles as the item master.** The brief specified five tables; rather than add a sixth `items` table, `inventory` carries SKU, category, and cost alongside stock levels.
2. **One shipment per PO, one delivery per shipment.** Real systems allow partial/split shipments; this simplification keeps the model to five tables while preserving the delay analytics.
3. **Turnover proxy.** There is no sales/consumption table, so `v_inventory_turnover` uses *units received in the trailing 365 days* as a proxy for annual consumption. This is documented in the view itself and flagged in the dashboard footer. With a real ERP you'd swap in issue/consumption transactions.
4. **Deterministic data.** RNG is seeded (42) and the "as of" date is fixed at 2026-07-02, so every seed run reproduces the same dataset. Note: `v_inventory_turnover` and shipment "delayed" logic reference `CURRENT_DATE`, so numbers drift slightly if you run the seed far in the future relative to the fixed data window.
5. **Duplicate definition.** Duplicates = same supplier + item + order date + quantity across distinct PO numbers, excluding cancelled POs. Eight pairs are intentionally planted so the view has something to catch.
6. **Filters scope.** Sidebar filters apply to PO-level charts. The four SQL-view tables intentionally show unfiltered results — they display exactly what the views compute, since that's the point of demoing them.
7. **`quantity_on_hand` is a static snapshot.** Deliveries don't increment stock levels; keeping stock as an independent snapshot makes the low-stock and turnover views easy to reason about in a demo.

## Verified

- Seed script runs clean against PostgreSQL 16; all constraints and both SQL files execute.
- All four views return sensible, non-degenerate results (on-time % spans 0–100 across suppliers; 15 low-stock alerts; 8 duplicate groups detected).
- Dashboard executes with zero exceptions under Streamlit `AppTest` and serves HTTP 200 headless.
