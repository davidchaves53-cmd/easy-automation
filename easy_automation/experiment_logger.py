"""Logs every change and compares sales before and after it."""
import os
from datetime import datetime

import pandas as pd

from store_manager import DATA_DIR

LOG_FILE = os.path.join(DATA_DIR, "change_log.csv")
COLS = ["timestamp", "store_id", "store", "item", "product", "title", "change_type", "old_value", "new_value", "how"]


def log_change(store, listing, change_type, old_value, new_value, live):
    os.makedirs(DATA_DIR, exist_ok=True)
    row = [datetime.now().isoformat(timespec="seconds"), store["id"], store["name"], listing["item"],
           listing["product"], listing["title"], change_type, old_value, new_value,
           "live" if live else "written to file"]
    pd.DataFrame([row], columns=COLS).to_csv(LOG_FILE, mode="a", index=False, encoding="utf-8",
                                             header=not os.path.exists(LOG_FILE))


def load_log():
    return pd.read_csv(LOG_FILE, dtype=str).fillna("") if os.path.exists(LOG_FILE) else pd.DataFrame(columns=COLS)


def evaluate_changes(store_id, daily, listings, window=7, fee_rate=0.0, costs=None):
    """Units, revenue and profit for the days before and after each change. The day itself is left out."""
    log = load_log()
    log = log[log["store_id"] == store_id]
    product = dict(zip(listings["item"], listings["product"]))
    daily = daily.assign(product=daily["item"].map(product))
    last_day, rows = daily["date"].max(), []
    for _, c in log.iterrows():
        day = pd.Timestamp(c["timestamp"]).normalize()
        end = day + pd.Timedelta(days=window)
        mine = daily[daily["item"] == c["item"]] if c["change_type"] == "price" \
            else daily[daily["product"] == c["product"]]
        before = mine[(mine["date"] < day) & (mine["date"] >= day - pd.Timedelta(days=window))]
        after = mine[(mine["date"] > day) & (mine["date"] <= end)]
        then = now = None
        if last_day < end:
            result = f"waiting for {window} days of sales"
        else:
            result = (f"{before['units_sold'].sum():.0f} to {after['units_sold'].sum():.0f} units, "
                      f"{before['revenue'].sum():.2f} to {after['revenue'].sum():.2f} revenue")
            cost = (costs or {}).get(c["item"], 0)
            then, now = (d["revenue"].sum() * (1 - fee_rate) - cost * d["units_sold"].sum() for d in (before, after))
            if c["change_type"] == "price" and before["units_sold"].sum() >= 10 and now < then * 0.8:
                result = "WORSE: " + result
        rows.append({**c, "result": result, "profit_before": then, "profit_after": now})
    return pd.DataFrame(rows, columns=COLS + ["result", "profit_before", "profit_after"])
