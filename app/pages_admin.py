"""Admin pages for the boss (engAI v0.1): Quotes, Materials, Team, Rates & rules. System is the health page.

Every number comes from what the app already stores: the latest finished run's run_summary.json per job (the
engine's numbers, as the Dashboard reads them), the users table, the audit and hoarding/rules.json. Nothing is
worked out again here except sums and counts."""
import time
from decimal import Decimal

from fastapi import Request
from fastapi.responses import HTMLResponse

from app import engine, pages_dash, pages_jobs, storage, users, views

MATERIAL_COLS = [("Sheets", "sheets_to_send"), ("Tops", "tops"), ("Uprights", "uprights_to_send"), ("Anti-tampers", "anti_tampers_to_send"),
                 ("Weights", "total_weights_to_send"), ("White tape rolls", "white_tape_rolls"), ("Black tape rolls", "black_tape_rolls")]
RATE_EXTRAS = [("min_lm", "Minimum lineal metres", "lm"), ("extra_doors_during", "Extra double doors, during install", "$"),
               ("extra_doors_after", "Extra double doors, after install", "$"), ("passage_set", "Passage set", "$"),
               ("modification_min", "Post-install modification, minimum", "$"), ("modification_hourly", "Modification, per hour", "$"),
               ("cancel_after_2pm", "Cancellation after 2 pm", "$"), ("cancel_after_5pm", "Cancellation after 5 pm or dispatched", "$"),
               ("months_on_site", "Months on site included", ""), ("valid_days", "Quote valid for", "days")]


def _done(settings):
    return [r for r in pages_jobs.all_entries(settings) if r["summary"] and r["finished_at"]]


def _day(t):
    return time.strftime("%d %b %Y", time.localtime(t)) if t else "—"


def _value(v, unit):
    if unit == "$":
        return views.money(v)
    return f"{v} {unit}".strip()


def _raw_rules():
    """rules.json with each value's source and provisional flag (engine.RULES keeps only the values)."""
    import json, pathlib
    return json.loads((pathlib.Path(engine.__file__).resolve().parent.parent / "hoarding" / "rules.json").read_text(encoding="utf-8"))


def _rule_rows(rules):
    """Every scalar rule as {section, name, value, source, provisional}; lists and tables are shown elsewhere."""
    rows = []
    for section, entries in rules.items():
        if section.startswith("_") or section == "rate_card" or not isinstance(entries, dict):
            continue
        for name, e in entries.items():
            if not isinstance(e, dict) or "value" not in e or isinstance(e["value"], (list, dict)):
                continue
            rows.append({"section": section.replace("_", " ").capitalize(), "name": name.replace("_", " "), "value": e["value"],
                         "source": e.get("source", ""), "provisional": bool(e.get("provisional"))})
    return rows


def add_routes(app, page, settings):
    @app.get("/quotes", response_class=HTMLResponse)
    def quotes(request: Request):
        rows = [r for r in _done(settings) if isinstance(r["summary"].get("quote_ex_gst"), (int, float))]
        ex = pages_dash.total(rows, "quote_ex_gst")
        gst = Decimal(str(engine.RULES["rate_card"]["gst"]))
        sites = {}
        for r in rows:
            s = sites.setdefault(r["site"] or "Other", {"n": 0, "lm": Decimal(0), "ex": Decimal(0)})
            s["n"] += 1
            s["lm"] += Decimal(str(r["summary"].get("run_m", 0)))
            s["ex"] += Decimal(str(r["summary"]["quote_ex_gst"]))
        by_site = [{"site": k, "n": v["n"], "lm": pages_dash.plain(v["lm"]), "ex": views.money(v["ex"])}
                   for k, v in sorted(sites.items(), key=lambda kv: -kv[1]["ex"])]
        jobs = [{"title": r["title"], "url": r["url"], "site": r["site"], "run": r["run"], "quote": r["quote"], "when": _day(r["finished_at"]),
                 "by": r["created_by"]} for r in sorted(rows, key=lambda r: -r["finished_at"])]
        return page(request, "quotes.html", tab="quotes", n=len(rows), ex=views.money(ex), inc=views.money(ex * (1 + gst)),
                    avg=views.money(ex / len(rows)) if rows else "—", by_site=by_site, jobs=jobs)

    @app.get("/materials", response_class=HTMLResponse)
    def materials(request: Request):
        rows = sorted(_done(settings), key=lambda r: -r["finished_at"])
        totals = [(label, pages_dash.plain(pages_dash.total(rows, key))) for label, key in MATERIAL_COLS]
        jobs = [{"title": r["title"], "url": r["url"], "site": r["site"], "when": _day(r["finished_at"]),
                 "cells": [views.num(r["summary"].get(key)) for _, key in MATERIAL_COLS]} for r in rows]
        return page(request, "materials.html", tab="materials", totals=totals, cols=[c for c, _ in MATERIAL_COLS], jobs=jobs)

    @app.get("/team", response_class=HTMLResponse)
    def team(request: Request):
        audit = storage.activity(settings, limit=5000)
        made = {}
        for who in storage.creators(settings).values():
            made[who] = made.get(who, 0) + 1
        people = []
        for u in users.all_users(settings):
            mine = [a for a in audit if a["user"] == u.name]
            people.append({"name": u.name, "role": u.role, "jobs": made.get(u.name, 0),
                           "runs": sum(1 for a in mine if a["action"] == "run.finished"),
                           "fixes": sum(1 for a in mine if a["action"] == "job.corrected"),
                           "logins": sum(1 for a in mine if a["action"] == "login"),
                           "last": views.when(mine[0]["at"]) if mine else "never"})
        return page(request, "team.html", tab="team", people=people)

    @app.get("/rates", response_class=HTMLResponse)
    def rates(request: Request):
        rules = _raw_rules()
        rc = rules["rate_card"]
        kiosk = rc["kiosk"]["value"]
        bands = [{"label": kiosk["label"], "rate": views.money(kiosk["rate"]), "note": f"min {kiosk['min_lm']} lm"}]
        bands += [{"label": b["label"], "rate": views.money(b["rate"]) if b.get("rate") is not None else "POA", "note": ""} for b in rc["bands"]["value"]]
        extras = [{"label": label, "value": _value(rc[key]["value"], unit), "provisional": rc[key].get("provisional")}
                  for key, label, unit in RATE_EXTRAS if key in rc]
        matrix = rules["counterweights"]["matrix"]["value"]
        rule_rows = _rule_rows(rules)
        return page(request, "rates.html", tab="rates", card=rc["name"]["value"], card_source=rc["name"].get("source", ""),
                    gst=f"{Decimal(str(rc['gst']['value'])) * 100:.0f}%", bands=bands, extras=extras, matrix=matrix,
                    rules=rule_rows, n_provisional=sum(1 for r in rule_rows if r["provisional"]))
