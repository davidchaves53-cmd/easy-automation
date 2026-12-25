"""Gets orders and listings from one store and links each sale to its listing."""
import pandas as pd

from stores import StoreError, connect
from stores.base import LISTING_COLS

TEXT = ["product_id", "variant_id", "sku", "title"]


def clean_text(df, cols):
    for c in cols:
        df[c] = df[c].map(lambda v: "" if v is None or pd.isna(v) else str(v).strip())
    return df


def load_store(store, days=365):
    """Returns (orders, listings, notes). Both tables share the 'item' column."""
    conn = connect(store)
    since = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days)
    orders = clean_text(conn.fetch_orders(since).copy(), TEXT)
    listings = clean_text(conn.fetch_listings().copy(), TEXT + ["tags", "category"])
    notes = list(getattr(conn, "notes", []))
    if orders.empty:
        raise StoreError(f"{store['name']}: no paid orders found in the last {days} days.")
    orders["date"] = pd.to_datetime(orders["date"], utc=True).dt.tz_localize(None).dt.normalize()

    if listings.empty:                          # no product file: work from what was sold
        latest = orders.sort_values("date").copy()
        latest["k"] = latest["sku"].where(latest["sku"] != "", latest["product_id"])
        latest["k"] = latest["k"].where(latest["k"] != "", latest["title"])
        listings = latest.drop_duplicates("k", keep="last").reindex(columns=LISTING_COLS)
        listings = clean_text(listings, TEXT + ["tags", "category"])
        notes.append("no product list, so current prices are taken from the latest sale")
    listings = listings.reset_index(drop=True)
    for c in ("cost", "stock"):
        listings[c] = pd.to_numeric(listings[c], errors="coerce")

    part = listings["sku"].where(listings["sku"] != "", listings["variant_id"])
    listings["item"] = listings["product_id"] + "|" + part
    blank = listings["item"] == "|"
    listings.loc[blank, "item"] = "|" + listings.loc[blank, "title"]
    listings = listings.drop_duplicates("item").reset_index(drop=True)
    # tags belong to the whole product, so variations of one product share this
    listings["product"] = listings["product_id"].where(listings["product_id"] != "", listings["item"])

    orders["item"] = link(orders, listings)
    lost = orders["item"].isna()
    if lost.any():
        notes.append(f"{int(lost.sum())} of {len(orders)} sales don't match a current listing and were left out")
    orders = orders[~lost].reset_index(drop=True)
    if orders.empty:
        raise StoreError(f"{store['name']}: none of the orders match the product list. "
                         "Check that both use the same SKU, product ID or title.")
    return orders, listings, notes


def link(orders, listings):
    """Match on the most exact thing available, and only when it points to one listing."""
    result = pd.Series([None] * len(orders), index=orders.index, dtype=object)
    for col in ("variant_id", "sku", "product_id", "title"):
        have = listings[listings[col] != ""]
        unique = have[~have[col].str.lower().duplicated(keep=False)]
        lookup = dict(zip(unique[col].str.lower(), unique["item"]))
        found = orders[col].where(orders[col] != "").str.lower().map(lookup)
        result = result.where(result.notna(), found)
    return result
