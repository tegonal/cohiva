"""
Django default base settings for Cohiva.

To change settings, overwrite them in settings.py or settings_production.py

NOTE: Settings are cascaded in the following order (settings in the later files override/extend
      settings in the earlier files):

  1. settings_defaults.py (default base settings)
  2. settings.py (custom base settings)
  3. settings_production_defaults.py (default production settings)
  4. settings_production.py (custom production settings)
"""

import datetime
import hashlib
import hmac
import locale
from pathlib import Path
from urllib.parse import quote

from django.contrib import admin
from django.templatetags.static import static
from django.utils.translation import gettext_lazy as _

import cohiva.base_config as cbc
from cohiva.version import __version__ as COHIVA_VERSION  # noqa: F401
from finance.accounting import AccountKey, AccountRole

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent
BASE_URL = "https://test." + cbc.DOMAIN
PORTAL_SECONDARY_HOST = "test-secondary-portal." + cbc.DOMAIN
PORTAL_SECONDARY_NAME = "Siedlung"
PORTAL_SECONDARY_SIGNATURE = "Siedlung Musterweg"
PORTAL_SECONDARY_EMAIL_SENDER = f'"{PORTAL_SECONDARY_NAME}-Portal" <noreply@{cbc.DOMAIN}>'
SECRET_KEY = cbc.SITE_SECRET

PORTAL_BACKGROUND = None
PORTAL_BANNED_USERS = []

DEBUG = True
DEMO = False

ADMINS = cbc.ADMINS
MANAGERS = cbc.ADMINS
TEST_MAIL_RECIPIENT = ADMINS[0][1]

SERVER_EMAIL = "info@" + cbc.DOMAIN
DEFAULT_FROM_EMAIL = SERVER_EMAIL
EMAIL_SUBJECT_PREFIX = f"[Cohiva {cbc.SITE_NICKNAME}] "

# Hosts/domain names that are valid for this site; required if DEBUG is False
# See https://docs.djangoproject.com/en/1.4/ref/settings/#allowed-hosts
ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "[::1]",
    "test." + cbc.DOMAIN,
    "test." + cbc.PROD_HOSTNAME + "." + cbc.DOMAIN,
    PORTAL_SECONDARY_HOST,
]
if hasattr(cbc, "DOCKER_IP"):
    ALLOWED_HOSTS.append(cbc.DOCKER_IP)
# Developer hosts for debugging
INTERNAL_IPS = ("localhost", "127.0.0.1")

## CORS for OAuth and API (https://pypi.org/project/django-cors-headers/)
CORS_ALLOWED_ORIGINS = [
    "https://chat." + cbc.DOMAIN,
    "https://app." + cbc.DOMAIN,
    "https://app-test." + cbc.DOMAIN,
    "https://chat." + cbc.PROD_HOSTNAME + "." + cbc.DOMAIN,
    "https://app." + cbc.PROD_HOSTNAME + "." + cbc.DOMAIN,
    "https://app-test." + cbc.PROD_HOSTNAME + "." + cbc.DOMAIN,
    "http://localhost:9000",
    "http://127.0.0.1:9000",
    "http://localhost:9001",
    "http://127.0.0.1:9001",
    "http://localhost:4000",
    "http://127.0.0.1:4000",
]
CORS_ALLOW_CREDENTIALS = True

## OAuth
OAUTH2_PROVIDER = {
    #   # parses OAuth2 data from application/json requests
    #  #'OAUTH2_BACKEND_CLASS': 'oauth2_provider.oauth2_backends.JSONOAuthLibCore',
    #  'OAUTH2_BACKEND_CLASS': 'oauth2_provider.oauth2_backends.OAuthLibCore',
    "SCOPES": {
        "read": "Leserecht",
        "write": "Schreibrecht",
        "chat": "Anmeldedaten für " + cbc.SITE_NICKNAME + "-Chat",
        "username": "Benutzername",
        "email": "Email Adresse",
        "realname": "Vorname und Nachname",
    },
    "REQUEST_APPROVAL_PROMPT": "auto",  ## auto / force
    "PKCE_REQUIRED": False,  ## Rocket.Chat does not support PKCE
}
OAUTH2_PROVIDER_APPLICATION_MODEL = "oauth2_provider.Application"
OAUTH2_PROVIDER_ACCESS_TOKEN_MODEL = "oauth2_provider.AccessToken"
OAUTH2_PROVIDER_REFRESH_TOKEN_MODEL = "oauth2_provider.RefreshToken"
OAUTH2_PROVIDER_ID_TOKEN_MODEL = "oauth2_provider.IDToken"

## Enable OIDC
OAUTH2_PROVIDER["OIDC_ENABLED"] = True
with open(str(BASE_DIR / "cohiva/oauth2/oidc.key")) as keyfile:
    OAUTH2_PROVIDER["OIDC_RSA_PRIVATE_KEY"] = keyfile.read()
OAUTH2_PROVIDER["SCOPES"].update(
    {
        "profile": "Profildaten wie Name, Vorname, etc.",
        "openid": "OpenID Connect scope",
    }
)
OAUTH2_PROVIDER["OAUTH2_VALIDATOR_CLASS"] = "cohiva.oauth_validators.CohivaOAuth2Validator"

if "portal" in cbc.FEATURES:
    ## SAML 2.0
    import saml2
    import saml2.saml

    SAML_IDP_DJANGO_USERNAME_FIELD = "email"
    SAML_AUTHN_SIGN_ALG = saml2.xmldsig.SIG_RSA_SHA256
    SAML_AUTHN_DIGEST_ALG = saml2.xmldsig.DIGEST_SHA256
    SAML_ENCRYPT_AUTHN_RESPONSE = True
    SAML_IDP_CONFIG = {
        "xmlsec_binary": "/usr/bin/xmlsec1",
        "entityid": "%s/idp/metadata/" % BASE_URL,
        "description": cbc.SITE_NICKNAME + " Portal",
        # this block states what services we provide
        "service": {
            "idp": {
                "name": cbc.SITE_NICKNAME + " Portal",
                "endpoints": {
                    "single_sign_on_service": [
                        ("%s/idp/sso/post/" % BASE_URL, saml2.BINDING_HTTP_POST),
                        ("%s/idp/sso/redirect/" % BASE_URL, saml2.BINDING_HTTP_REDIRECT),
                    ],
                    "single_logout_service": [
                        ("%s/idp/slo/post/" % BASE_URL, saml2.BINDING_HTTP_POST),
                        ("%s/idp/slo/redirect/" % BASE_URL, saml2.BINDING_HTTP_REDIRECT),
                    ],
                },
                "name_id_format": [
                    saml2.saml.NAMEID_FORMAT_EMAILADDRESS,
                    saml2.saml.NAMEID_FORMAT_UNSPECIFIED,
                ],
                "sign_response": True,
                "sign_assertion": True,
                "want_authn_requests_signed": False,
            },
        },
        # set to 1 to output debugging information
        "debug": 1,
        # Signing
        "key_file": str(BASE_DIR / "cohiva/saml2/private.key"),  # private part (expects str)
        "cert_file": str(BASE_DIR / "cohiva/saml2/public.pem"),  # public part (expects str)
        # Encryption
        "encryption_keypairs": [
            {
                "key_file": str(
                    BASE_DIR / "cohiva/saml2/private.key"
                ),  # private part (expects str)
                "cert_file": str(
                    BASE_DIR / "cohiva/saml2/public.pem"
                ),  # public part (expects str)
            }
        ],
        "valid_for": 365 * 24,
        # own metadata settings
        "contact_person": [
            {
                "given_name": "Admin",
                "sur_name": "Team",
                "company": cbc.SITE_NAME,
                "email_address": "support@" + cbc.DOMAIN,
                "contact_type": "technical",
            },
            #'contact_type': 'administrative'},
        ],
        # you can set multilanguage information here
        "organization": {
            "name": [(cbc.SITE_NAME, "de"), (cbc.SITE_NAME, "en")],
            "display_name": [(cbc.SITE_NICKNAME, "de"), (cbc.SITE_NICKNAME, "en")],
            "url": [("https://www." + cbc.DOMAIN, "de"), ("https://www." + cbc.DOMAIN, "en")],
        },
    }

## External OIDC authentication (e.g., Authentik, Keycloak)
LOCAL_LOGIN_ENABLED = getattr(cbc, "LOCAL_LOGIN_ENABLED", True)
OIDC_ENABLED = getattr(cbc, "OIDC_ENABLED", False)
OIDC_RP_CLIENT_ID = ""
OIDC_RP_CLIENT_SECRET = ""
OIDC_RP_SIGN_ALGO = "RS256"
OIDC_RP_SCOPES = "openid email profile"
OIDC_OP_AUTHORIZATION_ENDPOINT = ""
OIDC_OP_TOKEN_ENDPOINT = ""
OIDC_OP_USER_ENDPOINT = ""
OIDC_OP_JWKS_ENDPOINT = ""
OIDC_OP_LOGOUT_ENDPOINT = ""
OIDC_STORE_ACCESS_TOKEN = False
OIDC_STORE_ID_TOKEN = False
OIDC_GROUPS_CLAIM = "groups"
OIDC_SYNC_GROUPS = True
OIDC_CREATE_GROUPS = True
OIDC_MIRROR_GROUPS = True
OIDC_MIRROR_GROUPS_EXCEPT = []
OIDC_STAFF_GROUPS = []
OIDC_SUPERUSER_GROUPS = []
OIDC_LOGIN_BUTTON_TEXT = "Login with Single-Sign-On"

if OIDC_ENABLED:
    ## RP-initiated logout: keep the id_token in the session so it can be sent
    ## as id_token_hint to the OP's end-session endpoint, and register the URL
    ## builder used by mozilla_django_oidc's OIDCLogoutView (mounted at
    ## /oidc/logout/). cohiva.oidc.op_logout_url falls back to
    ## LOGOUT_REDIRECT_URL when OIDC_OP_LOGOUT_ENDPOINT is not set or the user
    ## did not log in via OIDC.
    OIDC_STORE_ID_TOKEN = True
    OIDC_OP_LOGOUT_URL_METHOD = "cohiva.oidc.op_logout_url"

AUTHENTICATION_BACKENDS = ()
if LOCAL_LOGIN_ENABLED or not OIDC_ENABLED:
    AUTHENTICATION_BACKENDS += ("django.contrib.auth.backends.ModelBackend",)  ## Django default
if OIDC_ENABLED:
    AUTHENTICATION_BACKENDS += ("cohiva.oidc.CohivaOIDCAuthenticationBackend",)
if "portal" in cbc.FEATURES:
    AUTHENTICATION_BACKENDS += (
        "oauth2_provider.backends.OAuth2Backend",
    )  ## For Oauth2 token authentification

## Application definition

INSTALLED_APPS = (
    ## Geno must be before admin so we can extend templates
    "geno",
    "finance",
    ## Unfold
    "cohiva.apps.CohivaUnfoldConfig",  # before django.contrib.admin
    "unfold.contrib.filters",  # optional, if special filters are needed
    "unfold.contrib.forms",  # optional, if special form elements are needed
    "unfold.contrib.inlines",  # optional, if special inlines are needed
    # "unfold.contrib.import_export",  # optional, if django-import-export package is used
    # "unfold.contrib.guardian",  # optional, if django-guardian package is used
    # "unfold.contrib.simple_history",  # optional, if django-simple-history package is used
    # "unfold.contrib.location_field",  # optional, if django-location-field package is used
    # "unfold.contrib.constance",  # optional, if django-constance package is used
    ## Django and third party apps
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.sites",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "crispy_forms",  # For Unfold forms
    "email_obfuscator",
    "django_altcha",
    "django_tables2",
    "select2",
    "datetimewidget",
    "easy_thumbnails",
    "cohiva.apps.CohivaFilerConfig",
    "auditlog",
    "mozilla_django_oidc",
)
if "api" in cbc.FEATURES:
    INSTALLED_APPS += (
        # For API
        "rest_framework",
        "rest_framework.authtoken",
        "dj_rest_auth",
        #'rest_framework_jwt',
    )

if "website" in cbc.FEATURES:
    INSTALLED_APPS += ("website",)

if "portal" in cbc.FEATURES:
    INSTALLED_APPS += (
        "portal",
        # For oauth
        "oauth2_provider",
        "corsheaders",
        # For SAML 2.0
        "djangosaml2idp",
    )

if "cms" in cbc.FEATURES:
    INSTALLED_APPS += (
        ## For wagtail
        "wagtail.contrib.forms",
        "wagtail.contrib.redirects",
        "wagtail.embeds",
        "wagtail.sites",
        "wagtail.users",
        "wagtail.snippets",
        "wagtail.documents",
        "wagtail.images",
        "wagtail.search",
        "wagtail.admin",
        "wagtail",
        "modelcluster",
        "taggit",
        "wagtailmenus",
    )

if "reservation" in cbc.FEATURES:
    INSTALLED_APPS += ("reservation",)

if "credit_accounting" in cbc.FEATURES:
    INSTALLED_APPS += ("credit_accounting",)

if "report" in cbc.FEATURES:
    INSTALLED_APPS += ("report",)

if "importer" in cbc.FEATURES:
    INSTALLED_APPS += ("importer",)

MIDDLEWARE = ()
if "portal" in cbc.FEATURES:
    MIDDLEWARE += (
        "corsheaders.middleware.CorsMiddleware",  ## CORS for Oauth and API
        ## Restrict access or redirect for secondary portal
        "portal.middleware.SecondaryPortalMiddleware",
        "oauth2_provider.middleware.OAuth2TokenMiddleware",  ## For Oauth2 token authentication
    )
MIDDLEWARE += ("django.middleware.security.SecurityMiddleware",)
if getattr(cbc, "USE_WHITENOISE", False):
    MIDDLEWARE += ("whitenoise.middleware.WhiteNoiseMiddleware",)
MIDDLEWARE += (
    "django.contrib.sessions.middleware.SessionMiddleware",
    # LocaleMiddleware MUST be after SessionMiddleware (needs session data for language preferences)
    # and BEFORE CommonMiddleware (needs to process language before URL resolution)
    "django.middleware.locale.LocaleMiddleware",
    #'portal.views.debug_middleware',
    # SessionExpiryMiddleware should run early to set session timeouts before request processing
    "geno.middleware.SessionExpiryMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # AuditlogMiddleware must be after AuthenticationMiddleware to capture the actor/user
    "auditlog.middleware.AuditlogMiddleware",
    # LoginRedirectMiddleware MUST be after AuthenticationMiddleware because it processes
    # the 302 redirect responses generated by authentication checks and routes them to
    # the appropriate login page (/admin/login/ vs /portal/login/)
    "geno.middleware.LoginRedirectMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    ## For django-datetime-widget
    "django.middleware.locale.LocaleMiddleware",
)

if "cms" in cbc.FEATURES:
    MIDDLEWARE += ("wagtail.contrib.redirects.middleware.RedirectMiddleware",)

# TEST_RUNNER = 'django.test.runner.DiscoverRunner'

ROOT_URLCONF = "cohiva.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "cohiva/templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "cohiva.context_processors.baseconfig",
                "geno.context_processors.featurelist",
            ],
            "libraries": {
                "cohiva_admin": "cohiva.templatetags.admin",
            },
        },
    },
]
if "cms" in cbc.FEATURES:
    TEMPLATES[0]["OPTIONS"]["context_processors"] += [
        "wagtailmenus.context_processors.wagtailmenus",
    ]


# Python dotted path to the WSGI application used by Django's runserver.
WSGI_APPLICATION = "cohiva.wsgi.application"

# Database

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": cbc.DB_PREFIX + "_django_test",
        "USER": cbc.DB_PREFIX,
        "PASSWORD": cbc.DB_PASSWORD,
        "HOST": cbc.DB_HOSTNAME,  # Set to empty string for localhost.
        "PORT": "",  # Set to empty string for default.
        "OPTIONS": {
            ## ALLOW_INVALID_DATES --> workaround datetime format problem with piecash
            "sql_mode": "traditional,ALLOW_INVALID_DATES",
            "charset": "utf8mb4",
            "collation": "utf8mb4_unicode_ci",  # Force consistent collation for MariaDB
        },
    }
}
# https://docs.djangoproject.com/en/5.2/releases/3.2/#customizing-type-of-auto-created-primary-keys
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

# Password validation
# https://docs.djangoproject.com/en/4.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# Internationalization
# https://docs.djangoproject.com/en/4.2/topics/i18n/

# Language code for this installation. All choices can be found here:
# http://www.i18nguy.com/unicode/language-identifiers.html
LANGUAGE_CODE = "de-ch"

# Available languages for the site
LANGUAGES = [
    ("de", "Deutsch"),
]

# Local time zone for this installation. Choices can be found here:
# http://en.wikipedia.org/wiki/List_of_tz_zones_by_name
# although not all choices may be available on all operating systems.
# In a Windows environment this must be set to your system time zone.
TIME_ZONE = "Europe/Zurich"

# If you set this to False, Django will make some optimizations so as not
# to load the internationalization machinery.
USE_I18N = True

# If you set this to False, Django will not use timezone-aware datetimes.
USE_TZ = True

locale.setlocale(locale.LC_ALL, ("de_CH", "UTF-8"))

# Path to custom format modules for localized date/time formats
# See cohiva/formats/de/formats.py for Swiss German formats
FORMAT_MODULE_PATH = "cohiva.formats"

# Locale paths for custom translation files
LOCALE_PATHS = [
    BASE_DIR / "locale",
]

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/1.10/howto/static-files/

# Absolute path to the directory static files should be collected to.
# Don't put anything in this directory yourself; store your static files
# in apps' "static/" subdirectories and in STATICFILES_DIRS.
# Example: "/home/media/media.lawrence.com/static/"
STATIC_ROOT = cbc.INSTALL_DIR + "/django-production/static"

STATIC_URL = "/static/"

## Cache Buster for development: appends file modification time to static URLs
## This ensures CSS/JS changes are immediately reflected without manual cache clearing
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "cohiva.storage.CacheBustingStaticFilesStorage",
        # BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage",
    },
}

# Additional locations of static files
STATICFILES_DIRS = (BASE_DIR / "cohiva/static",)

## List of finder classes that know how to find static files in
## various locations.
# STATICFILES_FINDERS = (
#    # Default
#    'django.contrib.staticfiles.finders.FileSystemFinder',
#    'django.contrib.staticfiles.finders.AppDirectoriesFinder',
##    'django.contrib.staticfiles.finders.DefaultStorageFinder',
#    # For django-scheduler / bower
#    'djangobower.finders.BowerFinder',
# )

# Absolute filesystem path to the directory that will hold user-uploaded files.
# Example: "/home/media/media.lawrence.com/media/"
MEDIA_ROOT = cbc.INSTALL_DIR + "/django-test/media"
SMEDIA_ROOT = cbc.INSTALL_DIR + "/django-test/smedia"

# URL that handles the media served from MEDIA_ROOT. Make sure to use a
# trailing slash.
# Examples: "http://media.lawrence.com/media/", "http://example.com/media/"
MEDIA_URL = "/media/"

# A sample logging configuration. The only tangible logging
# performed by this configuration is to send an email to
# the site admins on every HTTP 500 error when DEBUG=False.
# See http://docs.djangoproject.com/en/dev/topics/logging for
# more details on how to customize your logging configuration.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": (
                "%(asctime)s %(levelname)-8s [%(module)s/%(funcName)s:%(lineno)d] %(message)s"
            )
        },
        "simple": {"format": "%(asctime)s %(levelname)-8s %(message)s"},
    },
    "filters": {"require_debug_false": {"()": "django.utils.log.RequireDebugFalse"}},
    "handlers": {
        "mail_admins": {
            "level": "ERROR",
            "filters": ["require_debug_false"],
            "class": "django.utils.log.AdminEmailHandler",
        },
        "mail_admins_debug": {
            "level": "WARNING",
            #'filters': ['require_debug_false'],
            "class": "django.utils.log.AdminEmailHandler",
        },
        "access_intern": {
            "level": "DEBUG",
            "class": "logging.FileHandler",
            "filename": cbc.INSTALL_DIR + "/django-test/log/access_intern.log",
            "formatter": "verbose",
        },
        "access_portal": {
            "level": "DEBUG",
            "class": "logging.FileHandler",
            "filename": cbc.INSTALL_DIR + "/django-test/log/access_portal.log",
            "formatter": "verbose",
        },
        "geno": {
            "level": "DEBUG",
            "class": "logging.FileHandler",
            "filename": cbc.INSTALL_DIR + "/django-test/log/geno.log",
            "formatter": "verbose",
        },
        "reservation": {
            "level": "DEBUG",
            "class": "logging.FileHandler",
            "filename": cbc.INSTALL_DIR + "/django-test/log/reservation.log",
            "formatter": "verbose",
        },
        "credit_accounting": {
            "level": "DEBUG",
            "class": "logging.FileHandler",
            "filename": cbc.INSTALL_DIR + "/django-test/log/credit_accounting.log",
            "formatter": "verbose",
        },
        "finance_accounting": {
            "level": "DEBUG",
            "class": "logging.FileHandler",
            "filename": cbc.INSTALL_DIR + "/django-test/log/finance_accounting.log",
            "formatter": "verbose",
        },
        "importer": {
            "level": "DEBUG",
            "class": "logging.FileHandler",
            "filename": cbc.INSTALL_DIR + "/django-test/log/importer.log",
            "formatter": "verbose",
        },
    },
    "loggers": {
        "django.request": {
            "handlers": ["mail_admins"],
            "level": "ERROR",
            "propagate": True,
        },
        "access_intern": {
            "level": "DEBUG",
            "handlers": ["access_intern"],
            "propagate": True,
        },
        "access_portal": {
            "level": "DEBUG",
            "handlers": ["access_portal"],
            "propagate": True,
        },
        "geno": {
            "level": "DEBUG",
            "handlers": ["geno"],
            "propagate": True,
        },
        "reservation": {
            "level": "DEBUG",
            "handlers": ["reservation"],
            "propagate": True,
        },
        "credit_accounting": {
            "level": "DEBUG",
            "handlers": ["credit_accounting", "mail_admins_debug"],
            "propagate": True,
        },
        "finance_accounting": {
            "level": "DEBUG",
            "handlers": ["finance_accounting", "mail_admins_debug"],
            "propagate": True,
        },
        "importer": {
            "level": "DEBUG",
            "handlers": ["importer"],
            "propagate": True,
        },
    },
}

## API
REST_FRAMEWORK = {
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 200,
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
        "rest_framework.permissions.IsAdminUser",
        "rest_framework.permissions.DjangoModelPermissions",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "oauth2_provider.contrib.rest_framework.OAuth2Authentication",
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
}

## Sites
SITE_ID = 1

## django-filer - https://django-filer.readthedocs.io/en/latest/settings.html
FILER_ENABLE_PERMISSIONS = True
FILER_IS_PUBLIC_DEFAULT = False
## Use upstream Apache to serve private files with X-Sendfile
## (instead of the default filer.server.backends.default.DefaultServer backend)
# FILER_SERVERS = {
#    "private": {
#        "main": {
#            "ENGINE": "filer.server.backends.xsendfile.ApacheXSendfileServer",
#        },
#        "thumbnails": {
#            "ENGINE": "filer.server.backends.xsendfile.ApacheXSendfileServer",
#        },
#    },
# }

## Celery with redis
CELERY_BROKER_URL = "redis://localhost:6379/0"
# CELERY_RESULT_BACKEND = 'redis://localhost:6379/0'
# CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = {
#   'global_keyprefix': 'cohiva_'
# }

## Use redis as default cache
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": "redis://localhost:6379/2",
    }
}

## Cohiva specific config
COHIVA_FEATURES = cbc.FEATURES
COHIVA_SITE_NICKNAME = cbc.SITE_NICKNAME
COHIVA_APP_EMAIL_SENDER = f'"{cbc.SITE_NICKNAME}-App" <noreply@{cbc.DOMAIN}>'

## Own config (GENO)
GENO_ID = cbc.SITE_NICKNAME
GENO_FILENAME_STR = GENO_ID
GENO_NAME = cbc.SITE_NAME
GENO_DEFAULT_EMAIL = "info@" + cbc.DOMAIN
GENO_DEFAULT_BCC_EMAIL = None  # GENO_DEFAULT_EMAIL will be used if set to None. Set it to "" if the default BCC address should be empty.
GENO_WEBSITE = "www." + cbc.DOMAIN
GENO_FORMAL = False
GENO_CARDDAV_URI = None
GENO_CARDDAV_USER = None
GENO_CARDDAV_PASS = None

GENO_ORG_INFO = {
    "name": cbc.ORG_NAME,
    "street": f"{cbc.ORG_ADDRESS_STREET_NAME} {cbc.ORG_ADDRESS_HOUSE_NUMBER}",
    "city": f"{cbc.ORG_ADDRESS_CITY_ZIPCODE} {cbc.ORG_ADDRESS_CITY_NAME}",
    "country": cbc.ORG_ADDRESS_COUNTRY,
    "email": "info@" + cbc.DOMAIN,
    "website": "www." + cbc.DOMAIN,
}

GENO_QRBILL_CREDITOR = {
    "name": cbc.ORG_NAME,
    "street": cbc.ORG_ADDRESS_STREET_NAME,
    "house_num": cbc.ORG_ADDRESS_HOUSE_NUMBER,
    "pcode": cbc.ORG_ADDRESS_CITY_ZIPCODE,
    "city": cbc.ORG_ADDRESS_CITY_NAME,
    "country": cbc.ORG_ADDRESS_COUNTRY,
}

FINANCIAL_ACCOUNTING_DEFAULT_BACKEND = "dummy"
FINANCIAL_ACCOUNTING_BACKENDS = {
    "gnucash": {
        "BACKEND": "finance.accounting.GnucashBook",
        "OPTIONS": {
            "DB_SECRET": (
                f"mysql://{cbc.DB_PREFIX}:{quote(cbc.DB_PASSWORD)}@{cbc.DB_HOSTNAME}/"
                f"{cbc.DB_PREFIX}_gnucash_test?charset=utf8"
            ),
            "READONLY": False,
            "IGNORE_SQLALCHEMY_WARNINGS": True,
        },
    },
    "cashctrl": {
        "BACKEND": "finance.accounting.CashctrlBook",
        "OPTIONS": {
            "API_HOST": "cashctrl.com",
            "API_TOKEN": f"{cbc.CASHCTRL_API_TOKEN}",
            "TENANT": f"{cbc.CASHCTRL_TENANT}",
            "CUSTOM_FIELD_MAPPINGS": {
                "createdByCohiva": f"{cbc.CASHCTRL_CUSTOM_FIELD_CREATED_BY_COHIVA}",
            },
        },
    },
    "dummy": {
        "BACKEND": "finance.accounting.DummyBook",
        "OPTIONS": {
            # Save transactions in RAM? (until the server is restarted)
            "SAVE_TRANSACTIONS": False,
        },
    },
}

FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT = False
FINANCIAL_ACCOUNTS = {
    AccountKey.DEFAULT_DEBTOR: {
        "role": AccountRole.QR_DEBTOR,
        "name": "Bankkonto QR-Einzahlungen",
        "iban": None,  ## QR-IBAN
        "account_iban": None,
        "account_code": "1020.1",  ## Account number in financial accounting (e.g. GnuCash)
    },
    AccountKey.DEFAULT_DEBTOR_MANUAL: {
        "role": AccountRole.QR_DEBTOR,
        "name": "Bankkonto manuelle Einzahlungen",
        "iban": None,
        "account_iban": None,
        "account_code": "1010.1",
    },
    AccountKey.SHARES_DEBTOR_MANUAL: {
        "role": AccountRole.QR_DEBTOR,
        "name": "Bankkonto manuelle Einzahlungen Beteiligungen",
        "iban": None,
        "account_iban": None,
        "account_code": "1020.2",
    },
    AccountKey.DEFAULT_RECEIVABLES: {
        "name": "Debitoren",
        "account_code": "1102",
    },
    AccountKey.NK_RECEIVABLES: {
        "name": "Forderungen Nebenkosten",
        "account_code": "1104",
    },
    AccountKey.CASH: {
        "name": "Kassa",
        "account_code": "1000",
    },
    AccountKey.RENT_BUSINESS: {
        "name": "Mietertrag Gewerbe",
        "account_code": "3001",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.RENT_PARKING: {
        "name": "Mietertrag Parkplätze",
        "account_code": "3002",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.RENT_OTHER: {
        "name": "Mietertrag andere (Gemeinschaft/Diverses)",
        "account_code": "3003",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.NK: {
        "name": "Nebenkosten-Akonto",
        "account_code": "2301",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.NK_FLAT: {
        "name": "Nebenkosten-Pauschale",
        "account_code": "2301",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.STROM: {
        "name": "Strompauschalen -> NK-Pauschalzahlungen",
        "account_code": "2302",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.RENT_REDUCTION: {
        "name": "Mietzinsausfälle",
        "account_code": "3015",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.RENT_RESERVATION: {
        "name": "Mietzinsvorbehalt",
        "account_code": "3016",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.MIETDEPOT: {
        "name": "Mietdepots",
        "account_code": "241.0",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.SCHLUESSELDEPOT: {
        "name": "Schlüsseldepots",
        "account_code": "241.1",
    },
    AccountKey.KIOSK: {
        "name": "Diverse Einnahmen, Twint GS etc.",
        "account_code": "3500",
    },
    AccountKey.SPENDE: {
        "name": "Ertrag Spenden",
        "account_code": "3620",
    },
    AccountKey.OTHER: {
        "name": "Übriger Ertrag",
        "account_code": "3690",
    },
    AccountKey.MEMBER_FEE: {
        "name": "Mitgliederbeiträge",
        "account_code": "3610",
    },
    AccountKey.MEMBER_FEE_ONETIME: {
        "name": "Beitrittsgebühren",
        "account_code": "3600",
    },
    AccountKey.SHARES_MEMBERS: {
        "name": "Genossenschaftsanteile Mitglieder",
        "account_code": "2800",
    },
    AccountKey.SHARES_LOAN_NOINTEREST: {
        "name": "Darlehen unverzinst",
        "account_code": "2401",
    },
    AccountKey.SHARES_LOAN_INTEREST: {
        "name": "Darlehen verzinst",
        "account_code": "2402",
    },
    AccountKey.SHARES_DEPOSIT: {
        "name": "Depositenkasse",
        "account_code": "2110",
    },
    AccountKey.SHARES_CLEARING: {
        ## Hilfskonto für Beteiligungs-Rechnungen, die erst bei Zahlung auf das definitive
        ## Konto gebucht werden.
        "name": "Hilfskonto Mitgliedschaft/Beteiligungen",
        "account_code": "9250",
    },
    AccountKey.SHARES_INTEREST: {
        "name": "Verbindlichkeiten aus Finanzierung",
        "account_code": "2070",
    },
    AccountKey.SHARES_INTEREST_TAX: {
        "name": "Verbindlichkeiten aus Verrechnungssteuer",
        "account_code": "2010",
    },
    AccountKey.INTEREST_LOAN: {
        "name": "Zinsaufwand Darlehen",
        "account_code": "6920",
    },
    AccountKey.INTEREST_DEPOSIT: {
        "name": "Zinsaufwand Depositenkasse",
        "account_code": "6940",
    },
    AccountKey.NK_VIRTUAL_1: {
        "role": AccountRole.NK_VIRTUAL,
        "virtual_id": -1,
        "name": "Gästezimmer",
        "account_code": "6700",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.NK_VIRTUAL_2: {
        "role": AccountRole.NK_VIRTUAL,
        "virtual_id": -2,
        "name": "Sitzungszimmer",
        "account_code": "6720",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.NK_VIRTUAL_3: {
        "role": AccountRole.NK_VIRTUAL,
        "virtual_id": -3,
        "name": "Geschäftsstelle",
        "account_code": "6500",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.NK_VIRTUAL_4: {
        "role": AccountRole.NK_VIRTUAL,
        "virtual_id": -4,
        "name": "Holliger",
        "account_code": "4581",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.NK_VIRTUAL_5: {
        "role": AccountRole.NK_VIRTUAL,
        "virtual_id": -5,
        "name": "Allgemein",
        "account_code": "4581",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
    AccountKey.NK_VIRTUAL_6: {
        "role": AccountRole.NK_VIRTUAL,
        "virtual_id": -6,
        "name": "Leerstand",
        "account_code": "4582",
        "building_based": FINANCIAL_ACCOUNTS_BUILDING_BASED_DEFAULT,
    },
}

FINANCIAL_ACCOUNTING_OLD_ACCOUNT_MAPPING = {
    ## Mapping of old account codes to new account codes for migration/re-creation of old transactions
    # "1020.1": "1021",
    # "246": "9999",
    # "3500": 1021,
}

## Additional email senders for email sending forms (list of "Name <email>" strings).
GENO_EXTRA_EMAIL_SENDER_CHOICES = ()

GENO_CHECK_MAILINGLISTS = {
    ## List of email addresses that should be ignored in the mailinglists sync check
    "ignore_emails": [],
}

## List of Address.street strings that should have the apartment number added
GENO_ADDRESSES_WITH_APARTMENT_NUMBER = []

GENO_TRANSACTION_MEMBERFEE_STARTYEAR = 2022

# Don't create letters for members or shares before those dates
GENO_MEMBER_LETTER_CUTOFF_DATE = datetime.date(2020, 1, 1)
GENO_SHARE_LETTER_CUTOFF_DATE = datetime.date(2018, 7, 1)

# When creating statements, treat persons differently if they own only up to this
# number of shares (and they have no loans etc).
# GENO_SMALL_NUMBER_OF_SHARES_CUTOFF = 5

GENO_MEMBER_FLAGS = {
    1: "Wohnen",
    2: "Gewerbe/Arbeiten",
    3: "Mitarbeit/Ideen umsetzen",
    4: "Projekt unterstützen",
    5: "Dranbleiben",
}

RESERVATION_BLOCKER_RULES = [
    #    {'object': "Dachküche",
    #     'contact': {'organization': cbc.site_name, 'name': ""}
    #     'rule': {'type': 'weekly',        # weekly
    #              'weekdays': [1,4],       # 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
    #              'time_start': '17:00',   # HH:MM
    #              'time_end': '23:59',     # HH:MM
    #              'summary': 'Keine Reservation möglich',
    #             }
    #    },
]

if "portal" in cbc.FEATURES:
    LOGIN_URL = "/portal/login/"
else:
    LOGIN_URL = "/admin/login/"
    LOGIN_REDIRECT_URL = "/admin/"
    LOGOUT_REDIRECT_URL = "/admin/"

## Alow import of data
ALLOW_IMPORT = True
## Where to load test data from
TEST_DATA = {
    "db": cbc.DB_PREFIX + "_django",
    "media": cbc.INSTALL_DIR + "/django-production/media",
}
## Session timeout etc. --> use stricter settings for more sensitive content
## using e.g. request.session.set_expiry(GENO_ADMIN_SESSION_AGE)
SESSION_EXPIRE_AT_BROWSER_CLOSE = False  # True
SESSION_COOKIE_AGE = 14 * 24 * 60 * 60  ## 14 days in seconds
SESSION_COOKIE_SECURE = True
# SESSION_COOKIE_SAMESITE = None
## CSRF cookies
CSRF_COOKIE_SECURE = True
# CSRF_COOKIE_SAMESITE = None
CSRF_TRUSTED_ORIGINS = [
    "https://" + cbc.PROD_HOSTNAME + "." + cbc.DOMAIN,
    "https://test." + cbc.DOMAIN,
    "https://test." + cbc.PROD_HOSTNAME + "." + cbc.DOMAIN,
    "http://localhost:9000",
    "http://127.0.0.1:9000",
    "http://localhost:9001",
    "http://127.0.0.1:9001",
]

## GnuCash interface

## CreateSend API
CREATESEND_API_KEY = None
CREATESEND_LIST_ID_NEWSLETTER = None

MAILMAN_API = {
    "url": "http://localhost:8001/3.1",
    "user": "restadmin",
    "password": None,
    "lists_domain": "lists." + cbc.DOMAIN,
}

ROCKETCHAT_API = {
    "default": {"user": "cohiva.app", "pass": None, "url": "https://chat." + cbc.DOMAIN},
}
ROCKETCHAT_WEBHOOK_TOKEN = None
ROCKETCHAT_WEBHOOK_AUTORESPONDER = {
    #'autorespond_example': {
    #   'text': (
    #       "Dies ist ein Admin-Konto. Nachrichten an dieses Konto werden in der Regel "
    #       "nicht gelesen. Bitte kontaktiere eine «richtige» Person.")
    # },
}

## API for reports
COHIVA_REPORT_API_TOKEN = None
COHIVA_REPORT_EMAIL = GENO_DEFAULT_EMAIL

# With the following options you can change the default configuration of the Django admin UI:
#
# A) Completely overwrite admin class attributes: fields, fieldsets, readonly_fields,
#    search_fields, autocomplete_fields, list_display, or list_filter.
# COHIVA_ADMIN_FIELDS = {
#     "geno.admin": {
#         "RentalUnitAdmin.fields": [
#             "name",
#             ("label", "label_short"),
#             ("rental_type", "rooms", "min_occupancy"),
#             ("building", "floor"),
#             ("area", "area_balcony", "area_add"),
#             ("height", "volume"),
#             ("rent_netto", "nk", "nk_electricity", "rent_total"),
#             "rent_year", # activate rent per year filed
#             ("share", "depot"),
#             "note",
#             "svg_polygon",
#             "description",
#             "status",
#             "adit_serial",
#             "active",
#             "comment",
#             "ts_created",
#             "ts_modified",
#             "links",
#             "backlinks",
#         ],
#     },
# }
#
# B) Hide single model fields in the admin UI.
# COHIVA_HIDE_ADMIN_FIELDS = {
#    "geno.admin": {
#        "AddressAdmin": ["telephoneOffice2"],
#        "MemberAdmin": ["flag_03", "flag_04", "flag_05"],
#    }
# }

## Share settings
SHARE_PLOT = True

WAGTAIL_SITE_NAME = cbc.SITE_NICKNAME + " Portal"
WAGTAILADMIN_BASE_URL = BASE_URL
WAGTAIL_FRONTEND_LOGIN_URL = LOGIN_URL
WAGTAILDOCS_EXTENSIONS = ["csv", "docx", "key", "odt", "pdf", "pptx", "rtf", "txt", "xlsx", "zip"]
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10_000

# For django-altcha CAPTCHA fields (https://github.com/aboutcode-org/django-altcha#usage)
# By default we derive the key from SITE_SECRET, you can override it in settings.py if you
# want to specify an independent secret.
ALTCHA_HMAC_KEY = hmac.new(
    key=SECRET_KEY.encode("utf-8"),
    msg=b"django-altcha-key-v1",  # Fixed context string for domain separation
    digestmod=hashlib.sha256,
).hexdigest()
ALTCHA_INCLUDE_TRANSLATIONS = True

## Silence warning about MySQL constraints
SILENCED_SYSTEM_CHECKS = [
    "models.W036",
]

COHIVA_ADMIN_NAVIGATION = [
    {
        "name": _("Stammdaten"),
        "items": [
            {
                "type": "model",
                "value": "geno.Address",
                "name": _("Adressen/Personen"),
                "icon": "contact_page",
            },
            {"type": "model", "value": "geno.Child", "icon": "child_care"},
            {"type": "model", "value": "geno.Tenant", "icon": "account_circle"},
            {
                "type": "subgroup",
                "name": _("Erweitert"),
                "icon": "manufacturing",
                "items": [
                    {"type": "model", "value": "geno.GenericAttribute"},
                    {"type": "model", "value": "geno.BankAccount"},
                    {"type": "view", "value": "geno:check-mailinglists"},
                    {"type": "view", "value": "geno:export_carddav"},
                    {"type": "model", "value": "portal.TenantAdmin"},
                    {"type": "model", "value": "geno.Building"},
                ],
            },
            {
                "type": "subgroup",
                "name": _("Erweiterte Konfiguration"),
                "icon": "construction",
                "items": [],
            },
        ],
    },
    {
        "name": _("Mitglieder"),
        "items": [
            {
                "type": "view",
                "value": "geno:member_overview",
                "permission": "geno.canview_member_overview",
                "icon": "show_chart",
            },
            {
                "type": "tabgroup",
                "items": [
                    {"type": "model", "value": "geno.Member", "icon": "person_check"},
                    {"type": "model", "value": "geno.MemberAttribute", "icon": "user_attributes"},
                ],
            },
            {
                "type": "tabgroup",
                "name": "Dokumente erzeugen",
                "items": [
                    {
                        "type": "view",
                        "name": "Bestätigung Neubeitritte",
                        "value": "geno:member-confirmation-letter",
                        "icon": "print",
                    },
                    {"type": "view", "name": "Zusatzbrief", "value": "geno:member-finance-letter"},
                ],
            },
            {
                "type": "subgroup",
                "name": _("Erweitert"),
                "icon": "manufacturing",
                "items": [
                    {"type": "model", "value": "geno.MemberAttributeType"},
                ],
            },
        ],
    },
    {
        "name": _("Vermietung"),
        "items": [
            {"type": "model", "value": "geno.TenantsView", "icon": "list"},
            {"type": "model", "value": "geno.RentalUnit", "icon": "house"},
            {"type": "model", "value": "geno.Contract", "icon": "contract"},
            {
                "type": "tabgroup",
                "name": "Dokumente erzeugen",
                "items": [
                    {
                        "type": "view",
                        "value": "geno:contract-check-forms",
                        "icon": "print",
                    },
                ],
            },
            {
                "type": "model",
                "value": "reservation.Report",
                "icon": "home_repair_service",
                "name": "Reparaturmeldungen",
            },
            {
                "type": "tabgroup",
                "name": "Nebenkostenabrechnung",
                "items": [
                    {"type": "model", "value": "report.Report", "icon": "water_heater"},
                    {"type": "model", "value": "report.ReportInputData"},
                    {"type": "model", "value": "report.ReportOutput"},
                ],
            },
            {
                "type": "subgroup",
                "name": _("Erweitert"),
                "icon": "manufacturing",
                "items": [
                    {"type": "model", "value": "reservation.ReportCategory"},
                    {"type": "model", "value": "reservation.ReportType"},
                    {"type": "model", "value": "reservation.ReportPicture"},
                    {"type": "model", "value": "reservation.ReportLogEntry"},
                    {"type": "model", "value": "report.ReportType"},
                    {"type": "model", "value": "report.ReportInputField"},
                ],
            },
        ],
    },
    {
        "name": _("Gemeinschaft"),
        "items": [
            {"type": "model", "value": "reservation.Reservation", "icon": "calendar_clock"},
            {
                "type": "tabgroup",
                "items": [
                    {"type": "model", "value": "geno.Registration", "icon": "how_to_reg"},
                    {"type": "model", "value": "geno.RegistrationEvent"},
                    {"type": "model", "value": "geno.RegistrationSlot"},
                ],
            },
            {
                "type": "tabgroup",
                "items": [
                    {"type": "model", "value": "credit_accounting.Vendor", "icon": "storefront"},
                    {"type": "model", "value": "credit_accounting.VendorAdmin"},
                    {"type": "model", "value": "credit_accounting.Transaction"},
                    {"type": "model", "value": "credit_accounting.Account"},
                    {"type": "model", "value": "credit_accounting.AccountOwner"},
                    {"type": "model", "value": "credit_accounting.UserAccountSetting"},
                ],
            },
            {
                "type": "subgroup",
                "name": _("Erweitert"),
                "icon": "manufacturing",
                "items": [
                    {"type": "model", "value": "reservation.ReservationType"},
                    {"type": "model", "value": "reservation.ReservationUsageType"},
                    {"type": "model", "value": "reservation.ReservationPrice"},
                    {"type": "model", "value": "reservation.ReservationObject"},
                ],
            },
        ],
    },
    {
        "name": _("Inkasso"),
        "items": [
            {"type": "view", "value": "geno:debtor-list", "icon": "account_balance"},
            {
                "type": "tabgroup",
                "name": "Rechnungen erstellen",
                "items": [
                    {"type": "view", "value": "geno:invoice-manual", "icon": "checkbook"},
                    {"type": "view", "value": "geno:invoice-batch"},
                ],
            },
            {
                "type": "tabgroup",
                "items": [
                    {
                        "type": "view",
                        "value": "geno:transaction-upload",
                        "icon": "payments",
                    },
                    {"type": "view", "value": "geno:transaction-invoice"},
                    {"type": "view", "value": "geno:transaction-manual"},
                ],
            },
            {
                "type": "subgroup",
                "name": _("Erweitert"),
                "icon": "manufacturing",
                "items": [
                    {"type": "model", "value": "geno.Invoice"},
                    {"type": "model", "value": "geno.InvoiceCategory"},
                ],
            },
        ],
    },
    {
        "name": _("Finanzierung"),
        "items": [
            {"type": "view", "value": "geno:share_overview", "icon": "finance"},
            {"type": "model", "value": "geno.Share", "icon": "request_page"},
            {"type": "view", "value": "geno:share-interest", "icon": "percent"},
            {
                "type": "tabgroup",
                "name": "Dokumente erzeugen",
                "items": [
                    {
                        "type": "view",
                        "name": "Bestätigung Einzahlungen",
                        "value": "geno:share-confirmation-letter",
                        "icon": "print",
                    },
                    {
                        "type": "view",
                        "name": "Erinnerung bald fällige Darlehen",
                        "value": "geno:share-reminder-letter",
                    },
                    {"type": "view", "value": "geno:share-statement-form"},
                ],
            },
            {
                "type": "subgroup",
                "name": _("Erweitert"),
                "icon": "manufacturing",
                "items": [
                    {"type": "model", "value": "geno.ShareType"},
                ],
            },
        ],
    },
    {
        "name": _("Dokumente & Kommunikation"),
        "items": [
            {"type": "view", "value": "geno:mail-wizard-start", "icon": "mail"},
            {"type": "view", "value": "geno:webstamp", "icon": "local_post_office"},
            {"type": "model", "value": "geno.Document", "icon": "docs"},
            {
                "type": "tabgroup",
                "items": [
                    {"type": "model", "value": "geno.ContentTemplate", "icon": "file_copy"},
                    {"type": "model", "value": "geno.ContentTemplateOption"},
                ],
            },
            {"type": "model", "value": "filer.Folder", "icon": "folder_open", "target": "filer"},
            {
                "type": "subgroup",
                "name": _("Erweitert"),
                "icon": "manufacturing",
                "items": [
                    {"type": "view", "value": "geno:odt2pdf"},
                    {"type": "model", "value": "geno.DocumentType"},
                    {"type": "model", "value": "geno.ContentTemplateOptionType"},
                    {"type": "model", "value": "filer.FolderPermission"},
                    {"type": "model", "value": "filer.ThumbnailOption"},
                ],
            },
        ],
    },
    {
        "name": _("Systemadministration"),
        "items": [
            {"type": "view", "value": "geno:sysadmin-overview", "icon": "admin_panel_settings"},
            {
                "type": "tabgroup",
                "name": "Authentifizierung",
                "items": [
                    {"type": "model", "value": "auth.User", "icon": "badge"},
                    {"type": "model", "value": "auth.Group"},
                    {"type": "model", "value": "authtoken.TokenProxy"},
                ],
            },
            {
                "type": "tabgroup",
                "name": "OAuth2",
                "items": [
                    {
                        "type": "model",
                        "value": "oauth2_provider.Application",
                        "icon": "identity_platform",
                    },
                    {"type": "model", "value": "portal.OAuthAppSettings"},
                    {"type": "model", "value": "portal.OAuthUserStats"},
                    {"type": "model", "value": "oauth2_provider.AccessToken"},
                    {"type": "model", "value": "oauth2_provider.RefreshToken"},
                    {"type": "model", "value": "oauth2_provider.IdToken"},
                    {"type": "model", "value": "oauth2_provider.Grant"},
                ],
            },
            {
                "type": "tabgroup",
                "name": "SAML2",
                "items": [
                    {
                        "type": "model",
                        "value": "djangosaml2idp.ServiceProvider",
                        "icon": "id_card",
                    },
                    {"type": "model", "value": "djangosaml2idp.PersistentId"},
                ],
            },
            {"type": "model", "value": "auditlog.LogEntry", "icon": "history"},
            {"type": "model", "value": "geno.LookupTable", "icon": "table_chart"},
            {
                "type": "tabgroup",
                "name": "Importer",
                "items": [
                    {
                        "type": "model",
                        "value": "importer.ImportJob",
                        "icon": "database_upload",
                    },
                    {"type": "model", "value": "importer.ImportRecord"},
                ],
            },
            # {
            #     "type": "link",
            #     "name": "All Models",
            #     "value": "/admin/",
            #     "permission": "geno.sysadmin",
            #     "icon": "list_alt",
            # },
        ],
    },
]

## Unfold UI config
UNFOLD = {
    "SITE_TITLE": "Cohiva " + COHIVA_SITE_NICKNAME,
    "SITE_SUBHEADER": GENO_NAME,
    "SITE_HEADER": "Cohiva",
    "SITE_DROPDOWN": [
        {
            "icon": "book_2",
            "title": _("Dokumentation/Wiki"),
            "link": "https://wiki.cohiva.ch/",
        },
        {
            "icon": "error",
            "title": _("GitHub Issues"),
            "link": "https://github.com/tegonal/cohiva/issues/",
        },
        {
            "icon": "globe",
            "title": _("Cohiva Website"),
            "link": "https://cohiva.ch/",
        },
    ],
    #    "SITE_URL": "/",
    #    # "SITE_ICON": lambda request: static("icon.svg"),  # both modes, optimise for 32px height
    #    "SITE_ICON": {
    #        "light": lambda request: static("icon-light.svg"),  # light mode
    #        "dark": lambda request: static("icon-dark.svg"),  # dark mode
    #    },
    #    # "SITE_LOGO": lambda request: static("logo.svg"),  # both modes, optimise for 32px height
    #    "SITE_LOGO": {
    #        "light": lambda request: static("logo-light.svg"),  # light mode
    #        "dark": lambda request: static("logo-dark.svg"),  # dark mode
    #    },
    "SITE_SYMBOL": "house",  # symbol from icon set
    #    "SITE_FAVICONS": [
    #        {
    #            "rel": "icon",
    #            "sizes": "32x32",
    #            "type": "image/svg+xml",
    #            "href": lambda request: static("favicon.svg"),
    #        },
    #    ],
    #    "SHOW_HISTORY": True, # show/hide "History" button, default: True
    "SHOW_VIEW_ON_SITE": False,  # show/hide "View on site" button, default: True
    "SHOW_BACK_BUTTON": True,  # show/hide "Back" button on changeform in header, default: False
    "ENVIRONMENT": lambda _: admin.site.get_environment(),  # environment name in header
    "ENVIRONMENT_TITLE_PREFIX": lambda _: admin.site.get_environment_title(),  # environment name prefix in title tag
    #    "DASHBOARD_CALLBACK": "sample_app.dashboard_callback",
    #    "THEME": "dark", # Force theme: "dark" or "light". Will disable theme switcher
    #    "LOGIN": {
    #        "image": lambda request: static("sample/login-bg.jpg"),
    #        "redirect_after": lambda request: reverse_lazy("admin:APP_MODEL_changelist"),
    #    },
    "STYLES": [
        lambda request: static("css/cohiva_style.css"),
    ],
    "SCRIPTS": [
        lambda request: static("geno/js/selector_resize.js"),
    ],
    #    "BORDER_RADIUS": "6px",
    #    "COLORS": {
    #        "base": {
    #            "50": "249, 250, 251",
    #            "100": "243, 244, 246",
    #            "200": "229, 231, 235",
    #            "300": "209, 213, 219",
    #            "400": "156, 163, 175",
    #            "500": "107, 114, 128",
    #            "600": "75, 85, 99",
    #            "700": "55, 65, 81",
    #            "800": "31, 41, 55",
    #            "900": "17, 24, 39",
    #            "950": "3, 7, 18",
    #        },
    #        "primary": {
    #            "50": "250, 245, 255",
    #            "100": "243, 232, 255",
    #            "200": "233, 213, 255",
    #            "300": "216, 180, 254",
    #            "400": "192, 132, 252",
    #            "500": "168, 85, 247",
    #            "600": "147, 51, 234",
    #            "700": "126, 34, 206",
    #            "800": "107, 33, 168",
    #            "900": "88, 28, 135",
    #            "950": "59, 7, 100",
    #        },
    #        "font": {
    #            "subtle-light": "var(--color-base-500)",  # text-base-500
    #            "subtle-dark": "var(--color-base-400)",  # text-base-400
    #            "default-light": "var(--color-base-600)",  # text-base-600
    #            "default-dark": "var(--color-base-300)",  # text-base-300
    #            "important-light": "var(--color-base-900)",  # text-base-900
    #            "important-dark": "var(--color-base-100)",  # text-base-100
    #        },
    #    },
    #    "EXTENSIONS": {
    #        "modeltranslation": {
    #            "flags": {
    #                "en": "🇬🇧",
    #                "fr": "🇫🇷",
    #                "nl": "🇧🇪",
    #            },
    #        },
    #    },
    "SIDEBAR": {
        "show_search": True,  # Search in applications and models names
        "command_search": False,  # Replace the sidebar search with the command search
        "show_all_applications": lambda request: request.user.is_superuser,  # Menu with all applications and models
        "navigation": lambda request: admin.site.navigation.generate_unfold_navigation(request),
    },
    "TABS": lambda request: admin.site.navigation.generate_unfold_tabs(request),
}

# Crispy Forms Configuration for Unfold
CRISPY_TEMPLATE_PACK = "unfold_crispy"
CRISPY_ALLOWED_TEMPLATE_PACKS = ["unfold_crispy"]

# Theme Customization
COHIVA_TITLE_FONT = "Lato"
COHIVA_TEXT_FONT = "Liberation Serif"

# Auditlog history settings
AUDITLOG_INCLUDE_ALL_MODELS = True
AUDITLOG_EXCLUDE_TRACKING_FIELDS = ("ts_created", "ts_modified")
AUDITLOG_MASK_TRACKING_FIELDS = ("api_secret",)
AUDITLOG_EXCLUDE_TRACKING_MODELS = (
    "sessions.Session",
    "oauth2_provider.Grant",
    "oauth2_provider.AccessToken",
    "oauth2_provider.RefreshToken",
    "oauth2_provider.IDToken",
    "oauth2_provider.DeviceGrant",
    "portal.OAuthUserStats",
    "credit_accounting.Transaction",
    "wagtailcore",
    "wagtailadmin",
    "wagtailusers",
)
# Settings for specific models can be set with AUDITLOG_INCLUDE_TRACKING_MODELS. All other models
# are registered with the default settings (if AUDITLOG_INCLUDE_ALL_MODELS is True and if they are
# not listed in AUDITLOG_EXCLUDE_TRACKING_MODELS)
AUDITLOG_INCLUDE_TRACKING_MODELS = (
    {
        "model": "auth.User",
        "exclude_fields": ["last_login"],
    },
)
if "credit_accounting" in cbc.FEATURES:
    AUDITLOG_INCLUDE_TRACKING_MODELS += (
        {
            "model": "credit_accounting.Account",
            "exclude_fields": ["balance"],
        },
    )
