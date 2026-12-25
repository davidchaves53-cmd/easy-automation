"""Turns orders into one row per listing per day, including days with no sales."""
import pandas as pd


def build_daily_dataset(orders, last_day=None):
    last_day = last_day or orders["date"].max()
    orders = orders[orders["date"] <= last_day]
    orders = orders.assign(revenue=orders["quantity"] * orders["price"])
    sold = orders.groupby(["item", "date"]).agg(
        units_sold=("quantity", "sum"), revenue=("revenue", "sum"), num_orders=("order_id", "count"))
    parts = []
    for item, d in sold.groupby(level="item"):
        d = d.droplevel("item")
        d = d.reindex(pd.date_range(d.index.min(), last_day, name="date"))
        d["price"] = (d["revenue"] / d["units_sold"]).ffill()   # quiet days keep the last known price
        d[["units_sold", "revenue", "num_orders"]] = d[["units_sold", "revenue", "num_orders"]].fillna(0)
        parts.append(d.assign(item=item).reset_index())
    return pd.concat(parts, ignore_index=True)
