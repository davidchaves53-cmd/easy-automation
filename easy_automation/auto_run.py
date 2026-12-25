"""Runs the CEO agent without the window, for scheduled use. Saves each briefing in data/briefings.

  python auto_run.py                     look only, change nothing
  python auto_run.py --store my-shop     just one store
  python auto_run.py --apply prices      also apply price suggestions
  python auto_run.py --apply all         also apply prices and tags

At most 10 changes are made per run, biggest first. Use --max-changes to alter that.
"""
import argparse
import os
import sys
from datetime import date

from automation_engine import analyze, apply_changes
from ceo_agent import build_briefing
from store_manager import DATA_DIR, load_stores
from stores import StoreError


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--store", help="store id from data/stores.json")
    p.add_argument("--days", type=int, default=365)
    p.add_argument("--apply", choices=["prices", "tags", "all"])
    p.add_argument("--max-changes", type=int, default=10)
    a = p.parse_args()
    stores = [s for s in load_stores() if a.store in (None, s["id"])]
    if not stores:
        print("No matching stores. Open main.py and add one first.")
        return 1
    done, failures, failed = [], [], 0
    for s in stores:
        print(f"\n=== {s['name']} ===")
        try:
            r = analyze(s, a.days)
        except StoreError as e:
            print(e)
            failures.append(str(e))
            failed += 1
            continue
        except Exception as e:                  # one bad store must not stop the others
            failures.append(f"{s['name']}: {type(e).__name__}: {e}")
            print(failures[-1])
            failed += 1
            continue
        print("\n".join(r.notes))
        out = os.path.join(DATA_DIR, "suggestions")
        os.makedirs(out, exist_ok=True)
        r.prices.to_csv(os.path.join(out, f"{s['id']}_prices.csv"), index=False)
        r.tags.to_csv(os.path.join(out, f"{s['id']}_tags.csv"), index=False)
        done.append(r)
    brief = build_briefing(done, failures)
    out = os.path.join(DATA_DIR, "briefings")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, f"{date.today()}.txt"), "w", encoding="utf-8") as f:
        f.write(brief.text)
    print("\n" + brief.text + "\n")
    allowed = {"prices": ("price",), "tags": ("tags",), "all": ("price", "tags"), None: ("price", "tags")}[a.apply]
    chosen = [x for x in brief.actions if x.kind in allowed][:max(0, a.max_changes)]
    for r in done:
        mine = [x for x in chosen if x.store_id == r.store["id"]]
        for ok, message in apply_changes(r, [x.item for x in mine if x.kind == "price"],
                                         [x.item for x in mine if x.kind == "tags"], dry_run=a.apply is None):
            print(message)
            failed += not ok
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
