from functools import wraps
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.contrib.auth.decorators import login_required
from django.utils.cache import add_never_cache_headers
from .models import Case, User, Support


class PrivatePages:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        add_never_cache_headers(response)
        response["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; font-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'self'"
        )
        return response


def guard(check):
    def decorate(fn):
        @login_required
        @wraps(fn)
        def wrapper(request, *args, **kwargs):
            if not check(request.user):
                raise PermissionDenied
            return fn(request, *args, **kwargs)

        return wrapper

    return decorate


def visible_cases(user):
    if user.is_portal_admin or not user.team_id:
        return Case.objects.none()
    base = Case.objects.filter(team_id=user.team_id)
    if user.role in (User.Role.MANAGER, User.Role.DIRECTOR):
        return base
    if user.role == User.Role.SALES:
        return base.filter(owner=user)
    if user.role == User.Role.ENGINEER:
        return base.filter(
            Q(requests__assignee=user) | Q(requests__state=Support.State.QUEUED)
        ).distinct()
    return base.none()


def sales(user):
    return not user.is_portal_admin and user.role == User.Role.SALES and user.team_id is not None


def manager(user):
    return not user.is_portal_admin and user.role == User.Role.MANAGER


def assigned(user, case):
    return (
        user.role == User.Role.ENGINEER
        and not user.is_portal_admin
        and case.requests.filter(assignee=user).exclude(state=Support.State.DONE).exists()
    )


def can_edit(user, case):
    return case.outcome == Case.Outcome.OPEN and (
        user.pk == case.owner_id or manager(user) or assigned(user, case)
    )


def can_issue(user, case):
    return case.outcome == Case.Outcome.OPEN and (user.pk == case.owner_id or manager(user))
