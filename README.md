# Easy Automation

A CEO agent for online stores. It checks all your stores, ranks what to do next by estimated profit, and makes the changes you approve.

## What it does

- **Briefing:** sales, estimated profit, trends and best sellers for each store, plus progress toward a monthly sales goal
- **Decisions:** price changes, tags, restocking, sales drops and items losing money
- **Approval first:** in the app, nothing changes until you select it and press Approve
- **Follow-up:** compares the week before and after each change, and suggests undoing price changes that hurt profit
- **Ask the CEO:** answers questions about your numbers with a local Ollama model, so sales data stays on your computer

## Supported stores

| Store | How it connects |
|---|---|
| Etsy, Shopify, WooCommerce | Directly, through each store's API |
| eBay, Amazon and others | Order and product files (CSV). Approved changes are written to a file to upload |

## Run it

Needs Python 3.10 or newer.

```
cd easy_automation
pip install -r requirements.txt
python main.py
```

To run without the window, on a schedule: `python auto_run.py`. It only reports unless you add `--apply`.

Store keys are kept in your computer's password vault, never in the project files.

## Status

Tested with simulated store connections and sample sales data. Try one small change first on a live store.

Price suggestions need about 60 days of sales and items that have sold at two or more prices. Profit figures are estimates.

**Built with:** Python, pandas, scikit-learn, Tkinter, Ollama

## Licensing

This software requires a paid commercial license for any use.

[Buy License](https://buy.stripe.com/4gM8wR9lS8evaDudfK1Jm01)
