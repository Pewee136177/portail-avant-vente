from django import template
from django.templatetags.static import static
from django.utils.html import format_html

from ..documents import eur

register = template.Library()
register.filter("euro", eur)


@register.simple_tag
def icon(name):
    return format_html(
        '<svg class="icon" aria-hidden="true" focusable="false"><use href="{}#{}"></use></svg>',
        static("atelier/icons/atelier.svg"),
        name,
    )


@register.filter
def duree_av(minutes):
    if minutes is None:
        return "À estimer"
    hours, remainder = divmod(minutes, 60)
    if hours and remainder:
        return f"{hours} h {remainder:02d}"
    return f"{hours} h" if hours or not remainder else f"{remainder} min"
