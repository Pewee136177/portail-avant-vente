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
