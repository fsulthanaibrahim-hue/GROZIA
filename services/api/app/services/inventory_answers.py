"""Everyday inventory answers for the GROZIA Assistant (used when AI is off, and the wording guide when it is on).

Questions such as "Which products have low stock?", "Show expired products", "Show me the batches of Biscuit" or
"Give me an inventory summary" are matched by plain rules, answered from GROZIA's own lookups (ai_assistant.run_tool,
so the user's permissions are checked exactly as everywhere else) and written for a shop owner: short sentences,
small tables, real product names, quantities and dates (29 Nov 2026), and what the figures mean. No API names,
codes, field names or raw data ever reach the answer; technical problems are logged and explained in plain words.

answer() returns None for questions that are not about stock, expiry or batches; the general rules then take over.
"""

import logging
import re
from datetime import date

from app.services import ai_assistant as A
from app.services.units import qty_text

log = logging.getLogger("grozia.assistant")


PERMISSION = A.PERMISSION_MESSAGE


MAX_ROWS = 15


# ------------------------------------------------------------------ plain-language helpers

def nice_date(iso: str | None) -> str:
    if not iso:
        return "not recorded"
    d = date.fromisoformat(iso[:10])
    return f"{d.day} {d:%b %Y}"


def days_text(days: int | None) -> str:
    if days is None:
        return ""
    if days < 0:
        return f"{-days} day{'s' if days != -1 else ''} ago"
    if days == 0:
        return "today"
    return f"in {days} day{'s' if days != 1 else ''}"


def plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def table(headers: list[str], rows: list[list], more: int = 0) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    if more > 0:
        out.append(f"\n…and {plural(more, 'more row')}.")
    return "\n".join(out)


class Denied(Exception):
    pass


class Lookup:
    """Runs permission-checked lookups and remembers their friendly labels (shown under the answer)."""

    def __init__(self, db, acc):
        self.db, self.acc, self.used = db, acc, []

    def __call__(self, tool: str, args: dict) -> dict:
        result, label, is_error = A.run_tool(self.db, self.acc, tool, args)
        self.used.append({"tool": tool, "input": args, "label": label, "error": result.get("error") if is_error else None})
        if is_error:
            if result.get("error") == "permission_denied":
                raise Denied()
            log.info("Inventory answer lookup %s failed: %s", tool, result.get("error"))  # for developers, not the user
            raise LookupError("lookup failed")
        return result


def stock_text(v, unit: str | None = None) -> str:
    return "not counted yet" if isinstance(v, str) else qty_text(v, unit)


def level_text(v, unit: str | None) -> str:
    return qty_text(v, unit) if v else "—"


def status_word(item: dict) -> str:
    s = item["stock_status"]
    return {"out of stock": "Out of stock", "sufficient": "OK", "not recorded": "Not counted"}.get(s, "Low" if s.startswith("low") else s)


# ------------------------------------------------------------------ answers

def low_stock(look: Lookup, restock: bool) -> str:
    d = look("search_products", {"stock": "low", "sort_by": "stock_low", "limit": 25})
    items = d["items"]
    if not items:
        return "Good news: no products are below their reorder level right now."
    out_items = [i for i in items if i["stock_status"] == "out of stock"]
    rows = [[i["name"], stock_text(i["stock_on_hand"], i.get("unit")), level_text(i["reorder_level"], i.get("unit"))] for i in items[:MAX_ROWS]]
    head = (f"Your store has {plural(len(items), 'product')} with low stock"
            + (f", including {plural(len(out_items), 'product')} that {'is' if len(out_items) == 1 else 'are'} out of stock" if out_items else "") + ".")
    # restock first: out of stock first, then the one furthest below its reorder level
    first = sorted(items, key=lambda i: (i["stock_on_hand"] if isinstance(i["stock_on_hand"], int) else 0) - (i["reorder_level"] or 0))[0]
    why = ("it is out of stock" if first["stock_status"] == "out of stock"
           else f"it has only {qty_text(first['stock_on_hand'], first.get('unit'))} left against a reorder level of "
                f"{qty_text(first['reorder_level'], first.get('unit'))}")
    return (f"{head}\n\n{table(['Product', 'Available stock', 'Reorder level'], rows, len(items) - MAX_ROWS)}\n\n"
            f"**{'What to do' if restock else 'Suggestion'}:** Consider restocking **{first['name']}** first because {why}.")


def out_of_stock(look: Lookup) -> str:
    d = look("search_products", {"stock": "out", "limit": 25})
    if not d["items"]:
        return "Good news: no products are out of stock right now."
    rows = [[i["name"], i["category"], level_text(i["reorder_level"], i.get("unit"))] for i in d["items"][:MAX_ROWS]]
    return (f"{plural(len(d['items']), 'product is', 'products are')} out of stock.\n\n"
            f"{table(['Product', 'Category', 'Reorder level'], rows, len(d['items']) - MAX_ROWS)}\n\n"
            "**What this means:** customers cannot buy these until new stock arrives. Restock them first.")


def current_stock(look: Lookup) -> str:
    d = look("search_products", {"sort_by": "name", "limit": 25})
    total = d["catalogue"]["products_on_sale"]
    if not d["items"]:
        return "There are no products on sale yet."
    rows = [[i["name"], i["category"], stock_text(i["stock_on_hand"], i.get("unit")), status_word(i)] for i in d["items"][:MAX_ROWS]]
    low = sum(1 for i in d["items"] if i["stock_status"].startswith("low") or i["stock_status"] == "out of stock")
    return (f"You have **{plural(total, 'product')}** on sale.\n\n"
            f"{table(['Product', 'Category', 'Available stock', 'Status'], rows, min(total, 25) - MAX_ROWS)}\n\n"
            + (f"**Note:** {plural(low, 'product needs', 'products need')} restocking (at or below the reorder level)." if low
               else "All counted products are above their reorder level."))


def expiry_answer(look: Lookup, status: str, how_many: bool) -> str:
    d = look("get_expiry_report", {"status": status, "limit": 30})
    items, s = d["items"], d["summary_all_products"]
    no_date = s["no_expiry"]["units"] + d["units_without_batch"]
    unknown = ("\n\n**Please note:** some stock has no expiry date recorded, so it cannot be checked. "
               "You can add its batch and expiry date from Edit product." if no_date else "")
    if status == "no_expiry":
        prods = d.get("products_without_expiry") or []
        if not prods:
            return "Every product in stock has an expiry date recorded."
        rows = [[p["product"], qty_text(p["units_without_batch"] + p["units_in_batches_without_date"], p.get("unit")),
                 qty_text(p["stock_on_hand"], p.get("unit"))] for p in prods[:MAX_ROWS]]
        return (f"{plural(len(prods), 'product has', 'products have')} stock with no expiry date recorded.\n\n"
                f"{table(['Product', 'Without expiry date', 'Total stock'], rows, len(prods) - MAX_ROWS)}\n\n"
                "**What this means:** these units are not treated as expired, but GROZIA cannot warn you before they expire. "
                "Add their batch and expiry date from Edit product.")
    titles = {"expired": ("with expired stock", "have passed their expiry date"), "expiring_today": ("expiring today", "expire today"),
              "next_7_days": ("expiring in the next 7 days", "expire within the next 7 days"),
              "next_30_days": ("expiring in the next 30 days", "expire within the next 30 days"),
              "this_month": ("expiring this month", f"expire by {nice_date(d.get('period_end'))}")}
    name, verb = titles[status]
    products = d["products"]
    if not items:
        good = {"expired": "Good news: no products have passed their expiry date.",
                "expiring_today": "No products expire today."}.get(status, f"No products are {name}.")
        return good + unknown
    rows = [[i["product"], i["batch_number"], nice_date(i["expires_on"]), days_text(i["days_to_expiry"]), qty_text(i["remaining_quantity"], i.get("unit"))]
            for i in items[:MAX_ROWS]]
    per_product: dict[str, list] = {}  # quantity per product, in its own unit
    for i in items:
        per_product.setdefault(i["product"], [0, i.get("unit")])[0] += i["remaining_quantity"]
    head = (f"Products with stock that {verb}: "
            + ", ".join(f"**{n}** ({qty_text(q, u)})" for n, (q, u) in per_product.items()) + "." if how_many
            else f"Your store has {plural(len(products), 'product')} {name}: {', '.join(products)}.")
    meaning = {"expired": "These units have passed their expiry date. Please check them and remove them from sale according to "
                          "your store's procedure, then record the write-off as an adjustment in Record stock.",
               "expiring_today": "These must be sold or removed today."}.get(
        status, "Sell these batches first, or plan a discount before they expire.")
    return (f"{head}\n\n{table(['Product', 'Batch', 'Expiry date', 'When', 'Quantity left'], rows, len(items) - MAX_ROWS)}\n\n"
            f"**What this means:** {meaning}{unknown}")


def product_batches(look: Lookup, product: str, focus: str) -> str:
    d = look("get_expiry_report", {"status": "all", "product": product, "limit": 30})
    if "next_expiry_by_product" not in d:
        hint = f" Did you mean {', '.join(d['did_you_mean'])}?" if d.get("did_you_mean") else ""
        return f"I couldn't find a product called “{product}”.{hint}"
    parts = []
    for n in d["next_expiry_by_product"]:
        mine = [i for i in d["items"] if i["product"] == n["product"]]
        stock = n["stock_on_hand"]
        unit = n.get("unit")
        if not mine:
            parts.append(f"**{n['product']}** has no batches recorded, so no expiry date is known. "
                         + (f"It has {qty_text(stock, unit)} on hand." if stock else "It has no stock on hand.")
                         + " You can add the batch and expiry date from Edit product.")
            continue
        rows = [[i["batch_number"], nice_date(i["expires_on"]), days_text(i["days_to_expiry"]) or "—", qty_text(i["remaining_quantity"], unit),
                 "Expired" if i["status"] == "expired" else i["status_label"]] for i in mine]
        first = mine[0]
        text = [f"**{n['product']}** has {plural(len(mine), 'batch', 'batches')} in stock ({qty_text(sum(i['remaining_quantity'] for i in mine), unit)}).",
                table(["Batch", "Expiry date", "When", "Quantity left", "Status"], rows)]
        if focus == "expiry":
            text.insert(0, f"The next expiry date for **{n['product']}** is **{nice_date(n['next_expiry'])}**."
                        if n["next_expiry"] and n["expiry_status"] != "expired" else
                        f"All dated stock of **{n['product']}** has expired." if n["expiry_status"] == "expired" else
                        f"**{n['product']}** has no expiry date recorded on its batches.")
        if first["expires_on"]:
            text.append(f"**Sell first:** batch **{first['batch_number']}**, because it expires first ({nice_date(first['expires_on'])})."
                        if first["status"] != "expired" else
                        f"**Attention:** batch **{first['batch_number']}** has expired. Remove it from sale before selling other batches.")
        if n["units_without_batch"]:
            text.append(f"**Please note:** {qty_text(n['units_without_batch'], unit)} more on hand {'is' if n['units_without_batch'] == 1 else 'are'} "
                        "not in any batch, so their expiry date is unknown.")
        parts.append("\n\n".join(text))
    return "\n\n".join(parts)


def all_batches(look: Lookup, sell_first: bool) -> str:
    d = look("get_expiry_report", {"status": "all", "limit": 30})
    items = d["items"]
    if not items:
        return ("No batches with stock are recorded yet, so there are no batch expiry dates to compare. "
                "Add batches and expiry dates from Edit product.")
    if sell_first:
        first: dict[str, dict] = {}
        for i in items:  # items come first-to-expire first
            first.setdefault(i["product"], i)
        rows = [[p, i["batch_number"], nice_date(i["expires_on"]), qty_text(i["remaining_quantity"], i.get("unit"))] for p, i in list(first.items())[:MAX_ROWS]]
        return ("Sell the batch that expires first. For each product, that is:\n\n"
                f"{table(['Product', 'Sell this batch first', 'Expiry date', 'Quantity left'], rows, len(first) - MAX_ROWS)}\n\n"
                "**Good to know:** GROZIA already takes sold units from the earliest-expiring batch automatically.")
    rows = [[i["product"], i["batch_number"], nice_date(i["expires_on"]), qty_text(i["remaining_quantity"], i.get("unit"))] for i in items[:MAX_ROWS]]
    return (f"There are {plural(len(items), 'batch', 'batches')} with stock remaining.\n\n"
            f"{table(['Product', 'Batch', 'Expiry date', 'Quantity left'], rows, len(items) - MAX_ROWS)}")


def movements(look: Lookup, kind: str, p: dict, product: str | None) -> str:
    args = {"date_from": p["date_from"], "date_to": p["date_to"], "movement_type": kind, "limit": 20, **({"product": product} if product else {})}
    d = look("get_stock_movements", args)
    what = {"adjustment": "damaged, expired or adjusted stock", "received": "stock received"}[kind]
    if not d["items"]:
        return f"No {what} was recorded for {d['period']['label']}."
    rows = [[m["at"], m["product"], f"{m['change']:+d}", m["stock_after"], m["reason"] or "—"] for m in d["items"][:MAX_ROWS]]
    return (f"{plural(d['matching'], 'entry', 'entries')} of {what} for {d['period']['label']}:\n\n"
            f"{table(['When', 'Product', 'Change', 'Stock after', 'Reason'], rows, d['matching'] - MAX_ROWS)}")


def summary(look: Lookup) -> str:
    allp = look("search_products", {"limit": 1})
    total = allp["catalogue"]["products_on_sale"]
    low = look("search_products", {"stock": "low", "sort_by": "stock_low", "limit": 25})
    out = [i for i in low["items"] if i["stock_status"] == "out of stock"]
    low_only = [i for i in low["items"] if i["stock_status"] != "out of stock"]
    uncounted = look("search_products", {"stock": "not_counted", "limit": 25})
    expired = look("get_expiry_report", {"status": "expired", "limit": 30})
    soon = look("get_expiry_report", {"status": "next_7_days", "limit": 30})
    nodate = look("get_expiry_report", {"status": "no_expiry", "limit": 30})
    no_exp = nodate.get("products_without_expiry") or []
    lines = ["Here is your current inventory summary:", "",
             f"- Total products on sale: **{total}**",
             f"- Low-stock products: **{len(low_only)}**",
             f"- Out-of-stock products: **{len(out)}**",
             f"- Products with expired stock: **{len(expired['products'])}**",
             f"- Products expiring in the next 7 days: **{len(soon['products'])}**",
             f"- Products without expiry records: **{len(no_exp)}**"]
    if uncounted["matching"]:
        lines.append(f"- Products never counted: **{uncounted['matching']}**")
    todo = []
    if out:
        todo.append(f"Restock {', '.join(i['name'] for i in out)} (out of stock).")
    if expired["products"]:
        todo.append(f"Remove expired stock of {', '.join(expired['products'])} from sale.")
    if soon["products"]:
        todo.append(f"Sell soon or plan a discount: {', '.join(soon['products'])} (expiring within 7 days).")
    if low_only:
        todo.append(f"Reorder {', '.join(i['name'] for i in low_only[:5])} (low stock).")
    if no_exp:
        todo.append(f"Record expiry dates for {', '.join(x['product'] for x in no_exp[:5])}.")
    lines += ["", "**Needs attention:**" if todo else "**Everything looks fine:** no stock or expiry problems right now."]
    lines += [f"- {t}" for t in todo]
    return "\n".join(lines)


# ------------------------------------------------------------------ question -> answer

def has(q: str, *words: str) -> bool:
    return any(re.search(rf"\b{w}", q) for w in words)


def named_after(q: str) -> str | None:
    """'show me the batches of biscuit' -> 'biscuit' (for names the catalogue match did not find)."""
    m = re.search(r"\b(?:of|for)\s+(?:the\s+)?([a-z0-9][a-z0-9 \-]{1,40}?)\s*\??$", q)
    return m.group(1).strip() if m else None


def answer(db, acc, question: str, prior: list[dict], product_in, remembered) -> tuple[str, list[dict]] | None:
    """(answer, lookups used), or None when the question is not about stock, expiry or batches."""
    from app.services import assistant_builtin as Bu
    q = " ".join(question.lower().split())
    named = product_in(db, question)
    follow = bool(re.search(r"\b(it|its|it's|that|this one|them|those)\b", q))
    product = named or (remembered(db, question, prior) if follow else None)
    look = Lookup(db, acc)

    def run(fn, *args):
        try:
            return fn(look, *args), look.used
        except Denied:
            return PERMISSION, look.used
        except LookupError:
            return ("Sorry, I couldn't get that information right now. Please try again in a moment, or ask in a different way, "
                    "for example “Which products have low stock?”"), look.used

    batchy = has(q, "batch", "batches", "lot")
    expiry = has(q, "expir", "best before", "use by", "use-by", "out of date")
    if has(q, "inventory summary", "stock summary", "summary of (the |my |our )?(stock|inventory)", "inventory overview",
           "stock situation", "how is the stock", "inventory problems", "stock problems", "inventory status") \
            or (has(q, "attention", "problem", "issue") and has(q, "product", "stock", "inventory")):
        return run(summary)
    if batchy and has(q, "sell first", "first to sell", "sell next", "use first"):
        return run(product_batches, product, "batches") if product else run(all_batches, True)
    if (batchy or (expiry and has(q, "date of", "expiry date for", "expiry of", "when does", "when do", "next expiry"))) and (product or named_after(q)):
        target = product or named_after(q)
        return run(product_batches, target, "expiry" if expiry else "batches")
    if batchy:
        return run(all_batches, False)
    if expiry:
        how_many = has(q, "how many")
        if has(q, "no expiry", "without expiry", "without an expiry", "not recorded", "missing expiry", "no expiry date"):
            return run(expiry_answer, "no_expiry", how_many)
        if has(q, "today"):
            return run(expiry_answer, "expiring_today", how_many)
        if has(q, "30 days", "thirty days", "next month", "this month"):
            return run(expiry_answer, "next_30_days" if not has(q, "this month") else "this_month", how_many)
        if has(q, "7 days", "seven days", "this week", "next week", "soon", "upcoming", "coming"):
            return run(expiry_answer, "next_7_days", how_many)
        if has(q, "expired"):
            return run(expiry_answer, "expired", how_many)
        if product:
            return run(product_batches, product, "expiry")
        return run(expiry_answer, "next_7_days", how_many)
    if has(q, "damaged", "damage", "adjust", "written off", "write off", "write-off", "wastage", "wasted"):
        _, p = Bu.period(q, "this_month")
        return run(movements, "adjustment", p, product)
    if has(q, "stock received", "received", "deliveries", "delivery", "goods in"):
        _, p = Bu.period(q, "this_month")
        return run(movements, "received", p, product)
    if has(q, "out of stock", "sold out", "out-of-stock"):
        return run(out_of_stock)
    if has(q, "low stock", "low in stock", "low-stock", "running low", "below (the |their )?reorder", "lowest stock", "restock",
           "re-stock", "need stock", "need more stock", "reorder", "replenish"):
        return run(low_stock, has(q, "restock", "reorder", "replenish"))
    if has(q, "available stock", "current stock", "view stock", "view current stock", "show (me )?(the )?stock", "stock levels", "stock list",
           "how many products", "products do we have", "all products", "what stock") and not product:
        return run(current_stock)
    return None
