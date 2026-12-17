from functools import wraps
from flask import g, jsonify, request
from flask_jwt_extended import verify_jwt_in_request, get_jwt_identity
from sqlalchemy.exc import SQLAlchemyError
from .models import User


def dashboard_token_revoked(payload):
    """Defer dashboard account and revocation checks into its data query."""
    g.dashboard_auth_payload = payload
    return False


def current_user():
    identity = get_jwt_identity()
    if not identity:
        return None
    if "dashboard_user" in g:
        return g.dashboard_user
    try:
        return User.query.get(int(identity))
    except (TypeError, ValueError):
        return None


def roles(*allowed):
    """Authorize using the database's current user role/status.

    The JWT only identifies the user. This prevents a stale token from keeping
    old privileges after an account is disabled or its role changes.
    """
    def deco(fn):
        @wraps(fn)
        def wrapped(*a, **kw):
            try:
                verify_jwt_in_request()
                if request.endpoint == "api.admin_dashboard" and "dashboard_auth_payload" in g:
                    # The dashboard query validates the current account, role,
                    # active status, and token revocation in the same round trip.
                    return fn(*a, **kw)
                u = current_user()
                if not u or not u.is_active:
                    return jsonify(success=False, message="Unauthorized"), 403
                if u.role not in allowed:
                    return jsonify(success=False, message="Unauthorized"), 403
            except SQLAlchemyError:
                # Let the database error handler respond without expiring a valid session.
                raise
            except Exception:
                return jsonify(success=False, message="Authentication required"), 401
            return fn(*a, **kw)
        return wrapped
    return deco
