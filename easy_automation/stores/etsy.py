"""Etsy Open API v3."""
import base64
import hashlib
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from .base import LISTING_COLS, ORDER_COLS, Store, StoreError, frame

API = "https://api.etsy.com/v3/application"
TOKEN_URL = "https://api.etsy.com/v3/public/oauth/token"
SCOPES = "listings_r listings_w transactions_r shops_r"


def money(m):
    return m["amount"] / m["divisor"]


def start_login(keystring, redirect_uri):
    """Returns (address to open in the browser, state, verifier)."""
    verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(16)
    digest = hashlib.sha256(verifier.encode()).digest()
    query = urlencode({
        "response_type": "code", "client_id": keystring, "redirect_uri": redirect_uri,
        "scope": SCOPES, "state": state, "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode()})
    return "https://www.etsy.com/oauth/connect?" + query, state, verifier


def finish_login(keystring, redirect_uri, returned_url, state, verifier):
    """Trade the address Etsy sent the browser back to for a refresh token."""
    q = parse_qs(urlparse(returned_url.strip()).query)
    if q.get("state", [""])[0] != state or "code" not in q:
        raise StoreError("That address isn't from this sign-in. Copy the whole address and try again.")
    try:
        r = requests.post(TOKEN_URL, timeout=30, data={
            "grant_type": "authorization_code", "client_id": keystring,
            "redirect_uri": redirect_uri, "code": q["code"][0], "code_verifier": verifier})
    except requests.RequestException:
        raise StoreError("Could not reach Etsy.") from None
    if not r.ok:
        raise StoreError(f"Etsy refused the sign-in: {r.text[:200]}")
    return r.json()["refresh_token"]


class EtsyStore(Store):
    label = "Etsy"
    fields = [
        ("shop_id", "Shop ID (number)", False, True),
        ("keystring", "App keystring", False, True),
        ("redirect_uri", "App callback URL (https)", False, True),
        ("shared_secret", "App shared secret", True, True),
        ("refresh_token", "Refresh token (filled in by Sign in)", True, True),
    ]
    max_tags = 13
    max_tag_len = 20

    def __init__(self, store):
        super().__init__(store)
        self._token, self._expires = None, 0

    def headers(self):
        if time.time() > self._expires:
            from store_manager import set_secret
            data = self.json("POST", TOKEN_URL, data={
                "grant_type": "refresh_token", "client_id": self.need("keystring"),
                "refresh_token": self.need("refresh_token")})
            self._token = data["access_token"]
            self._expires = time.time() + data.get("expires_in", 3600) - 120
            if data.get("refresh_token"):
                set_secret(self.store["id"], "refresh_token", data["refresh_token"])
        return {"Authorization": f"Bearer {self._token}",
                "x-api-key": f"{self.need('keystring')}:{self.need('shared_secret')}"}

    def call(self, method, path, **kw):
        return self.json(method, API + path, headers=self.headers(), **kw)

    def pages(self, path, **params):
        offset = 0
        while True:
            data = self.call("GET", path, params={**params, "limit": 100, "offset": offset})
            yield from data["results"]
            offset += 100
            if len(data["results"]) < 100:
                return

    def fetch_orders(self, since):
        rows, start, now = [], int(since.timestamp()), int(time.time())
        while start < now:                      # one month at a time keeps the page count small
            end = min(start + 30 * 86400, now)
            for rec in self.pages(f"/shops/{self.need('shop_id')}/receipts",
                                  min_created=start, max_created=end - 1, was_paid="true"):
                if str(rec.get("status", "")).lower() in ("canceled", "cancelled", "fully refunded"):
                    continue
                for t in rec["transactions"]:
                    rows.append([rec["receipt_id"], t["listing_id"], t.get("product_id"), t.get("sku"),
                                 t["title"], t["quantity"], money(t["price"]),
                                 rec.get("created_timestamp") or rec["create_timestamp"]])
            start = end
        df = frame(rows, ORDER_COLS)
        df["date"] = df["date"].astype("int64") * 1_000_000_000
        return df

    def fetch_listings(self):
        rows = []
        for l in self.pages(f"/shops/{self.need('shop_id')}/listings", state="active", includes="Inventory"):
            inv = l.get("inventory") or {}
            tags, cat = ", ".join(l.get("tags") or []), str(l.get("taxonomy_id") or "")
            if inv.get("price_on_property"):    # each variation has its own price
                for p in inv["products"]:
                    if p.get("offerings"):
                        rows.append([l["listing_id"], p["product_id"], p.get("sku"), l["title"], tags, cat,
                                     money(p["offerings"][0]["price"]), None, p["offerings"][0].get("quantity")])
            else:
                rows.append([l["listing_id"], "", (l.get("skus") or [""])[0], l["title"], tags, cat,
                             money(l["price"]), None, l.get("quantity")])
        return frame(rows, LISTING_COLS)

    def update_price(self, listing, new_price):
        path = f"/listings/{listing['product_id']}/inventory"
        inv = self.call("GET", path)
        by = set(inv.get("price_on_property") or [])

        def price_group(p):
            return sorted((v["property_id"], tuple(v.get("value_ids") or []), tuple(v.get("values") or []))
                          for v in p.get("property_values", []) if v["property_id"] in by)

        group = None
        if by:
            match = [p for p in inv["products"] if listing["variant_id"] and
                     str(p["product_id"]) == str(listing["variant_id"])]
            if not match and listing["sku"]:
                match = [p for p in inv["products"] if p.get("sku") == listing["sku"]]
            if not match:
                raise StoreError("this variation changed on Etsy. Run Analyze again.")
            group = price_group(match[0])

        products = []
        for p in inv["products"]:
            change = not by or price_group(p) == group
            offerings = []
            for o in p["offerings"]:
                item = {"quantity": o["quantity"], "is_enabled": o["is_enabled"],
                        "price": round(float(new_price), 2) if change else money(o["price"])}
                if o.get("readiness_state_id"):
                    item["readiness_state_id"] = o["readiness_state_id"]
                offerings.append(item)
            values = [{k: v for k, v in pv.items() if k != "scale_name"} for pv in p.get("property_values", [])]
            products.append({"sku": p.get("sku") or "", "offerings": offerings, "property_values": values})
        body = {"products": products}
        for key in ("price_on_property", "quantity_on_property", "sku_on_property", "readiness_state_on_property"):
            if key in inv:
                body[key] = inv[key] or []
        self.call("PUT", path, json=body)

    def add_tags(self, listing, new_tags):
        current = self.call("GET", f"/listings/{listing['product_id']}").get("tags") or []
        tags = self.merge_tags(current, new_tags)
        if tags != current:
            self.call("PATCH", f"/shops/{self.need('shop_id')}/listings/{listing['product_id']}",
                      data={"tags": ",".join(tags)})
        return tags
