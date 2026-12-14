# Basic configuration of your Cohiva instance.
#
# More advanced configuration can be done in settings.py and
# settings_production.py (see settings_defaults.py and
# settings_production_defaults.py for available options
# and default values).

INSTALL_DIR = "/var/www/cohiva"
DB_PREFIX = "cohiva"
DB_PASSWORD = "c0H1v4"
DB_HOSTNAME = "127.0.0.1"
PROD_HOSTNAME = "demo"
DOMAIN = "cohiva.ch"

# Container IP address, if you run Cohiva in Docker (optional, should normally not be needed,
# comment out to disable).
DOCKER_IP = "172.20.42.100"

# Use Whitenoise to serve static files in production (https://whitenoise.readthedocs.io/en/stable/django.html)
USE_WHITENOISE = False

SITE_NAME = "Genossenschaft Musterweg"
SITE_NICKNAME = "Musterweg"
SITE_SECRET = "<SECRET>"
## The SITE_SECRET can be generated with:
##      python3 -c 'from django.core.management.utils import get_random_secret_key;
##                  print(get_random_secret_key())'

ORG_NAME = "Genossenschaft Musterweg"
ORG_ADDRESS_STREET_NAME = "Musterweg"
ORG_ADDRESS_HOUSE_NUMBER = "1"
ORG_ADDRESS_CITY_ZIPCODE = "3000"
ORG_ADDRESS_CITY_NAME = "Bern"
ORG_ADDRESS_COUNTRY = "Schweiz"

ADMINS = (("Hans Muster", "admin@example.tld"),)

CASHCTRL_API_TOKEN = ""
CASHCTRL_TENANT = ""
## Adapt if on your CASHCTRL instance the field has another name/numbering (i.e. customField4)
CASHCTRL_CUSTOM_FIELD_CREATED_BY_COHIVA = "customField1"

FEATURES = [
    "api",
    "portal",
    "reservation",  # currently required by api
    "report",
    "credit_accounting",  # currently required by geno
    "website",
    "cms",  # currently required by portal
]
