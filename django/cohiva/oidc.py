"""OpenID Connect (OIDC) authentication backend for Cohiva."""

from __future__ import annotations

import logging
from typing import Any

from django.conf import settings
from django.contrib.auth.models import Group
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponseRedirect
from django.urls import reverse
from mozilla_django_oidc.auth import OIDCAuthenticationBackend

logger = logging.getLogger(__name__)


def oidc_admin_login_redirect(request: HttpRequest) -> HttpResponseRedirect:
    """Redirect admin login directly to OIDC when local login is disabled.

    Anonymous users are redirected to the OIDC login flow (preserving the
    ``next`` parameter). Already-authenticated users are *not* sent back to
    the identity provider: re-authentication cannot grant missing permissions,
    and bouncing them to the IdP (whose still-valid session would immediately
    re-authenticate them) causes an infinite redirect loop for users without
    admin access. Instead:

    - staff users go to their ``next`` target (or LOGIN_REDIRECT_URL),
    - non-staff users get a 403 page explaining they lack access.
    """
    from urllib.parse import urlencode

    from django.http import HttpResponse
    from django.utils.html import escape
    from django.utils.http import url_has_allowed_host_and_scheme

    next_url = request.GET.get("next")

    if request.user.is_authenticated:
        if request.user.is_staff:
            if next_url and url_has_allowed_host_and_scheme(
                next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return HttpResponseRedirect(next_url)
            return HttpResponseRedirect(settings.LOGIN_REDIRECT_URL or "/admin/")

        # Authenticated but without admin permission: don't send back to the
        # IdP and don't send to the admin index (which would bounce here
        # again) - that would loop. Explain the situation instead.
        from django.middleware.csrf import get_token

        logout_url = reverse("oidc_logout")
        username = escape(request.user.get_username())
        csrf_token = get_token(request)

        return HttpResponse(
            status=403,
            content=(
                "<html><body style='font-family:sans-serif;margin:4rem auto;max-width:40rem'>"
                "<h1>403 &ndash; Forbidden</h1>"
                "<p>You are logged in as <strong>"
                f"{username}</strong>, but this account "
                "does not have permission to access the admin area.</p>"
                "<p>Please ask an administrator to grant you access.</p>"
                "<hr>"
                "<form method='post' action='"
                f"{logout_url}'>"
                f"<input type='hidden' name='csrfmiddlewaretoken' value='{csrf_token}'>"
                "<button type='submit'>Log out</button>"
                "</form>"
                "</body></html>"
            ).encode(),
            content_type="text/html",
        )

    target = reverse("oidc_authentication_init")
    if next_url:
        target = f"{target}?{urlencode({'next': next_url})}"
    return HttpResponseRedirect(target)


def op_logout_url(request: HttpRequest) -> str:
    """Build the OP end-session URL for RP-initiated logout.

    Referenced via OIDC_OP_LOGOUT_URL_METHOD and called by
    mozilla_django_oidc's OIDCLogoutView (mounted at /oidc/logout/) before the
    local Django session is destroyed.

    If the user logged in via OIDC (an id_token is present in the session) and
    OIDC_OP_LOGOUT_ENDPOINT is configured, the returned URL terminates the
    session at the identity provider as well (Authentik then redirects back to
    post_logout_redirect_uri). Otherwise (local login, no endpoint configured)
    falls back to the regular post-logout redirect.
    """
    from urllib.parse import urlencode

    id_token = request.session.get("oidc_id_token")
    logout_endpoint = getattr(settings, "OIDC_OP_LOGOUT_ENDPOINT", "")
    if not id_token or not logout_endpoint:
        return getattr(settings, "LOGOUT_REDIRECT_URL", "/")

    params = {
        "id_token_hint": id_token,
        "post_logout_redirect_uri": settings.BASE_URL + "/admin/",
    }
    return f"{logout_endpoint}?{urlencode(params)}"


class CohivaOIDCAuthenticationBackend(OIDCAuthenticationBackend):
    """OIDC authentication backend with group and staff/superuser synchronization."""

    def verify_claims(self, claims: dict[str, Any]) -> bool:
        """Verify that required identity claims are present."""
        return bool(claims.get("email") or claims.get("preferred_username"))

    def filter_users_by_claims(self, claims: dict[str, Any]) -> QuerySet:
        """Look up existing users by preferred_username first, then email."""
        username = (claims.get("preferred_username") or "").strip()
        if username:
            users = self.UserModel.objects.filter(username__iexact=username)
            if users.exists():
                return users

        email = (claims.get("email") or "").strip()
        if email:
            return self.UserModel.objects.filter(email__iexact=email)

        return self.UserModel.objects.none()

    def create_user(self, claims: dict[str, Any]) -> Any:
        """Create a new Django user from OIDC claims."""
        email = (claims.get("email") or "").strip()
        username = (claims.get("preferred_username") or "").strip()
        if not username:
            username = email or self.get_username(claims)

        user = self.UserModel(username=username, email=email)
        user.set_unusable_password()
        self._apply_claims(user, claims)
        logger.info("Created OIDC user '%s'", user.username)
        return user

    def update_user(self, user: Any, claims: dict[str, Any]) -> Any:
        """Update an existing Django user and synchronize groups from OIDC claims."""
        email = (claims.get("email") or "").strip()
        if email:
            user.email = email
        self._apply_claims(user, claims)
        return user

    def _apply_claims(self, user: Any, claims: dict[str, Any]) -> None:
        """Apply profile attributes, role flags, and group memberships to a user."""
        given_name = claims.get("given_name")
        if given_name is not None:
            user.first_name = str(given_name)[:150]

        family_name = claims.get("family_name")
        if family_name is not None:
            user.last_name = str(family_name)[:150]

        claim_groups = self._extract_groups(claims)
        claim_group_set = set(claim_groups)

        superuser_groups = getattr(settings, "OIDC_SUPERUSER_GROUPS", [])
        if superuser_groups:
            user.is_superuser = bool(claim_group_set & set(superuser_groups))

        staff_groups = getattr(settings, "OIDC_STAFF_GROUPS", [])
        if staff_groups is None:
            user.is_staff = True
        elif staff_groups:
            user.is_staff = bool(user.is_superuser or (claim_group_set & set(staff_groups)))
        elif user.is_superuser:
            user.is_staff = True

        user.save()

        if getattr(settings, "OIDC_SYNC_GROUPS", True):
            self._sync_groups(user, claim_groups)

    @staticmethod
    def _extract_groups(claims: dict[str, Any]) -> list[str]:
        """Extract group names from the configured OIDC groups claim."""
        claim_name = getattr(settings, "OIDC_GROUPS_CLAIM", "groups")
        raw_groups = claims.get(claim_name, [])
        if isinstance(raw_groups, str):
            raw_groups = [raw_groups]
        if not isinstance(raw_groups, (list, tuple, set)):
            return []
        return [str(g).strip() for g in raw_groups if str(g).strip()]

    @staticmethod
    def _sync_groups(user: Any, claim_groups: list[str]) -> None:
        """Synchronize Django auth.Group memberships for the user."""
        create_groups = getattr(settings, "OIDC_CREATE_GROUPS", True)
        mirror_groups = getattr(settings, "OIDC_MIRROR_GROUPS", True)
        mirror_except = set(getattr(settings, "OIDC_MIRROR_GROUPS_EXCEPT", []))

        target_groups: list[Group] = []
        for group_name in dict.fromkeys(claim_groups):
            if create_groups:
                group, _ = Group.objects.get_or_create(name=group_name)
                target_groups.append(group)
            else:
                group = Group.objects.filter(name=group_name).first()
                if group is not None:
                    target_groups.append(group)

        if mirror_groups:
            preserved = list(user.groups.filter(name__in=mirror_except)) if mirror_except else []
            combined = {g.pk: g for g in [*preserved, *target_groups]}
            user.groups.set(combined.values())
        elif target_groups:
            user.groups.add(*target_groups)
