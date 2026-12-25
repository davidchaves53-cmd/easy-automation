"""Suggests tags that similar, better-selling listings in the same store use."""
import re

import pandas as pd

STOP = set("the and for with from this that your you our are not set new gift one two pcs pack size color "
           "small medium large inch".split())


def words(text):
    return {w for w in re.findall(r"[^\W_]{3,}", text.lower()) if w not in STOP and not w.isdigit()}


def generate_seo_recommendations(orders, listings, max_tags=250, max_tag_len=255, top=5):
    sold = orders.merge(listings[["item", "product"]], on="item").groupby("product")["quantity"].sum()
    items = listings.drop_duplicates("product").reset_index(drop=True)
    info = []
    for _, l in items.iterrows():
        tags = [t.strip() for t in l["tags"].split(",") if t.strip()]
        info.append({"tags": tags, "title": words(l["title"]), "all": words(l["title"] + " " + l["tags"]),
                     "category": l["category"].lower(), "units": float(sold.get(l["product"], 0))})
    rows = []
    for i, me in enumerate(info):
        room = min(top, max_tags - len(me["tags"]))
        if room <= 0 or not me["title"]:
            continue
        have, scores = {t.lower() for t in me["tags"]}, {}
        for j, other in enumerate(info):
            shared = len(me["title"] & other["title"])
            same_cat = bool(me["category"]) and me["category"] == other["category"]
            alike = shared + same_cat
            if i == j or not shared or alike < 2 or other["units"] <= me["units"]:
                continue                        # must be a similar product that sells better
            for term in other["tags"] or sorted(other["title"]):
                key = term.lower()
                if key not in have and len(term) <= max_tag_len and not words(term) <= me["all"]:
                    scores[key] = scores.get(key, 0) + other["units"] * alike
        best = sorted(scores, key=lambda k: (-scores[k], k))[:room]
        if best:
            l = items.iloc[i]
            rows.append([l["item"], l["title"], l["tags"], ", ".join(best)])
    return pd.DataFrame(rows, columns=["item", "title", "current_tags", "recommended_tags"])
