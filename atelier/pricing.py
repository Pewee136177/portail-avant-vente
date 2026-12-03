"""Chiffrage HT d’une prestation de déploiement. Aucune lecture de la base ici."""

from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")
ZERO = Decimal(0)
HUNDRED = Decimal(100)

ANSWER_FIELDS = (
    "units",
    "outsourced",
    "sites",
    "visits",
    "pilot",
    "hours",
    "supplies",
    "travel",
    "schedule",
    "acceptance",
)


def money(value):
    return str(Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP))


def scope_warnings(answers):
    warnings = []
    if answers.get("schedule") == "special":
        warnings.append(
            "Les horaires ou les accès sortent du tarif standard. Un avant-vente doit qualifier le besoin avant remise."
        )
    if answers.get("acceptance") == "unknown":
        warnings.append("La responsabilité de la recette reste à confirmer.")
    return warnings


def calculate(answers, tariff, rates):
    internal = {}
    components, sales, issues = [], [], []

    def component(label, qty, unit, cost_key, nature, trade=None):
        qty = Decimal(qty)
        if qty == 0:
            return
        total = Decimal(money(qty * Decimal(tariff[cost_key])))
        components.append(
            {
                "label": label,
                "qty": str(qty),
                "unit": unit,
                "unit_cost": tariff[cost_key],
                "amount": money(total),
                "nature": nature,
                "trade": trade,
            }
        )
        if nature == "interne":
            internal[trade] = internal.get(trade, ZERO) + total

    def sale(label, qty, unit, key):
        if Decimal(qty):
            sales.append(
                {
                    "label": label,
                    "qty": str(qty),
                    "unit": unit,
                    "price": tariff[key],
                    "amount": money(Decimal(qty) * Decimal(tariff[key])),
                }
            )

    n, outsourced = answers["units"], answers["outsourced"]
    component("Pose interne", n - outsourced, "éq.", "tech", "interne", tariff["tech_trade"])
    component("Pose sous-traitée", outsourced, "éq.", "partner", "sous-traitance")
    sale("Déploiement des équipements", n, "éq.", "sell_unit")
    hours = Decimal(answers["hours"])
    if answers["pilot"] == "internal":
        component("Pilotage interne", hours, "h", "pilot", "interne", tariff["pilot_trade"])
    elif answers["pilot"] == "partner":
        component("Pilotage sous-traité", hours, "h", "partner_pilot", "sous-traitance")
    if answers["pilot"] != "none":
        sale("Pilotage de l’intervention", hours, "h", "sell_pilot")
    if answers["supplies"] == "provider":
        component("Fournitures achetées", answers["sites"], "site", "supply", "achat")
        sale("Fournitures de pose", answers["sites"], "site", "sell_supply")
    if answers["travel"] == "extra":
        component("Déplacements", answers["visits"], "visite", "travel", "déplacement")
        sale("Déplacements sur site", answers["visits"], "visite", "sell_travel")
    fees = []
    fee_total = ZERO
    for trade, basis in sorted(internal.items()):
        rate = rates.get(trade)
        if basis == 0:
            fee = ZERO
        elif rate is None:
            issues.append(
                "Un taux métier applicable manque. Le référent catalogue doit compléter le barème."
            )
            fee = None
        else:
            t = Decimal(rate["percent"]) / HUNDRED
            fee = basis * t if rate["method"] == "add" else basis / (1 - t) - basis
            fee = Decimal(money(fee))
        fee_total += fee or ZERO
        fees.append(
            {
                "trade": tariff["trade_names"][trade],
                "basis": money(basis),
                "rate": rate,
                "amount": None if fee is None else money(fee),
            }
        )
    direct = sum((Decimal(x["amount"]) for x in components), ZERO)
    total = sum((Decimal(x["amount"]) for x in sales), ZERO)
    full_cost = direct + fee_total
    notes = [
        f"{n} équipement(s), {answers['sites']} site(s), {answers['visits']} visite(s).",
        "Fournitures à la charge du client."
        if answers["supplies"] == "client"
        else "Fournitures de pose comprises.",
        "Déplacements compris dans le forfait."
        if answers["travel"] == "included"
        else "Déplacements facturés séparément.",
        {
            "us": "Recette standard comprise dans la pose.",
            "client": "Recette assurée par le client.",
            "unknown": "Recette à préciser.",
        }[answers["acceptance"]],
    ]
    if answers["pilot"] == "none":
        notes.append("Pilotage assuré par le client.")
    return {
        "schema": 1,
        "engine": "0.1.0",
        "service": tariff["name"],
        "reference": tariff["code"],
        "tariff_id": tariff["id"],
        "tariff_date": tariff["since"],
        "tariff_source": tariff["source"],
        "currency": "EUR",
        "sales": sales,
        "components": components,
        "fees": fees,
        "notes": notes,
        "direct": money(direct),
        "basis": money(sum(internal.values(), ZERO)),
        "fee_total": None if issues else money(fee_total),
        "cost": None if issues else money(full_cost),
        "price": money(total),
        "margin": None if issues else money(total - full_cost),
        "warnings": list(dict.fromkeys(scope_warnings(answers) + issues)),
        "demo": tariff["source"].startswith("Démonstration")
        or any(r and r["source"].startswith("Démonstration") for r in rates.values()),
    }
