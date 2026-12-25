"""Runs the whole process for a store: load, learn, suggest, and (when told to) apply."""
from dataclasses import dataclass, field

import pandas as pd

from daily_builder import build_daily_dataset
from data_loader import load_store
from experiment_logger import evaluate_changes, log_change
from feature_engineering import build_features
from price_optimizer import COLS, generate_price_recommendations
from seo_optimizer import generate_seo_recommendations
from stores import CONNECTORS, StoreError, connect
from train_model import train_model


COOLDOWN_DAYS = 14


@dataclass
class Analysis:
    store: dict
    listings: pd.DataFrame
    prices: pd.DataFrame
    tags: pd.DataFrame
    history: pd.DataFrame
    daily: pd.DataFrame = None
    notes: list = field(default_factory=list)


def analyze(store, days=365):
    """Read-only. Nothing in the store changes."""
    orders, listings, notes = load_store(store, days)
    live = CONNECTORS[store["platform"]].live
    # Live stores are judged up to yesterday, since today isn't over. Files end at their last sale.
    last_day = pd.Timestamp.now().normalize() - pd.Timedelta(days=1) if live else orders["date"].max()
    if orders["date"].min() > last_day:
        raise StoreError(f"{store['name']}: the first sale was today. Try again tomorrow.")
    daily = build_daily_dataset(orders, last_day)
    fee, usual = store.get("fee_rate", 0.08), daily.groupby("item")["price"].median()
    cost = listings["cost"].fillna(listings["item"].map(usual).fillna(listings["price"]) * store.get("cost_pct", 0.0))
    costs = dict(zip(listings["item"], cost))
    history = evaluate_changes(store["id"], daily, listings, fee_rate=fee, costs=costs)
    data = build_features(daily, listings)
    model, message = train_model(data, store["id"])
    notes = [f"{len(orders)} sales, {len(listings)} listings"] + notes + [message]
    prices = pd.DataFrame(columns=COLS)
    if model is not None:
        prices, reasons = generate_price_recommendations(
            data, listings, model, fee, store.get("cost_pct", 0.0))
        prices = hold_recent(prices, history, notes)
        if not store.get("cost_pct") and listings["cost"].isna().any():
            notes.append("WARNING: item costs are missing, so profit is overstated and prices may be suggested too low. "
                         "Edit the store and set your cost %")
        notes.append(f"{len(prices)} price suggestions")
        notes += [f"{n} listings without one: {why}" for why, n in sorted(reasons.items(), key=lambda r: -r[1])]
    prices = pd.concat([d for d in (undo_mistakes(history, listings), prices) if len(d)] or [prices], ignore_index=True)
    kind = CONNECTORS[store["platform"]]
    tags = generate_seo_recommendations(orders, listings, kind.max_tags, kind.max_tag_len)
    notes.append(f"{len(tags)} tag suggestions")
    return Analysis(store, listings.assign(unit_cost=cost), prices, tags, history, daily, notes)


def hold_recent(prices, history, notes):
    """Leave a price alone for two weeks after changing it, and never retry a price that made less money."""
    if history.empty or prices.empty:
        return prices
    past = history[history["change_type"] == "price"]
    recent = set(past[pd.to_datetime(past["timestamp"]) > pd.Timestamp.now() - pd.Timedelta(days=COOLDOWN_DAYS)]["item"])
    worse = past[past["result"].str.startswith("WORSE")]
    failed = [(i, float(p)) for i, p in zip(worse["item"], worse["new_value"])]
    keep = [r["item"] not in recent and not any(i == r["item"] and abs(p - r["recommended_price"]) < 0.02 * p
                                                for i, p in failed) for _, r in prices.iterrows()]
    if not all(keep):
        notes.append(f"{len(keep) - sum(keep)} price ideas held back: changed in the last {COOLDOWN_DAYS} days or already tried")
    return prices[keep].reset_index(drop=True)


def undo_mistakes(history, listings):
    """Offer to put a price back when profit fell by a fifth or more in the week after it was changed."""
    rows, now = [], listings.set_index("item")
    for item, h in history[history["change_type"] == "price"].groupby("item"):
        last = h.iloc[-1]                       # only the newest change can still be undone
        if not last["result"].startswith("WORSE") or item not in now.index:
            continue
        old, new, price = float(last["old_value"]), float(last["new_value"]), now.loc[item, "price"]
        if abs(price - new) > 0.01:
            continue
        a, b = last["profit_after"] / 7, last["profit_before"] / 7
        rows.append([item, last["title"], now.loc[item, "sku"], price, old, a, b, (b - a) / abs(a) * 100 if a else float("nan"),
                     "profit fell in the week after the last price change, so put it back"])
    return pd.DataFrame(rows, columns=COLS)


def apply_changes(analysis, price_items=(), tag_items=(), dry_run=True):
    """Apply the chosen suggestions. Returns a list of (worked, message).
    One failure never stops the rest. With dry_run nothing is sent."""
    store, results = analysis.store, []
    conn = None if dry_run else connect(store)
    rows = analysis.listings.set_index("item", drop=False)
    prices = analysis.prices.set_index("item")["recommended_price"].to_dict()
    tags = analysis.tags.set_index("item")["recommended_tags"].to_dict()
    jobs = [("price", i) for i in price_items] + [("tags", i) for i in tag_items]
    for kind, item in jobs:
        l = rows.loc[item]
        label = f"{store['name']}: {l['title'][:50]}"
        old, new = (l["price"], prices[item]) if kind == "price" else (l["tags"], tags[item])
        text = f"{old:.2f} to {new:.2f}" if kind == "price" else f"add {new}"
        if dry_run:
            results.append((True, f"[test] {label}: {kind} {text}"))
            continue
        try:
            if kind == "price":
                conn.update_price(l, new)
                analysis.listings.loc[analysis.listings["item"] == item, "price"] = new
            else:
                new = ", ".join(conn.add_tags(l, [t.strip() for t in new.split(",")]))
                same = analysis.listings["product"] == l["product"]
                analysis.listings.loc[same, "tags"] = new
        except StoreError as e:
            results.append((False, f"{label}: {kind} not changed. {e}"))
            continue
        except Exception as e:
            results.append((False, f"{label}: {kind} may not have changed, check the store. {type(e).__name__}: {e}"))
            continue
        try:
            log_change(store, l, kind, old, new, conn.live)
        except OSError as e:
            results.append((False, f"{label}: {kind} changed, but the log couldn't be saved ({e})."))
            continue
        results.append((True, f"{label}: {kind} {text}"))
    return results
