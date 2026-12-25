"""Any other store (eBay, Amazon, Square, Walmart, Wix...) through the order and
product files it lets you download. Changes are written to a file to upload."""
import csv
import io
import os
import re
from datetime import datetime

import pandas as pd

from .base import LISTING_COLS, ORDER_COLS, Store, StoreError

# Column names used by different stores, compared with spaces and symbols removed.
ORDER_ALIASES = {
    "order_id": ["orderid", "ordernumber", "amazonorderid", "order", "transactionid", "receiptid", "name"],
    "product_id": ["listingid", "productid", "itemid", "itemnumber", "asin", "lineitemproductid"],
    "sku": ["sku", "lineitemsku", "customlabel", "customlabelsku", "sellersku", "itemsku", "productsku"],
    "title": ["title", "itemname", "itemtitle", "productname", "lineitemname", "item", "listingtitle", "product"],
    "quantity": ["quantity", "lineitemquantity", "qty", "quantitypurchased", "unitssold", "quantitysold"],
    "price": ["price", "itemprice", "lineitemprice", "unitprice", "soldfor", "itemcost", "saleprice"],
    "date": ["orderdate", "saledate", "date", "createdat", "purchasedate", "datecreated", "creationtsz",
             "paidondate", "datepaid"],
}
LISTING_ALIASES = {
    "product_id": ["listingid", "productid", "itemid", "itemnumber", "asin", "asin1", "handle", "id"],
    "sku": ["sku", "variantsku", "customlabel", "customlabelsku", "sellersku", "itemsku"],
    "title": ["title", "itemname", "productname", "name", "listingtitle"],
    "tags": ["tags", "keywords", "searchterms"],
    "category": ["category", "productcategory", "type", "producttype", "categories", "ebaycategory1name"],
    "price": ["price", "variantprice", "regularprice", "currentprice", "startprice", "listprice"],
    "cost": ["cost", "costperitem", "unitcost", "costprice"],
    "stock": ["stock", "quantity", "variantinventoryqty", "availablequantity", "quantityavailable", "onhand", "inventory"],
}
ORDER_NEEDS = ["quantity", "price", "date"]
LISTING_NEEDS = ["title", "price"]


def squash(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def read_table(path, aliases):
    """Read a CSV or tab file, skipping any lines above the real header."""
    if not os.path.exists(path):
        raise StoreError(f"File not found: {path}")
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    known = {a for names in aliases.values() for a in names}
    lines = text.splitlines(keepends=True)
    best = (0, 0, ",")
    for n, line in enumerate(lines[:25]):
        for sep in (",", "\t", ";"):
            cells = next(csv.reader([line], delimiter=sep), [])
            score = sum(squash(c) in known for c in cells)
            if score > best[0]:
                best = (score, n, sep)
    if not best[0]:                             # no names we know: go by the separator that splits it most
        n = next((i for i, line in enumerate(lines) if line.strip()), 0)
        if not lines:
            raise StoreError(f"File is empty: {path}")
        best = (0, n, max((",", "\t", ";"), key=lambda s: len(next(csv.reader([lines[n]], delimiter=s), []))))
    df = pd.read_csv(io.StringIO("".join(lines[best[1]:])), sep=best[2], dtype=str, index_col=False,
                     skip_blank_lines=True)
    df.columns = [str(c).strip() for c in df.columns]
    return df.dropna(how="all")


def guess_columns(headers, aliases):
    by_name = {}
    for h in headers:
        by_name.setdefault(squash(h), h)
    return {field: next((by_name[a] for a in names if a in by_name), "") for field, names in aliases.items()}


def to_number(s):
    def one(v):
        v = re.sub(r"[^\d.,-]", "", str(v))
        if "," in v and "." in v:
            v = v.replace(".", "").replace(",", ".") if v.rfind(",") > v.rfind(".") else v.replace(",", "")
        elif "," in v:
            v = v.replace(",", ".") if re.search(r",\d{1,2}$", v) else v.replace(",", "")
        try:
            return float(v)
        except ValueError:
            return float("nan")
    return s.map(one).astype(float)


def to_dates(s):
    text = s.astype(str).str.strip()
    if text.str.fullmatch(r"\d{10}").mean() > 0.9:
        return pd.to_datetime(text.astype(float), unit="s", errors="coerce", utc=True)
    first = pd.to_numeric(text.str.extract(r"^(\d{1,2})[/.\-]\d{1,2}[/.\-]\d{2,4}")[0], errors="coerce")
    return pd.to_datetime(text, errors="coerce", utc=True, format="mixed", dayfirst=bool((first > 12).any()))


class CsvStore(Store):
    label = "Any other store (CSV files)"
    fields = [
        ("orders_file", "Orders file", False, True),
        ("listings_file", "Products file (optional)", False, False),
    ]
    live = False

    def __init__(self, store):
        super().__init__(store)
        self.notes = []

    def table(self, which, aliases, needs, cols):
        try:
            df = read_table(self.need(which), aliases)
        except StoreError as e:
            raise StoreError(f"{self.name}: {e}") from None
        picked = {**guess_columns(df.columns, aliases),
                  **{k: v for k, v in (self.settings.get(which + "_columns") or {}).items() if k in aliases}}
        missing = [f for f in needs if picked.get(f) not in df.columns]
        if missing:
            raise StoreError(f"{self.name}: can't tell which column is the {', '.join(missing)} in "
                             f"{os.path.basename(self.need(which))}. Edit the store and pick it.")
        out = pd.DataFrame({c: df[picked[c]] if picked.get(c) in df.columns else None for c in cols}, index=df.index)
        return out.reset_index(drop=True)

    def fetch_orders(self, since):
        df = self.table("orders_file", ORDER_ALIASES, ORDER_NEEDS, ORDER_COLS)
        if df[["sku", "title", "product_id"]].isna().all().all():
            raise StoreError(f"{self.name}: the orders file needs an SKU, title or product ID column.")
        if df["order_id"].notna().any():        # some exports fill in the date on the first row only
            df["date"] = df.groupby("order_id")["date"].ffill()
        df["quantity"], df["price"], df["date"] = to_number(df["quantity"]), to_number(df["price"]), to_dates(df["date"])
        if self.settings.get("price_is_total"):
            df["price"] = df["price"] / df["quantity"].where(df["quantity"] > 0)
        good = df["quantity"].gt(0) & df["price"].gt(0) & df["date"].notna()
        if (~good).any():
            self.notes.append(f"skipped {int((~good).sum())} order rows with no usable date, price or quantity")
        return df[good]

    def fetch_listings(self):
        if not self.get("listings_file"):
            return pd.DataFrame(columns=LISTING_COLS)
        df = self.table("listings_file", LISTING_ALIASES, LISTING_NEEDS, LISTING_COLS)
        if df["product_id"].notna().any():      # variant rows often leave the title and tags blank
            for c in ("title", "tags", "category"):
                df[c] = df.groupby("product_id")[c].ffill()
        for c in ("price", "cost", "stock"):
            df[c] = to_number(df[c])
        dup = df["product_id"].notna() & df.duplicated("product_id", keep=False) & df["sku"].notna()
        df["variant_id"] = df["sku"].where(dup, "")
        return df[df["price"] > 0]

    def _write(self, listing, what, value):
        from store_manager import DATA_DIR
        folder = os.path.join(DATA_DIR, "updates")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{self.store['id']}_{what}_{datetime.now():%Y-%m-%d}.csv")
        new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["Product ID", "SKU", "Title", what.capitalize()])
            w.writerow([listing["product_id"], listing["sku"], listing["title"], value])

    def update_price(self, listing, new_price):
        self._write(listing, "price", f"{new_price:.2f}")

    def add_tags(self, listing, new_tags):
        tags = self.merge_tags([t.strip() for t in listing["tags"].split(",")], new_tags)
        self._write(listing, "tags", ", ".join(tags))
        return tags
