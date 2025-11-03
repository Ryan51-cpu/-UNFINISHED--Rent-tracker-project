# decorators.py
from functools import wraps
from django.shortcuts import redirect
from django.http import HttpResponseForbidden

def org_role_required(min_role='input'):
    """Decorator: min_role can be 'input', 'admin', 'owner'"""
    roles = ['input', 'admin', 'owner']

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            try:
                org_user = request.user.orguser
            except:
                return HttpResponseForbidden("You are not part of an organization.")
            if roles.index(org_user.role) < roles.index(min_role):
                return HttpResponseForbidden("You do not have permission.")
            return view_func(request, *args, **kwargs)
        return _wrapped
    return decorator
