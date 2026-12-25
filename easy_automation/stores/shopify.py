"""Shopify Admin GraphQL API."""
import re
import time

from .base import LISTING_COLS, ORDER_COLS, Store, StoreError, frame

VERSION = "2026-10"
LINE = """pageInfo{hasNextPage endCursor} nodes{sku title quantity
  originalUnitPriceSet{shopMoney{amount}} variant{id} product{id}}"""


class ShopifyStore(Store):
    label = "Shopify"
    fields = [
        ("domain", "Store address (name.myshopify.com)", False, True),
        ("client_id", "Client ID", False, False),
        ("client_secret", "Client secret", True, False),
        ("access_token", "Admin API token (older apps only)", True, False),
    ]

    def __init__(self, store):
        super().__init__(store)
        self._token, self._expires = None, 0

    def host(self):
        d = re.sub(r"^https?://", "", self.need("domain").lower()).split("/")[0]
        if "." not in d:
            d += ".myshopify.com"
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", d):
            raise StoreError(f"{self.name}: use the name.myshopify.com address, not your own domain.")
        return d

    def token(self):
        if self.get("access_token"):
            return self.get("access_token")
        if time.time() > self._expires:
            data = self.json("POST", f"https://{self.host()}/admin/oauth/access_token", data={
                "grant_type": "client_credentials", "client_id": self.need("client_id"),
                "client_secret": self.need("client_secret")})
            self._token = data["access_token"]
            self._expires = time.time() + data.get("expires_in", 86399) - 300
        return self._token

    def gql(self, query, **variables):
        for attempt in range(6):
            data = self.json("POST", f"https://{self.host()}/admin/api/{VERSION}/graphql.json",
                             headers={"X-Shopify-Access-Token": self.token()},
                             json={"query": query, "variables": variables})
            errors = data.get("errors")
            if not errors:
                return data["data"]
            throttled = isinstance(errors, list) and any(
                (e.get("extensions") or {}).get("code") == "THROTTLED" for e in errors)
            if not throttled:
                break
            time.sleep(2 + attempt)             # a throttled request was not run, so repeating is safe
        text = errors if isinstance(errors, str) else "; ".join(e.get("message", "") for e in errors)
        raise StoreError(f"{self.name}: {text[:300]}")

    def mutate(self, name, query, **variables):
        errors = self.gql(query, **variables)[name]["userErrors"]
        if errors:
            raise StoreError("; ".join(e["message"] for e in errors))

    def fetch_orders(self, since):
        rows, after = [], None
        while True:
            page = self.gql("query($after:String,$q:String){orders(first:10,after:$after,query:$q,sortKey:CREATED_AT)"
                            "{pageInfo{hasNextPage endCursor} nodes{id createdAt cancelledAt test "
                            "lineItems(first:15){" + LINE + "}}}}",
                            after=after, q=f"created_at:>={since:%Y-%m-%d}")["orders"]
            for o in page["nodes"]:
                if o["cancelledAt"] or o["test"]:
                    continue
                items = o["lineItems"]
                while True:
                    for i in items["nodes"]:
                        rows.append([o["id"], (i["product"] or {}).get("id"), (i["variant"] or {}).get("id"),
                                     i["sku"], i["title"], i["quantity"],
                                     float(i["originalUnitPriceSet"]["shopMoney"]["amount"]), o["createdAt"]])
                    if not items["pageInfo"]["hasNextPage"]:
                        break
                    items = self.gql("query($id:ID!,$after:String){order(id:$id){lineItems(first:50,after:$after){"
                                     + LINE + "}}}", id=o["id"],
                                     after=items["pageInfo"]["endCursor"])["order"]["lineItems"]
            if not page["pageInfo"]["hasNextPage"]:
                return frame(rows, ORDER_COLS)
            after = page["pageInfo"]["endCursor"]

    def fetch_listings(self):
        rows, after = [], None
        while True:
            page = self.gql("query($after:String){productVariants(first:100,after:$after){pageInfo{hasNextPage endCursor}"
                            " nodes{id sku price inventoryQuantity product{id title tags productType status}}}}",
                            after=after)["productVariants"]
            for v in page["nodes"]:
                p = v["product"]
                if p["status"] == "ACTIVE":
                    rows.append([p["id"], v["id"], v["sku"], p["title"], ", ".join(p["tags"]),
                                 p["productType"], float(v["price"]), None,
                                 v.get("inventoryQuantity") or None])   # 0 can mean "not tracked"
            if not page["pageInfo"]["hasNextPage"]:
                return frame(rows, LISTING_COLS)
            after = page["pageInfo"]["endCursor"]

    def update_price(self, listing, new_price):
        self.mutate("productVariantsBulkUpdate",
                    "mutation($p:ID!,$v:[ProductVariantsBulkInput!]!){productVariantsBulkUpdate(productId:$p,variants:$v)"
                    "{userErrors{field message}}}",
                    p=listing["product_id"], v=[{"id": listing["variant_id"], "price": f"{new_price:.2f}"}])

    def add_tags(self, listing, new_tags):
        self.mutate("tagsAdd", "mutation($id:ID!,$t:[String!]!){tagsAdd(id:$id,tags:$t){userErrors{field message}}}",
                    id=listing["product_id"], t=list(new_tags))
        return self.merge_tags([t.strip() for t in listing["tags"].split(",")], new_tags)
