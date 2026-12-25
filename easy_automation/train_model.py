"""Trains one store's demand model and checks it against a simple guess."""
import os

import joblib
import numpy as np
from sklearn.ensemble import RandomForestRegressor

from feature_engineering import FEATURES
from store_manager import DATA_DIR

MIN_ROWS = 60


def new_model():
    # Price may only push predicted sales down or leave them alone, never up.
    rule = [-1 if f == "price_ratio" else 0 for f in FEATURES]
    return RandomForestRegressor(n_estimators=300, max_depth=12, min_samples_leaf=5,
                                 monotonic_cst=rule, random_state=42, n_jobs=-1)


def train_model(df, store_id):
    """Returns (model or None, message). No model unless it beats the listing's own average."""
    if len(df) < MIN_ROWS:
        return None, f"only {len(df)} days of listing history, need {MIN_ROWS} for price suggestions"
    days = np.sort(df["date"].unique())
    cut = days[int(len(days) * 0.8)]            # test on the newest days, never on shuffled ones
    train, test = df[df["date"] < cut], df[df["date"] >= cut]
    if len(train) < 30 or len(test) < 10:
        return None, "not enough history to check the model"
    model = new_model().fit(train[FEATURES], train["units_sold"])

    def rmse(pred):
        return float(np.sqrt(np.mean((test["units_sold"] - pred) ** 2)))
    ours, simple = rmse(model.predict(test[FEATURES])), rmse(test["units_avg_before"])
    score = f"average miss {ours:.2f} units a day, simple average misses by {simple:.2f}"
    if ours > simple * 0.98:                    # must be at least 2% better
        return None, f"the model is not clearly better than a simple average ({score}), so no price suggestions"
    model = new_model().fit(df[FEATURES], df["units_sold"])
    model.n_jobs = 1                            # faster for the many small lookups that follow
    os.makedirs(os.path.join(DATA_DIR, "models"), exist_ok=True)
    joblib.dump(model, os.path.join(DATA_DIR, "models", f"{store_id}_demand_model.pkl"))
    return model, f"model passed its check ({score})"
