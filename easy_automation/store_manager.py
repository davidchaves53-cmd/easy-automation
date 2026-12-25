"""Remembers your stores. Names and settings go in data/stores.json. Passwords and
keys go in the computer's own password vault (Windows Credential Manager)."""
import json
import os
import re

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
STORES_FILE = os.path.join(DATA_DIR, "stores.json")
VAULT = "EasyAutomation"


def load_stores():
    if not os.path.exists(STORES_FILE):
        return []
    with open(STORES_FILE, encoding="utf-8") as f:
        return json.load(f)


def save_stores(stores):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STORES_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(stores, f, indent=2)
    os.replace(tmp, STORES_FILE)


def new_id(name, stores):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "store"
    used, sid, n = {s["id"] for s in stores}, base, 2
    while sid in used:
        sid, n = f"{base}-{n}", n + 1
    return sid


def save_store(store):
    stores = [s for s in load_stores()]
    for i, s in enumerate(stores):
        if s["id"] == store["id"]:
            stores[i] = store
            break
    else:
        stores.append(store)
    save_stores(stores)


def remove_store(store):
    from stores import CONNECTORS
    for key, _, secret, _ in CONNECTORS[store["platform"]].fields:
        if secret:
            set_secret(store["id"], key, "")
    save_stores([s for s in load_stores() if s["id"] != store["id"]])


def get_secret(store_id, key):
    import keyring
    from stores import StoreError
    try:
        return keyring.get_password(VAULT, f"{store_id}:{key}") or ""
    except keyring.errors.KeyringError as e:
        raise StoreError(f"Can't open this computer's password vault: {e}") from None


def set_secret(store_id, key, value):
    import keyring
    from stores import StoreError
    name = f"{store_id}:{key}"
    try:
        if value:
            keyring.set_password(VAULT, name, value)
        elif keyring.get_password(VAULT, name):
            keyring.delete_password(VAULT, name)
    except keyring.errors.KeyringError as e:
        raise StoreError(f"Can't save to this computer's password vault: {e}") from None
