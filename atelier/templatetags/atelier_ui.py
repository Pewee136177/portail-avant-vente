from django import template
from ..documents import eur

register = template.Library()
register.filter("euro", eur)
