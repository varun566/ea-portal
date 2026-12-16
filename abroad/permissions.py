"""Roles and the one place that decides which applications a user may see."""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q

from .models import Application

STUDENT = "Student"
ADVISOR = "Advisor"
EA_ADMIN = "EA Admin"
RISK_OFFICER = "Risk Officer"
ROLES = (STUDENT, ADVISOR, EA_ADMIN, RISK_OFFICER)


def user_roles(user):
    """Role names for a user, cached on the instance to avoid repeat queries."""
    if not user.is_authenticated or not user.is_active:
        return frozenset()
    if not hasattr(user, "_ea_roles"):
        user._ea_roles = frozenset(
            user.groups.filter(name__in=ROLES).values_list("name", flat=True)
        )
    return user._ea_roles


def has_role(user, *roles):
    return not user_roles(user).isdisjoint(roles)


def visible_applications(user):
    """Own applications, assigned advisees, or everything, depending on role."""
    if has_role(user, EA_ADMIN, RISK_OFFICER):
        return Application.objects.all()
    allowed = Q(pk__in=[])  # matches nothing
    if has_role(user, STUDENT):
        allowed |= Q(student=user)
    if has_role(user, ADVISOR):
        allowed |= Q(advisor=user)
    return Application.objects.filter(allowed)


def is_owner(user, application):
    return has_role(user, STUDENT) and application.student_id == user.pk


def can_view_ledger(user, application):
    """Advisors see their advisees' applications but not their finances."""
    return has_role(user, EA_ADMIN, RISK_OFFICER) or is_owner(user, application)


def can_view_certificate(user, application):
    """Policy documents are personal, so advisors only see whether one is on file."""
    return has_role(user, EA_ADMIN, RISK_OFFICER) or is_owner(user, application)


def role_context(request):
    """Template context processor, used to show each role its own navigation."""
    user = getattr(request, "user", None)
    if user is None:
        return {}
    return {
        "is_student": has_role(user, STUDENT),
        "is_advisor": has_role(user, ADVISOR),
        "is_ea_admin": has_role(user, EA_ADMIN),
        "is_risk_officer": has_role(user, RISK_OFFICER),
    }


def role_required(*roles):
    """View decorator: sign-in first, then 403 unless the user has one of the roles."""

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            if not has_role(request.user, *roles):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
