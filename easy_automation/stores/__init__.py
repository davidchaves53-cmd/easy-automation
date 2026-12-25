"""Store connectors. To support another platform, write a class like the ones
here and add it to CONNECTORS. Nothing else in the app has to change."""
from .base import StoreError
from .csv_store import CsvStore
from .etsy import EtsyStore
from .shopify import ShopifyStore
from .woocommerce import WooCommerceStore

CONNECTORS = {
    "etsy": EtsyStore,
    "shopify": ShopifyStore,
    "woocommerce": WooCommerceStore,
    "csv": CsvStore,
}


def connect(store):
    """Build the right connector for a store saved in store_manager."""
    platform = store["platform"]
    if platform not in CONNECTORS:
        raise StoreError(f"Unknown store type: {platform}")
    return CONNECTORS[platform](store)
