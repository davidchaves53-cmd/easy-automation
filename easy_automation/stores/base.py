"""What every store connector has in common."""
import time

import pandas as pd
import requests

ORDER_COLS = ["order_id", "product_id", "variant_id", "sku", "title", "quantity", "price", "date"]
LISTING_COLS = ["product_id", "variant_id", "sku", "title", "tags", "category", "price", "cost", "stock"]


class StoreError(Exception):
    """A problem with one store, worded so it can be shown to the user."""


class Store:
    label = ""
    # (key, label shown in the window, is it secret?, is it required?)
    fields = []
    live = True          # True: changes go straight to the store. False: written to a file.
    max_tags = 250
    max_tag_len = 255

    def __init__(self, store):
        self.store = store
        self.name = store["name"]
        self.settings = store.get("settings", {})
        self.session = requests.Session()

    def get(self, key):
        from store_manager import get_secret
        secret = any(f[0] == key and f[2] for f in self.fields)
        value = get_secret(self.store["id"], key) if secret else self.settings.get(key, "")
        return str(value or "").strip()

    def need(self, key):
        value = self.get(key)
        if not value:
            label = next((f[1] for f in self.fields if f[0] == key), key)
            raise StoreError(f"{self.name}: '{label}' is missing. Edit the store to add it.")
        return value

    # ---- each connector writes these ----
    def fetch_orders(self, since):
        raise NotImplementedError

    def fetch_listings(self):
        raise NotImplementedError

    def update_price(self, listing, new_price):
        raise NotImplementedError

    def add_tags(self, listing, new_tags):
        """Add tags and keep the ones already there. Returns the full list."""
        raise NotImplementedError

    # ---- shared helpers ----
    def merge_tags(self, current, new):
        out = [t for t in current if t]
        have = {t.lower() for t in out}
        for tag in new:
            if len(out) >= self.max_tags:
                break
            if tag.lower() not in have and len(tag) <= self.max_tag_len:
                out.append(tag)
                have.add(tag.lower())
        return out

    def http(self, method, url, **kw):
        """Send a request. Waits when the store says slow down. Only reads are
        repeated after a server error, so a change is never sent twice."""
        kw.setdefault("timeout", 30)
        for attempt in range(5):
            try:
                r = self.session.request(method, url, **kw)
            except requests.RequestException as e:
                if method == "GET" and attempt < 2:
                    time.sleep(2 ** attempt)
                    continue
                raise StoreError(f"{self.name}: could not reach the store ({type(e).__name__}).") from None
            slow_down = r.status_code == 429
            broken = r.status_code >= 500 and method == "GET"
            if (slow_down or broken) and attempt < 4:
                try:
                    wait = float(r.headers.get("Retry-After", 2 ** attempt))
                except ValueError:
                    wait = 2 ** attempt
                time.sleep(min(wait, 30))
                continue
            break
        if r.status_code in (401, 403):
            raise StoreError(f"{self.name}: the store refused the login or a permission is missing "
                             f"(error {r.status_code}). {r.text[:200]}")
        if not r.ok:
            raise StoreError(f"{self.name}: error {r.status_code}. {r.text[:300]}")
        return r

    def json(self, method, url, **kw):
        r = self.http(method, url, **kw)
        try:
            return r.json()
        except ValueError:
            raise StoreError(f"{self.name}: the store sent back something unreadable. "
                             "Check the store address.") from None


def frame(rows, cols):
    return pd.DataFrame(rows, columns=cols)
