"""Adds the facts the demand model learns from. Sales features only look backwards."""
import numpy as np

FEATURES = ["price_ratio", "log_usual_price", "dow", "month", "is_weekend", "title_len",
            "title_word_count", "num_tags", "units_sold_lag1", "units_avg7", "units_avg_before"]


def build_features(daily, listings):
    df = daily.merge(listings[["item", "title", "tags"]], on="item", how="left")
    df = df.sort_values(["item", "date"]).reset_index(drop=True)
    df["dow"], df["month"] = df["date"].dt.day_of_week, df["date"].dt.month
    df["is_weekend"] = (df["dow"] >= 5).astype(int)
    usual = df.groupby("item")["price"].transform("median")
    df["price_ratio"] = df["price"] / usual     # 1.10 means 10% above this item's usual price
    df["log_usual_price"] = np.log1p(usual)
    df["title_len"] = df["title"].str.len()
    df["title_word_count"] = df["title"].str.split().str.len()
    df["num_tags"] = df["tags"].map(lambda t: len([x for x in t.split(",") if x.strip()]))
    before = df.groupby("item")["units_sold"].shift(1)
    df["units_sold_lag1"] = before
    df["units_avg7"] = before.groupby(df["item"]).transform(lambda s: s.rolling(7, min_periods=1).mean())
    df["units_avg_before"] = before.groupby(df["item"]).transform(lambda s: s.expanding().mean())
    return df.dropna(subset=["units_sold_lag1"]).reset_index(drop=True)
