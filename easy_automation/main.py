"""Easy Automation: a CEO agent for all your online stores, in one window."""
import queue
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, simpledialog, ttk

import ceo_agent
import store_manager as sm
from automation_engine import analyze, apply_changes
from stores import CONNECTORS, StoreError, connect
from stores import csv_store, etsy

BG, PANEL, FG, ACCENT = "#1e1e1e", "#2a2a2a", "#f0f0f0", "#3b82f6"


def style(root):
    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=BG, foreground=FG, fieldbackground=PANEL, bordercolor="#444", font=("Segoe UI", 10))
    s.configure("TButton", background="#3a3a3a", padding=6)
    s.map("TButton", background=[("disabled", "#262626"), ("active", "#4a4a4a")], foreground=[("disabled", "#777")])
    s.configure("Go.TButton", background=ACCENT, foreground="white")
    s.map("Go.TButton", background=[("disabled", "#263a5c"), ("active", "#2563eb")])
    s.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=FG, rowheight=26)
    s.configure("Treeview.Heading", background="#3a3a3a", foreground=FG)
    s.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", "white")])
    s.configure("TNotebook.Tab", background="#333", foreground=FG, padding=(14, 6))
    s.map("TNotebook.Tab", background=[("selected", ACCENT)])
    s.configure("TCombobox", arrowcolor=FG, background="#3a3a3a")
    s.map("TCombobox", fieldbackground=[("readonly", PANEL)], foreground=[("readonly", FG)])
    s.map("TCheckbutton", background=[("active", BG)])
    root.configure(bg=BG)
    root.option_add("*TCombobox*Listbox.background", PANEL)
    root.option_add("*TCombobox*Listbox.foreground", FG)


class StoreDialog(tk.Toplevel):
    """Add or edit one store."""

    def __init__(self, parent, store=None):
        super().__init__(parent, bg=BG)
        self.old, self.saved = store, None
        self.title("Edit store" if store else "Add a store")
        self.transient(parent)
        self.body = ttk.Frame(self, padding=16)
        self.body.pack(fill="both", expand=True)
        self.body.columnconfigure(1, weight=1)
        self.kinds = {c.label: k for k, c in CONNECTORS.items()}
        self.name = tk.StringVar(value=store["name"] if store else "")
        self.kind = tk.StringVar(value=CONNECTORS[store["platform"]].label if store else "Etsy")
        self.fee = tk.StringVar(value=f"{store.get('fee_rate', 0.08) * 100:g}" if store else "8")
        self.cost = tk.StringVar(value=f"{store.get('cost_pct', 0) * 100:g}" if store else "0")
        self.currency = tk.StringVar(value=store.get("currency", "USD") if store else "USD")
        self.is_total = tk.BooleanVar(value=bool(store and store["settings"].get("price_is_total")))
        self.vars, self.maps = {}, {}
        self.row(0, "Store name", ttk.Entry(self.body, textvariable=self.name, width=48))
        box = ttk.Combobox(self.body, textvariable=self.kind, values=list(self.kinds),
                           state="disabled" if store else "readonly")
        box.bind("<<ComboboxSelected>>", lambda e: self.show_fields())
        self.row(1, "Type", box)
        self.row(2, "Store fees, % of price", ttk.Entry(self.body, textvariable=self.fee))
        self.row(3, "Your cost, % of price (if not listed)", ttk.Entry(self.body, textvariable=self.cost))
        self.row(4, "Currency", ttk.Combobox(self.body, textvariable=self.currency,
                                             values=["USD", "EUR", "GBP", "CAD", "AUD"]))
        self.area = ttk.Frame(self.body)
        self.area.grid(row=5, column=0, columnspan=2, sticky="ew")
        self.area.columnconfigure(1, weight=1)
        bar = ttk.Frame(self.body)
        bar.grid(row=6, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Save", style="Go.TButton", command=self.save).pack(side="right", padx=8)
        self.show_fields()
        self.grab_set()

    def row(self, n, label, widget, parent=None):
        ttk.Label(parent or self.body, text=label).grid(row=n, column=0, sticky="w", pady=4, padx=(0, 12))
        widget.grid(row=n, column=1, sticky="ew", pady=4)

    def show_fields(self):
        for w in self.area.winfo_children():
            w.destroy()
        self.vars, self.maps, self.platform = {}, {}, self.kinds[self.kind.get()]
        n = 0
        for key, label, secret, required in CONNECTORS[self.platform].fields:
            saved = "" if secret or not self.old else self.old["settings"].get(key, "")
            var = self.vars[key] = tk.StringVar(value=saved)
            if secret and self.old:
                label += " (blank = keep saved)"
            if key.endswith("_file"):
                f = ttk.Frame(self.area)
                ttk.Entry(f, textvariable=var, width=40).pack(side="left", fill="x", expand=True)
                ttk.Button(f, text="Browse", command=lambda k=key: self.pick(k)).pack(side="left", padx=(6, 0))
                self.row(n, label, f, self.area)
                n += 1
                holder = ttk.Frame(self.area)
                holder.grid(row=n, column=0, columnspan=2, sticky="ew")
                self.maps[key] = (holder, {})
                if saved:
                    self.show_columns(key, self.old["settings"].get(key + "_columns"))
            else:
                self.row(n, label, ttk.Entry(self.area, textvariable=var, show="*" if secret else ""), self.area)
            n += 1
        if self.platform == "etsy":
            ttk.Button(self.area, text="Sign in to Etsy", command=self.etsy_login).grid(row=n, column=1, sticky="w", pady=6)
        if self.platform == "csv":
            ttk.Checkbutton(self.area, text="Order price is the line total, not the price of one (Amazon does this)",
                            variable=self.is_total).grid(row=n, column=0, columnspan=2, sticky="w", pady=6)

    def pick(self, key):
        path = filedialog.askopenfilename(parent=self, filetypes=[("Order and product files", "*.csv *.txt *.tsv"),
                                                                  ("All files", "*.*")])
        if path:
            self.vars[key].set(path)
            self.show_columns(key)

    def show_columns(self, key, saved=None):
        holder, _ = self.maps[key]
        for w in holder.winfo_children():
            w.destroy()
        aliases = csv_store.ORDER_ALIASES if key == "orders_file" else csv_store.LISTING_ALIASES
        try:
            heads = list(csv_store.read_table(self.vars[key].get(), aliases).columns)
        except Exception as e:
            self.maps[key] = (holder, {})
            ttk.Label(holder, text=f"Can't read this file: {e}", wraplength=460).pack(anchor="w")
            return
        guess, picks = saved or csv_store.guess_columns(heads, aliases), {}
        for i, field in enumerate(aliases):
            var = picks[field] = tk.StringVar(value=guess.get(field, ""))
            ttk.Label(holder, text=field.replace("_", " ").capitalize()).grid(
                row=i // 2, column=i % 2 * 2, sticky="w", padx=(12, 6), pady=2)
            ttk.Combobox(holder, textvariable=var, values=[""] + heads, state="readonly", width=20).grid(
                row=i // 2, column=i % 2 * 2 + 1, pady=2)
        self.maps[key] = (holder, picks)
        if key == "orders_file" and "amazon-order-id" in heads:
            self.is_total.set(True)

    def etsy_login(self):
        key, back = self.vars["keystring"].get().strip(), self.vars["redirect_uri"].get().strip()
        if not key or not back.startswith("https://"):
            messagebox.showinfo("Etsy", "Fill in the keystring and the https callback URL from your Etsy app first.", parent=self)
            return
        url, state, verifier = etsy.start_login(key, back)
        webbrowser.open(url)
        returned = simpledialog.askstring("Etsy", "Approve the app in your browser. When it sends you to your callback "
                                          "page,\ncopy the whole address from the address bar and paste it here:", parent=self)
        if not returned:
            return
        try:
            self.vars["refresh_token"].set(etsy.finish_login(key, back, returned, state, verifier))
            messagebox.showinfo("Etsy", "Signed in. Press Save to keep it.", parent=self)
        except StoreError as e:
            messagebox.showerror("Etsy", str(e), parent=self)

    def save(self):
        try:
            name = self.name.get().strip()
            if not name:
                raise StoreError("Give the store a name.")
            try:
                fee, cost = float(self.fee.get()) / 100, float(self.cost.get()) / 100
            except ValueError:
                raise StoreError("Fees and cost must be numbers.") from None
            if not (0 <= fee < 1 and 0 <= cost < 1):
                raise StoreError("Fees and cost must be from 0 to 99.")
            currency = self.currency.get().strip().upper()
            if not (len(currency) == 3 and currency.isalpha()):
                raise StoreError("Currency must be a 3-letter code like USD.")
            settings, secrets = {}, {}
            for key, label, secret, required in CONNECTORS[self.platform].fields:
                value = self.vars[key].get().strip()
                if required and not value and not (secret and self.old):
                    raise StoreError(f"Fill in: {label}")
                (secrets if secret else settings)[key] = value
            if self.platform == "csv":
                settings["price_is_total"] = self.is_total.get()
                for key, (_, picks) in self.maps.items():
                    if picks and settings[key]:
                        settings[key + "_columns"] = {f: v.get() for f, v in picks.items()}
            sid = self.old["id"] if self.old else sm.new_id(name, sm.load_stores())
            for key, value in secrets.items():
                if value:
                    sm.set_secret(sid, key, value)
            self.saved = {"id": sid, "name": name, "platform": self.platform, "fee_rate": fee, "cost_pct": cost,
                          "currency": currency,
                          "settings": settings}
            sm.save_store(self.saved)
        except StoreError as e:
            messagebox.showerror("Can't save", str(e), parent=self)
            return
        self.destroy()


class App:
    def __init__(self, root):
        self.root, self.results, self.jobs, self.busy = root, {}, queue.Queue(), False
        self.failures, self.brief, self.chat, self.actions = {}, None, [], {}
        root.title("Easy Automation")
        root.geometry("1260x720")
        root.minsize(900, 540)
        style(root)

        left = ttk.Frame(root, padding=12)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="CEO Agent", font=("Segoe UI", 16, "bold")).pack(anchor="w", pady=(0, 10))
        self.stores = ttk.Treeview(left, columns=("kind",), selectmode="extended", height=12)
        self.stores.heading("#0", text="Store")
        self.stores.heading("kind", text="Type")
        self.stores.column("#0", width=160)
        self.stores.column("kind", width=110)
        self.stores.pack(fill="both", expand=True)
        self.stores.bind("<Double-1>", lambda e: self.edit())
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=8)
        self.buttons = []
        for text, cmd in (("Add", self.add), ("Edit", self.edit), ("Remove", self.remove), ("Test", self.test)):
            b = ttk.Button(bar, text=text, command=cmd, width=7)
            b.pack(side="left", padx=2)
            self.buttons.append(b)
        self.go = ttk.Button(left, text="Run the business check", style="Go.TButton", command=self.analyze)
        self.go.pack(fill="x")
        ttk.Label(left, text="Runs the selected stores, or all of them.\nIt only reads. Nothing changes until you\n"
                             "approve it.", foreground="#aaa").pack(anchor="w", pady=6)
        self.buttons.append(self.go)
        ttk.Button(left, text="Set monthly sales goal", command=self.goal).pack(fill="x", pady=(6, 0))

        right = ttk.Frame(root, padding=(0, 12, 12, 12))
        right.pack(side="left", fill="both", expand=True)
        foot = ttk.Frame(right)
        foot.pack(side="bottom", fill="x", pady=(10, 0))
        self.tabs = ttk.Notebook(right)
        self.tabs.pack(fill="both", expand=True)
        self.briefing_tab()
        self.prices = self.table("Prices", [("store", "Store", 110), ("title", "Listing", 260), ("now", "Now", 70),
                                            ("new", "Suggested", 80), ("gain", "Est. profit change", 130)])
        self.tags = self.table("Tags", [("store", "Store", 110), ("title", "Listing", 220), ("add", "Tags to add", 330)])
        self.past = self.table("Past changes", [("when", "When", 125), ("store", "Store", 90), ("title", "Listing", 150),
                                                ("what", "Change", 110), ("result", "7 days before to after", 240)])
        self.chat_tab()
        page = ttk.Frame(self.tabs)
        self.log = tk.Text(page, bg=PANEL, fg=FG, relief="flat", wrap="word", padx=10, pady=10, state="disabled")
        self.log.pack(fill="both", expand=True)
        self.tabs.add(page, text="Messages")
        self.status = ttk.Label(foot, text="Add a store to begin.")
        self.status.pack(side="left")
        self.apply_btn = ttk.Button(foot, text="Approve selected", style="Go.TButton", command=self.apply)
        self.apply_btn.pack(side="right")
        self.buttons.append(self.apply_btn)
        self.progress = ttk.Progressbar(foot, mode="indeterminate", length=140)
        self.progress.pack(side="right", padx=12)
        self.refresh()
        self.root.after(100, self.poll)

    def briefing_tab(self):
        page = ttk.Frame(self.tabs)
        self.report = tk.Text(page, bg=PANEL, fg=FG, relief="flat", wrap="word", padx=14, pady=10, height=15,
                              font=("Segoe UI", 10), state="disabled")
        self.report.tag_configure("head", foreground="#7fb0ff", font=("Segoe UI", 11, "bold"))
        self.report.pack(fill="both", expand=True)
        ttk.Label(page, text="Decisions, biggest first").pack(anchor="w", pady=(8, 4))
        self.plan = self.table("", [("store", "Store", 95), ("title", "Listing", 140), ("do", "Decision", 220),
                                    ("monthly", "Est. profit/month", 125), ("who", "Who", 60), ("why", "Why", 210)], page)
        self.tabs.add(page, text="Briefing")
        self.write_report("Add your stores, then press Run the business check.")

    def write_report(self, text):
        self.report.config(state="normal")
        self.report.delete("1.0", "end")
        for line in text.split("\n"):
            self.report.insert("end", line + "\n", "head" if line.isupper() and ":" not in line else "")
        self.report.config(state="disabled")

    def chat_tab(self):
        page = ttk.Frame(self.tabs)
        self.talk = tk.Text(page, bg=PANEL, fg=FG, relief="flat", wrap="word", padx=14, pady=10, state="disabled",
                            font=("Segoe UI", 10))
        self.talk.tag_configure("you", foreground="#7fb0ff")
        foot = ttk.Frame(page)
        foot.pack(side="bottom", fill="x", pady=(8, 0))
        self.talk.pack(fill="both", expand=True)
        self.model = tk.StringVar()
        self.models = ttk.Combobox(foot, textvariable=self.model, state="readonly", width=24,
                                   postcommand=lambda: self.models.config(values=ceo_agent.local_models()))
        self.models.pack(side="left")
        self.question = ttk.Entry(foot)
        self.question.pack(side="left", fill="x", expand=True, padx=8)
        self.question.bind("<Return>", lambda e: self.ask())
        b = ttk.Button(foot, text="Ask", style="Go.TButton", command=self.ask)
        b.pack(side="left")
        self.buttons.append(b)
        self.tabs.add(page, text="Ask the CEO")
        self.speak("Ask about your numbers, such as: What should I do first? Which store is slipping? "
                   "Answers come from Ollama on this computer, so your sales data stays here.\n")

    def speak(self, text, tag=""):
        self.talk.config(state="normal")
        self.talk.insert("end", text + "\n", tag)
        self.talk.config(state="disabled")
        self.talk.see("end")

    def ask(self):
        q = self.question.get().strip()
        if self.busy or not q:
            return
        if not self.brief or not self.results:
            self.speak("Run the business check first, so I have numbers to work from.\n")
            return
        self.question.delete(0, "end")
        self.speak("You: " + q, "you")
        brief, data, chosen = self.brief, list(self.results.values()), self.model.get()

        def work():
            model = chosen or next(iter(ceo_agent.local_models()), None)
            if not model:
                return None, "I can't reach Ollama. Start it, make sure a model is installed, and ask again."
            return model, ceo_agent.ask(q, list(self.chat), brief, data, model)

        def done(out):
            model, answer = out
            if model:
                self.model.set(model)
                self.chat += [{"role": "user", "content": q}, {"role": "assistant", "content": answer}]
            self.speak("CEO: " + answer + "\n")
            self.status.config(text="Ready.")
        self.run("Thinking...", work, done)

    def goal(self):
        used = sorted({s.get("currency", "USD") for s in self.saved.values()}) or ["USD"]
        for cur in used:
            amount = simpledialog.askfloat("Monthly goal", f"Monthly sales goal in {cur}, all stores together (0 = none):",
                                           parent=self.root, minvalue=0, initialvalue=ceo_agent.load_goals().get(cur, 0))
            if amount is not None:
                ceo_agent.save_goal(cur, amount)
        self.show()

    def table(self, name, cols, parent=None):
        page = ttk.Frame(parent or self.tabs)
        t = ttk.Treeview(page, columns=[c[0] for c in cols], show="headings", selectmode="extended")
        for key, text, width in cols:
            t.heading(key, text=text)
            t.column(key, width=width, anchor="e" if key in ("now", "new", "gain", "monthly") else "w")
        bar = ttk.Scrollbar(page, command=t.yview)
        t.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        t.pack(fill="both", expand=True)
        if parent:
            page.pack(fill="both", expand=True)
        else:
            self.tabs.add(page, text=name)
        return t

    # ---- background work: the window never freezes ----
    def run(self, message, work, done):
        if self.busy:
            return
        self.busy = True
        self.status.config(text=message)
        self.progress.start(12)
        for b in self.buttons:
            b.state(["disabled"])

        def go():
            try:
                out, err = work(), None
            except Exception as e:
                out, err = None, e
            self.jobs.put((done, out, err))
        threading.Thread(target=go, daemon=True).start()

    def poll(self):
        try:
            while True:
                item = self.jobs.get_nowait()
                if isinstance(item, str):
                    self.status.config(text=item)
                    continue
                done, out, err = item
                self.busy = False
                self.progress.stop()
                for b in self.buttons:
                    b.state(["!disabled"])
                if err:
                    self.status.config(text="Something went wrong. See Messages.")
                    self.say(str(err) if isinstance(err, StoreError) else f"{type(err).__name__}: {err}")
                    self.tabs.select(self.log.master)
                else:
                    done(out)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def say(self, text):
        self.log.config(state="normal")
        self.log.insert("end", text + "\n")
        self.log.config(state="disabled")
        self.log.see("end")

    # ---- stores ----
    def refresh(self):
        self.stores.delete(*self.stores.get_children())
        self.saved = {s["id"]: s for s in sm.load_stores()}
        for sid, s in self.saved.items():
            label = "CSV files" if s["platform"] == "csv" else CONNECTORS[s["platform"]].label
            self.stores.insert("", "end", iid=sid, text=s["name"], values=(label,))

    def picked(self):
        return [self.saved[i] for i in self.stores.selection()]

    def add(self):
        self.root.wait_window(StoreDialog(self.root))
        self.refresh()

    def edit(self):
        if self.busy or not self.picked():
            return
        d = StoreDialog(self.root, self.picked()[0])
        self.root.wait_window(d)
        if d.saved:
            self.results.pop(d.saved["id"], None)   # old suggestions no longer apply
            self.show()
        self.refresh()

    def remove(self):
        for s in self.picked():
            if messagebox.askyesno("Remove store", f"Remove {s['name']} from this app? Your store itself isn't touched."):
                try:
                    sm.remove_store(s)
                except StoreError as e:
                    messagebox.showerror("Remove store", str(e))
                    continue
                self.results.pop(s["id"], None)
                self.failures.pop(s["id"], None)
        self.refresh()
        self.show()

    def test(self):
        picked = self.picked()
        if not picked:
            self.status.config(text="Click a store first.")
            return
        s = picked[0]
        self.run(f"Testing {s['name']}...", lambda: len(connect(s).fetch_listings()),
                 lambda n: self.status.config(text=f"{s['name']} works: {n} listings found."))

    # ---- analyze and apply ----
    def analyze(self):
        todo = self.picked() or list(self.saved.values())
        if not todo:
            self.status.config(text="Add a store first.")
            return

        def work():
            out = []
            for s in todo:
                self.jobs.put(f"Analyzing {s['name']}...")
                try:
                    out.append((s, analyze(s), None))
                except StoreError as e:
                    out.append((s, None, str(e)))
                except Exception as e:
                    out.append((s, None, f"{s['name']}: {type(e).__name__}: {e}"))
            return out

        def done(out):
            bad = 0
            for s, result, err in out:
                self.results.pop(s["id"], None)
                self.failures.pop(s["id"], None)
                if err:
                    self.failures[s["id"]] = err
                    bad += 1
                    self.say(err + "\n")
                else:
                    self.results[s["id"]] = result
                    self.say(s["name"] + "\n  " + "\n  ".join(result.notes) + "\n")
            self.show()
            self.status.config(text=f"{len(self.actions)} decisions." + (f" {bad} store(s) failed, see Messages." if bad else ""))
            self.tabs.select(0 if self.results else self.log.master)
        self.run("Checking the business...", work, done)

    def show(self):
        for t in (self.plan, self.prices, self.tags, self.past):
            t.delete(*t.get_children())
        self.rows, self.actions, self.brief = {}, {}, None
        if self.results or self.failures:
            self.brief = ceo_agent.build_briefing(list(self.results.values()), list(self.failures.values()))
            self.write_report(self.brief.text)
            for a in self.brief.actions:
                i = self.plan.insert("", "end", values=(
                    a.store, a.title, a.do, f"{a.monthly:,.0f} {a.currency}" if a.monthly else "",
                    "Agent" if a.can_apply else "You", a.why))
                self.actions[i] = a
        for sid, r in self.results.items():
            for _, p in r.prices.iterrows():
                gain = f"{p['gain_pct']:+.0f}%" if p["gain_pct"] == p["gain_pct"] else "now profitable"
                i = self.prices.insert("", "end", values=(r.store["name"], p["title"], f"{p['current_price']:.2f}",
                                                          f"{p['recommended_price']:.2f}", gain))
                self.rows[("price", i)] = (sid, p["item"])
            for _, p in r.tags.iterrows():
                i = self.tags.insert("", "end", values=(r.store["name"], p["title"], p["recommended_tags"]))
                self.rows[("tags", i)] = (sid, p["item"])
            for _, c in r.history.iloc[::-1].iterrows():
                what = f"{float(c['old_value']):.2f} to {float(c['new_value']):.2f}" if c["change_type"] == "price" else "tags added"
                self.past.insert("", "end", values=(c["timestamp"][:16].replace("T", " "), c["store"], c["title"], what, c["result"]))

    def apply(self):
        # Only the tab being looked at counts, so nothing hidden gets approved by accident.
        tab, picks = self.tabs.tab("current", "text"), []
        if tab == "Briefing":
            picked = [self.actions[i] for i in self.plan.selection()]
            picks = [(a.kind, a.store_id, a.item) for a in picked if a.can_apply]
            if picked and not picks:
                self.status.config(text="Those are jobs for you. The agent can only do rows marked Agent.")
                return
        elif tab in ("Prices", "Tags"):
            kind, table = ("price", self.prices) if tab == "Prices" else ("tags", self.tags)
            picks = [(kind, *self.rows[(kind, i)]) for i in table.selection()]
        chosen = {}
        for kind, sid, item in picks:
            chosen.setdefault(sid, {"price": [], "tags": []})[kind].append(item)
        if not chosen:
            self.status.config(text="Click the rows you want first. Hold Ctrl or Shift to pick several.")
            return
        lines = []
        for sid, c in chosen.items():
            s = self.saved[sid]
            how = "changed live in the store" if CONNECTORS[s["platform"]].live else "written to a file for you to upload"
            lines.append(f"{s['name']}: {len(c['price'])} prices, {len(c['tags'])} tag updates, {how}")
        if not messagebox.askyesno("Approve these changes?", "\n".join(lines) + "\n\nGo ahead?"):
            return

        def work():
            out = []
            for sid, c in chosen.items():
                out += apply_changes(self.results[sid], c["price"], c["tags"], dry_run=False)
            return out

        def done(out):
            for ok, message in out:
                self.say(("Done: " if ok else "FAILED: ") + message)
            for sid, c in chosen.items():       # finished rows leave the list, failed ones come back on re-analyze
                r = self.results[sid]
                r.prices = r.prices[~r.prices["item"].isin(c["price"])]
                r.tags = r.tags[~r.tags["item"].isin(c["tags"])]
            self.show()
            bad = sum(not ok for ok, _ in out)
            files = any(not CONNECTORS[self.saved[sid]["platform"]].live for sid in chosen)
            self.status.config(text=f"{len(out) - bad} done, {bad} failed." + (" Files are in data/updates." if files else ""))
            self.tabs.select(self.log.master)
        self.run("Applying...", work, done)


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
