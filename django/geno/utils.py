import datetime
import json
import logging
import os
import pathlib
import re
import tempfile
from io import BytesIO
from subprocess import PIPE, Popen
from typing import TYPE_CHECKING
from zipfile import ZipFile

from appy.pod.renderer import Renderer
from django.conf import settings
from django.contrib import auth
from django.core.mail import mail_admins
from django.db.models import Q

if TYPE_CHECKING:
    from geno.models import Building, Contract, RentalUnit

logger = logging.getLogger("geno")


def send_error_mail(subject, msg, exception=None):
    if exception is not None:
        msg = msg + "\n\nException:\n%s" % exception
    return mail_admins(f"ERROR: {subject}", msg, fail_silently=True)


def send_info_mail(subject, msg):
    return mail_admins(f"INFO: {subject}", msg, fail_silently=True)


def odt2pdf(odtfile, instance_tag="default"):
    tmpdir = f"/tmp/odt2pdf_{settings.GENO_ID}_{instance_tag}".replace(" ", "")
    soffice_bin = "/usr/lib/libreoffice/program/soffice.bin"

    path, basename = os.path.split(odtfile)
    outfile = os.path.splitext(basename)

    cmd = [
        soffice_bin,
        #'--headless',
        "-env:UserInstallation=file://%s" % tmpdir,
        "--convert-to",
        "pdf:writer_pdf_Export",
        "--outdir",
        "%s" % path,
        "%s" % odtfile,
    ]
    p = Popen(cmd, stdout=PIPE, stderr=PIPE)
    output, err = p.communicate()
    if p.returncode or len(err):
        if not os.path.isdir("%s/user/config/soffice.cfg" % tmpdir):
            ## Work around startup problems by trying again
            p = Popen(cmd, stdout=PIPE, stderr=PIPE)
            output, err = p.communicate()
            if p.returncode or len(err):
                raise Exception(
                    "odt2pdf for %s failed: %s - %s (2. attempt)" % (odtfile, output, err)
                )
        else:
            raise Exception("odt2pdf for %s failed: %s - %s (1. attempt)" % (odtfile, output, err))

    pdf_file = "%s/%s.pdf" % (path, outfile[0])
    if not os.path.isfile(pdf_file):
        raise Exception("odt2pdf failed")

    return pdf_file


def make_zip(files_to_zip: list[dict[str, str]]) -> BytesIO:
    """
    Create a zipfile.

    files_to_zip: a dictionary mapping filenames to Files objects.

    Returns bytes representing the zipfile.
    """
    bytes = BytesIO()
    zipfile = ZipFile(bytes, "w")
    for file in files_to_zip:
        zipfile.write(file["file"], file["filename"])
    zipfile.close()
    return bytes


def fill_pod_template(template, context, output_format="odt"):
    """
    Fill the POD (Python Open Document) template with the values provided via
    the context.

    template: path to the template file.
    context: dictionary of variables to inject into the template.
    output_format: file extension for the output (default "odt").

    Returns the path to the generated temporary file.
    """
    media_path = pathlib.Path(settings.MEDIA_ROOT)
    # Check whether the path is absolute or relative, to ensure django-filer's
    # `smedia/` and siblings of `MEDIA_ROOT` are included.
    if template.startswith(str(media_path.parent)):
        template_file = template
    else:
        template_file = os.path.join(settings.BASE_DIR, "geno/templates/%s" % template)

    tmpdir = "/tmp/django_pod_%s" % settings.GENO_ID
    if not os.path.isdir(tmpdir):
        os.mkdir(tmpdir)
    with tempfile.NamedTemporaryFile(
        suffix=".%s" % output_format, prefix="django_pod_", dir=tmpdir, delete=False
    ) as tmp_file:
        output_filename = tmp_file.name
        tmp_file.close()
        renderer = Renderer(
            template_file, context, output_filename, overwriteExisting=True, metadata=False
        )
        renderer.run()

    return output_filename


def remove_temp_files(temp_files):
    for tmpfile in temp_files:
        try:
            os.remove(tmpfile)
        except Exception as e:
            logger.warning(f"Could not remove temporary file {tmpfile}: {e}")


def ensure_dir_exists(path):
    if not os.path.isdir(path):
        os.mkdir(path)


def is_renting(address, date=None):
    from .models import Child

    if date is None:
        date = datetime.date.today()
    if address.address_contracts.filter(Q(date_end=None) | Q(date_end__gt=date)).count():
        return True

    ## Check if child is part of contract
    try:
        child = Child.objects.get(name=address)
    except Child.DoesNotExist:
        return False
    return bool(child.child_contracts.filter(Q(date_end=None) | Q(date_end__gt=date)).count())


def make_username(address):
    username = None
    if address.first_name and address.name:
        username = "%s.%s" % (address.first_name.split(" ", 1)[0].lower(), address.name.lower())
    elif address.first_name:
        username = address.first_name.split(" ", 1)[0].lower()
    elif address.name:
        username = address.name.lower()

    if address.organization:
        if username:
            username = "%s.%s" % (username, address.organization.lower())
        else:
            username = address.organization.lower()

    if not username:
        if address.id:
            username = f"adr{address.id}"
        else:
            return None

    username = username.replace(" ", "")
    username = username.replace("+", "")
    username = username.replace("-", "")
    username = username.replace("_", "")
    username = username.replace("/", "")
    username = username.replace(",", "")
    username = username.replace(":", "")
    username = username.replace(";", "")
    username = username.replace("(", "")
    username = username.replace(")", "")
    username = username.replace("[", "")
    username = username.replace("]", "")
    username = username.replace("ä", "ae")
    username = username.replace("ö", "oe")
    username = username.replace("ü", "ue")
    username = username.replace("é", "e")
    username = username.replace("è", "e")
    username = username.replace("ê", "e")
    username = username.replace("ç", "c")
    username = username.replace("ć", "c")
    username = username.replace("ß", "ss")
    username = username.replace("š", "s")

    ## Add numbers if username is not unique
    unique_username = username
    suffix = 2
    UserModel = auth.get_user_model()
    while UserModel.objects.filter(username=unique_username).count():
        unique_username = "%s%d" % (username, suffix)
        suffix += 1
        if suffix > 20:
            raise RuntimeError("Too many equal usernames: %s" % unique_username)
    return unique_username


def reencode_from_iso8859(file):
    for line in file:
        yield line.decode("iso8859").encode("utf-8")


def decode_from_iso8859(file):
    for line in file:
        yield line.decode("iso8859")


def nformat(
    number: float, precision: int = 2, round_to: bool = False, thousands_separator: str = "'"
) -> str:
    if round_to:
        number = round_to * round(number / round_to)
    if thousands_separator:
        return format(number, ",.%df" % precision).replace(",", thousands_separator)
    else:
        return format(number, ".%df" % precision)


def unformat(number: str | float, thousands_separator: str = "'") -> float:
    if isinstance(number, str):
        number = number.replace(thousands_separator, "").replace("%", "")
    return float(number)


def sanitize_filename(filename):
    normalized_filename = filename.replace("+", "-").replace("/", "-")
    return re.sub(r"[^\w\-_\.]+", "", normalized_filename)


class JSONEncoderDatetime(json.JSONEncoder):
    def default(self, o):
        if isinstance(o, datetime.datetime):
            return o.strftime("%Y-%m-%d %H:%M:%S.%f%z")
        elif isinstance(o, datetime.date):
            return o.strftime("%Y-%m-%d")
        return json.JSONEncoder.default(self, o)


class JSONDecoderDatetime(json.JSONDecoder):
    def __init__(self, *args, **kwargs):
        json.JSONDecoder.__init__(self, *args, object_hook=self.object_hook, **kwargs)

    def object_hook(self, json_dict):
        for key, value in json_dict.items():
            if isinstance(value, str):
                try:
                    ## With timezone
                    json_dict[key] = datetime.datetime.strptime(value, "%Y-%m-%d %H:%M:%S.%f%z")
                except (ValueError, AttributeError):
                    try:
                        ## Without timezone
                        json_dict[key] = datetime.datetime.strptime(value, "%Y-%m-%d %H:%M:%S.%f")
                    except (ValueError, AttributeError):
                        pass
        return json_dict


def build_account(
    account_prefix: str,
    building: "Building | None" = None,
    rental_units: "list[RentalUnit] | None" = None,
    contract: "Contract | None" = None,
) -> str | None:
    """Return the account code for a building-based account.

    Args:
        account_prefix: The account prefix (e.g. "1312") to use for the account code.
        building: The building to get the account code for. If provided, this building is used.
        rental_units: A list of rental units. If provided and building is None, the building of the
            first unit is used.
        contract: A contract. If provided and building and rental_units are None, the building of
            the first rental unit of the contract is used.

    Returns:
        The account code as string "AAAPPP", where AAA ist the account_prefix and PPP is the
        accounting_postfix of the building with leading zeros. If the building has no
        accounting_postfix or if no building can be determined, only the account_prefix is
        returned.
    """
    building = _determine_building(building, rental_units, contract)
    if building and building.accounting_postfix:
        postfix = "%03d" % building.accounting_postfix
        return f"{account_prefix}{postfix}"
    else:
        return account_prefix


def build_cost_center_number(
    building: "Building | None" = None,
    rental_units: "list[RentalUnit] | None" = None,
    contract: "Contract | None" = None,
) -> str | None:
    """Return the cost center number for a building.

    Args:
        building: The building to get the cost center number for. If provided, this building is
            used.
        rental_units: A list of rental units. If provided and building is None, the building of the
            first unit is used.
        contract: A contract. If provided and building and rental_units are None, the building of
            the first rental unit of the contract is used.

    Returns:
        The cost center number as a string, or None if no building or cost center number can be
        determined. If the building doesn't have a cost center number, the accounting_postfix is
        used to build a cost center number in the format "1PPP", where PPP is the
        accounting_postfix with leading zeros. If neither is available, None is returned.
    """
    building = _determine_building(building, rental_units, contract)
    if building and building.cost_center:
        return building.cost_center
    elif building and building.accounting_postfix:
        postfix = "%03d" % building.accounting_postfix
        return f"1{postfix}"
    else:
        return None


def _determine_building(
    building: "Building | None" = None,
    rental_units: "list[RentalUnit] | None" = None,
    contract: "Contract | None" = None,
) -> "Building | None":
    if (
        building is None
        and rental_units is None
        and contract
        and contract.rental_units
        and contract.rental_units.all().exists()
    ):
        rental_units = contract.rental_units.all()
    if building is None and rental_units and rental_units[0]:
        building = rental_units[0].building
    return building
