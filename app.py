"""
Supply Chain Analytics Dashboard (Streamlit).

Run:
    DATABASE_URL = (
    st.secrets.get("DATABASE_URL")
    or os.environ.get("DATABASE_URL", "postgresql://scdash:scdash@localhost/supply_chain")
)
"""

import os

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import create_engine

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://scdash:scdash@localhost/supply_chain"
)

# Industrial palette: steel blues carry the data; amber is reserved for
# "attention" (late, low, duplicate); rust red marks critical only.
STEEL = ["#2C5F7C", "#5B8CA8", "#93B7CC", "#3D4F5C", "#7A93A3"]
AMBER = "#C97A1B"
RUST = "#B3402A"
GREEN = "#3E7C59"

st.set_page_config(page_title="Supply Chain Analytics", page_icon="📦",
                   layout="wide")


@st.cache_resource
def get_engine():
    return create_engine(DATABASE_URL)


@st.cache_data(ttl=300)
def q(sql: str) -> pd.DataFrame:
    return pd.read_sql(sql, get_engine())


# ----------------------------- Load data -----------------------------
try:
    po = q("""
        SELECT po.*, s.supplier_name, s.country, i.item_name, i.sku, i.category,
               (po.quantity * po.unit_price) AS po_value
        FROM purchase_orders po
        JOIN suppliers s ON s.supplier_id = po.supplier_id
        JOIN inventory i ON i.item_id = po.item_id
    """)
except Exception as e:
    st.error(f"Could not reach the database at `{DATABASE_URL}`.\n\n"
             f"Run `python seed.py` first, or set `DATABASE_URL`. ({e})")
    st.stop()

ship = q("""
    SELECT sh.*, po.supplier_id, po.order_date
    FROM shipments sh JOIN purchase_orders po ON po.po_id = sh.po_id
""")
delay_view = q("SELECT * FROM v_supplier_delay_analysis")
turnover = q("SELECT * FROM v_inventory_turnover")
low_stock = q("SELECT * FROM v_low_stock_alerts")
dupes = q("SELECT * FROM v_duplicate_po_detection")

po["order_date"] = pd.to_datetime(po["order_date"])

# ----------------------------- Sidebar filters -----------------------------
st.sidebar.header("Filters")
st.sidebar.caption("Filters apply to the PO-level charts. The SQL-view tables "
                   "(supplier delay, turnover, alerts, duplicates) always show "
                   "the full dataset, exactly as the views compute it.")

dmin, dmax = po["order_date"].min().date(), po["order_date"].max().date()
date_range = st.sidebar.date_input("Order date range", (dmin, dmax),
                                   min_value=dmin, max_value=dmax)
sel_suppliers = st.sidebar.multiselect("Suppliers",
                                       sorted(po["supplier_name"].unique()))
sel_categories = st.sidebar.multiselect("Categories",
                                        sorted(po["category"].unique()))

mask = pd.Series(True, index=po.index)
if isinstance(date_range, tuple) and len(date_range) == 2:
    mask &= po["order_date"].dt.date.between(date_range[0], date_range[1])
if sel_suppliers:
    mask &= po["supplier_name"].isin(sel_suppliers)
if sel_categories:
    mask &= po["category"].isin(sel_categories)
pof = po[mask]

# ----------------------------- Header & KPIs -----------------------------
st.title("Supply Chain Analytics")
st.caption("Suppliers · Purchase Orders · Shipments · Inventory · Deliveries")

open_value = pof.loc[pof["status"].isin(["open", "shipped"]), "po_value"].sum()
delivered = delay_view["delivered_pos"].sum()
on_time = (delay_view["on_time_pct"] * delay_view["delivered_pos"]).sum() / 100
on_time_pct = 100 * on_time / delivered if delivered else 0
inv_value = turnover["on_hand_value"].sum()
critical = int((low_stock["severity"] == "CRITICAL").sum())

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Open PO value", f"${open_value:,.0f}")
k2.metric("On-time delivery", f"{on_time_pct:.1f}%")
k3.metric("Inventory on hand", f"${inv_value:,.0f}")
k4.metric("Low-stock items", len(low_stock),
          delta=f"{critical} critical", delta_color="inverse")
k5.metric("Duplicate PO groups", len(dupes),
          delta=f"${dupes['potential_overspend'].sum():,.0f} at risk" if len(dupes) else None,
          delta_color="inverse")

tab_sup, tab_inv, tab_po, tab_ship = st.tabs(
    ["Supplier performance", "Inventory", "Purchase orders & duplicates", "Shipments"]
)

# ----------------------------- Suppliers -----------------------------
with tab_sup:
    left, right = st.columns([3, 2])
    dv = delay_view.dropna(subset=["avg_delay_days"])
    with left:
        fig = px.bar(
            dv.sort_values("avg_delay_days"),
            x="avg_delay_days", y="supplier_name", orientation="h",
            color=dv.sort_values("avg_delay_days")["avg_delay_days"] > 0,
            color_discrete_map={True: AMBER, False: STEEL[0]},
            labels={"avg_delay_days": "Avg delay vs. promised date (days)",
                    "supplier_name": ""},
            title="Average delivery delay by supplier",
        )
        fig.update_layout(showlegend=False, height=520,
                          plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch")
    with right:
        fig2 = px.scatter(
            dv, x="on_time_pct", y="avg_actual_lead_days",
            size="total_pos", hover_name="supplier_name", color="country",
            color_discrete_sequence=STEEL + [AMBER, GREEN],
            labels={"on_time_pct": "On-time %",
                    "avg_actual_lead_days": "Avg actual lead time (days)"},
            title="Lead time vs. reliability (bubble = PO volume)",
        )
        fig2.update_layout(height=520, plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig2, width="stretch")
    st.subheader("v_supplier_delay_analysis")
    st.dataframe(delay_view, width="stretch", hide_index=True)

# ----------------------------- Inventory -----------------------------
with tab_inv:
    left, right = st.columns([3, 2])
    with left:
        fig = px.scatter(
            turnover, x="turnover_ratio", y="on_hand_value",
            color="velocity_class", hover_name="item_name", size="quantity_on_hand",
            color_discrete_map={"fast mover": STEEL[0], "steady": STEEL[1],
                                "slow mover": AMBER, "dead stock": RUST},
            labels={"turnover_ratio": "Turnover ratio (est., 365d)",
                    "on_hand_value": "On-hand value ($)"},
            title="Inventory turnover vs. carrying value",
        )
        fig.update_layout(height=480, plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch")
    with right:
        vc = turnover["velocity_class"].value_counts().reset_index()
        fig2 = px.pie(vc, names="velocity_class", values="count", hole=0.55,
                      color="velocity_class",
                      color_discrete_map={"fast mover": STEEL[0],
                                          "steady": STEEL[1],
                                          "slow mover": AMBER,
                                          "dead stock": RUST},
                      title="Item velocity mix")
        fig2.update_layout(height=480)
        st.plotly_chart(fig2, width="stretch")

    st.subheader("Low-stock alerts (v_low_stock_alerts)")
    if low_stock.empty:
        st.success("No items at or below their reorder point.")
    else:
        def _style(row):
            c = RUST if row["severity"] == "CRITICAL" else AMBER
            return [f"color: {c}; font-weight: 600" if col == "severity" else ""
                    for col in row.index]
        st.dataframe(low_stock.style.apply(_style, axis=1),
                     width="stretch", hide_index=True)

    with st.expander("Full turnover table (v_inventory_turnover)"):
        st.dataframe(turnover, width="stretch", hide_index=True)

# ----------------------------- Purchase orders -----------------------------
with tab_po:
    monthly = (pof.assign(month=pof["order_date"].dt.to_period("M").astype(str))
               .groupby(["month", "status"], as_index=False)["po_value"].sum())
    fig = px.bar(monthly, x="month", y="po_value", color="status",
                 color_discrete_map={"delivered": STEEL[0], "shipped": STEEL[1],
                                     "open": STEEL[2], "cancelled": RUST},
                 labels={"po_value": "PO value ($)", "month": ""},
                 title="Monthly purchase order value by status")
    fig.update_layout(height=420, plot_bgcolor="rgba(0,0,0,0)")
    st.plotly_chart(fig, width="stretch")

    st.subheader("Duplicate PO detection (v_duplicate_po_detection)")
    st.caption("Groups sharing the same supplier, item, order date, and quantity "
               "— the signature of accidental double entry.")
    if dupes.empty:
        st.success("No duplicate PO groups detected.")
    else:
        st.dataframe(dupes, width="stretch", hide_index=True)
        st.metric("Potential overspend if duplicates are real",
                  f"${dupes['potential_overspend'].sum():,.0f}")

    with st.expander("Filtered PO detail"):
        st.dataframe(
            pof[["po_number", "supplier_name", "sku", "item_name", "order_date",
                 "expected_delivery_date", "quantity", "unit_price", "po_value",
                 "status"]].sort_values("order_date", ascending=False),
            width="stretch", hide_index=True)

# ----------------------------- Shipments -----------------------------
with tab_ship:
    shf = ship[ship["po_id"].isin(pof["po_id"])]
    left, right = st.columns(2)
    with left:
        sc = shf["status"].value_counts().reset_index()
        fig = px.bar(sc, x="status", y="count", color="status",
                     color_discrete_map={"delivered": STEEL[0],
                                         "in_transit": STEEL[1],
                                         "delayed": AMBER, "lost": RUST},
                     title="Shipment status")
        fig.update_layout(height=420, showlegend=False,
                          plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig, width="stretch")
    with right:
        carrier = (shf.groupby("carrier", as_index=False)
                   .agg(shipments=("shipment_id", "count"),
                        avg_freight=("freight_cost", "mean")))
        fig2 = px.bar(carrier.sort_values("avg_freight"),
                      x="avg_freight", y="carrier", orientation="h",
                      color_discrete_sequence=[STEEL[0]],
                      labels={"avg_freight": "Avg freight cost ($)",
                              "carrier": ""},
                      title="Average freight cost by carrier")
        fig2.update_layout(height=420, plot_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig2, width="stretch")

st.divider()
st.caption("Synthetic data, deterministic seed (42). Turnover uses received units "
           "as a consumption proxy — see README assumptions.")
