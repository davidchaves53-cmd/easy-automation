"""WooCommerce REST API v3."""
from .base import LISTING_COLS, ORDER_COLS, Store, StoreError, frame


class WooCommerceStore(Store):
    label = "WooCommerce"
    fields = [
        ("url", "Store address (https://...)", False, True),
        ("consumer_key", "Consumer key", True, True),
        ("consumer_secret", "Consumer secret", True, True),
    ]

    def call(self, method, path, **kw):
        base = self.need("url").rstrip("/")
        if not base.startswith("https://"):
            raise StoreError(f"{self.name}: the address must start with https:// to keep your keys private.")
        return self.json(method, f"{base}/wp-json/wc/v3/{path}", allow_redirects=False,
                         auth=(self.need("consumer_key"), self.need("consumer_secret")), **kw)

    def pages(self, path, **params):
        page = 1
        while True:
            data = self.call("GET", path, params={**params, "per_page": 100, "page": page})
            yield from data
            if len(data) < 100:
                return
            page += 1

    def fetch_orders(self, since):
        rows = []
        for o in self.pages("orders", after=f"{since:%Y-%m-%dT%H:%M:%S}", status="processing,completed"):
            for i in o["line_items"]:
                qty = i["quantity"] or 0
                if qty > 0:
                    rows.append([o["id"], i["product_id"], i.get("variation_id") or "", i.get("sku"), i["name"], qty,
                                 float(i["subtotal"]) / qty, o["date_created"]])
        return frame(rows, ORDER_COLS)

    def fetch_listings(self):
        rows = []
        for p in self.pages("products", status="publish"):
            tags = ", ".join(t["name"] for t in p["tags"])
            cat = p["categories"][0]["name"] if p["categories"] else ""
            items = [(v["id"], v) for v in self.pages(f"products/{p['id']}/variations")] \
                if p["type"] == "variable" else [("", p)]
            for vid, item in items:
                if item.get("price"):
                    rows.append([p["id"], vid, item.get("sku"), p["name"], tags, cat, float(item["price"]),
                                 None, item.get("stock_quantity")])
        return frame(rows, LISTING_COLS)

    def update_price(self, listing, new_price):
        path = f"products/{listing['product_id']}"
        if listing["variant_id"]:
            path += f"/variations/{listing['variant_id']}"
        if self.call("GET", path).get("sale_price"):
            raise StoreError("this item has a sale price. End the sale first, then change the price.")
        self.call("PUT", path, json={"regular_price": f"{new_price:.2f}"})

    def add_tags(self, listing, new_tags):
        path = f"products/{listing['product_id']}"
        current = {t["name"]: t["id"] for t in self.call("GET", path)["tags"]}
        tags = self.merge_tags(list(current), new_tags)
        ids = []
        for name in tags:
            if name not in current:
                found = [t for t in self.pages("products/tags", search=name) if t["name"].lower() == name.lower()]
                current[name] = (found[0] if found else self.call("POST", "products/tags", json={"name": name}))["id"]
            ids.append({"id": current[name]})
        self.call("PUT", path, json={"tags": ids})
        return tags
