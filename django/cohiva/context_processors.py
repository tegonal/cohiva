from django.conf import settings

from cohiva.version import git_commit, git_tag


def baseconfig(request):
    return {
        "COHIVA_VERSION": settings.COHIVA_VERSION,
        "COHIVA_GIT_TAG": git_tag,
        "COHIVA_GIT_COMMIT": git_commit,
        "COHIVA_GENO_ID": settings.GENO_ID,
        "COHIVA_BASE_URL": settings.BASE_URL,
        "COHIVA_DEBUG": settings.DEBUG,
        "COHIVA_OIDC_ENABLED": getattr(settings, "OIDC_ENABLED", False),
        "COHIVA_LOCAL_LOGIN_ENABLED": getattr(settings, "LOCAL_LOGIN_ENABLED", True),
        "COHIVA_OIDC_LOGIN_BUTTON_TEXT": getattr(
            settings, "OIDC_LOGIN_BUTTON_TEXT", "Login with Single-Sign-On"
        ),
    }
