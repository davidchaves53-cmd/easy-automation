"""Suggests prices, staying inside prices each listing has really sold at."""
import numpy as np
import pandas as pd

from feature_engineering import FEATURES

MAX_CHANGE = 0.20        # never move a price more than 20% at once
MIN_GAIN = 0.03          # ignore suggestions worth less than 3% more profit
MIN_DAYS_PER_PRICE = 7
MIN_UNITS = 10
COLS = ["item", "title", "sku", "current_price", "recommended_price", "current_profit_day", "expected_profit_day",
        "gain_pct", "why"]


def suggest_price(listing, history, model, fee_rate, cost_pct):
    """Returns (price, profit a day now, profit a day then) or a reason there is none."""
    if history["units_sold"].sum() < MIN_UNITS:
        return "too few sales"
    levels = history["price"].round(2).value_counts()
    tried = levels[levels >= MIN_DAYS_PER_PRICE].index
    if len(tried) < 2:
        return "only ever sold at one price"
    now = float(listing["price"])
    low, high = max(min(tried), now * (1 - MAX_CHANGE)), min(max(tried), now * (1 + MAX_CHANGE))
    if low >= high:
        return "current price is outside the prices tried"
    usual = history["price"].median()
    cost = listing["cost"] if pd.notna(listing["cost"]) else usual * cost_pct
    recent = history.tail(28)[FEATURES]
    prices = np.append(np.linspace(low, high, 9).round(2), now)
    rows = pd.concat([recent.assign(price_ratio=p / usual) for p in prices], ignore_index=True)
    units = model.predict(rows).reshape(len(prices), -1).mean(axis=1)
    profit = (prices * (1 - fee_rate) - cost) * units
    best = int(np.argmax(profit))
    if profit[best] <= 0:
        return "no profitable price in the range tried"
    if abs(prices[best] - now) < 0.10 or profit[best] - profit[-1] < MIN_GAIN * abs(profit[-1]):
        return "current price already looks best"
    return float(prices[best]), float(profit[-1]), float(profit[best])


def generate_price_recommendations(df, listings, model, fee_rate=0.08, cost_pct=0.0):
    """Returns (suggestions, {reason: how many listings got none for it})."""
    rows, reasons = [], {}
    history = dict(tuple(df.groupby("item")))
    for _, l in listings.iterrows():
        if l["item"] not in history:
            result = "no sales yet"
        else:
            result = suggest_price(l, history[l["item"]], model, fee_rate, cost_pct)
        if isinstance(result, str):
            reasons[result] = reasons.get(result, 0) + 1
            continue
        price, before, after = result
        rows.append([l["item"], l["title"], l["sku"], l["price"], price, before, after,
                     (after - before) / abs(before) * 100 if before else np.nan,
                     "the demand model expects more profit at this price"])
    out = pd.DataFrame(rows, columns=COLS)
    return out.sort_values("gain_pct", ascending=False).reset_index(drop=True), reasons
