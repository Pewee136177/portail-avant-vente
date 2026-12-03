from decimal import Decimal
from django.utils import timezone
from django.core.exceptions import ValidationError
from .models import Tariff, FeeRate, Event
from .pricing import ANSWER_FIELDS, calculate, scope_warnings


def log(user, label, case=None):
    Event.objects.create(actor=user, label=label, case=case)


def published(service, day=None):
    return (
        Tariff.objects.select_related("tech_trade", "pilot_trade")
        .filter(service=service, since__lte=day or timezone.localdate())
        .order_by("-since", "-id")
        .first()
    )


def inputs(cleaned):
    values = {}
    for key in ANSWER_FIELDS:
        value = cleaned[key]
        if isinstance(value, Decimal):
            value = str(value)
        values[key] = None if value == "" else value
    return values


def price(service, day, answers):
    t = published(service, day)
    if not t:
        raise ValidationError("Aucun tarif publié pour cette prestation à cette date.")
    keys = (
        "tech",
        "partner",
        "pilot",
        "partner_pilot",
        "supply",
        "travel",
        "sell_unit",
        "sell_pilot",
        "sell_supply",
        "sell_travel",
    )
    values = {k: str(getattr(t, k)) for k in keys}
    trade_names = {
        str(t.tech_trade_id): t.tech_trade.name,
        str(t.pilot_trade_id): t.pilot_trade.name,
    }
    values.update(
        id=t.id,
        since=t.since.isoformat(),
        source=t.source,
        name=service.name,
        code=service.code,
        tech_trade=str(t.tech_trade_id),
        pilot_trade=str(t.pilot_trade_id),
        trade_names=trade_names,
    )
    rates = {}
    for key in trade_names:
        rate = (
            FeeRate.objects.filter(trade_id=key, since__lte=day).order_by("-since", "-id").first()
        )
        if rate:
            rates[key] = {
                "id": rate.pk,
                "percent": str(rate.percent),
                "method": rate.method,
                "since": rate.since.isoformat(),
                "source": rate.source,
            }
    return calculate(answers, values, rates)


def draft_snapshot(service, day, answers, missing, allow_unpriced):
    if not missing:
        try:
            return price(service, day, answers)
        except ValidationError as error:
            if not allow_unpriced:
                raise
            points = list(error.messages)
    else:
        points = [f"{label} · à confirmer" for label in missing]
    return {
        "status": "incomplete",
        "service": service.name,
        "reference": service.code,
        "price": None,
        "warnings": points + scope_warnings(answers),
    }
