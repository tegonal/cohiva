import datetime

from django.conf import settings

from geno.models import Address, Building, Contract, RentalUnit
from geno.utils import (
    build_account,
    build_cost_center_number,
    make_username,
    send_error_mail,
    send_info_mail,
)

from .base import BaseTestCase


class TestUtils(BaseTestCase):
    def test_send_error_mail(self):
        send_error_mail("Test", "Error message", Exception("Test-Exception"))
        self.assertEmailSent(
            1,
            f"{settings.EMAIL_SUBJECT_PREFIX}ERROR: Test",
            "Error message\n\nException:\nTest-Exception",
            settings.ADMINS[0][1],
        )

    def test_send_info_mail(self):
        send_info_mail("Test", "Info message")
        self.assertEmailSent(
            1, f"{settings.EMAIL_SUBJECT_PREFIX}INFO: Test", "Info message", settings.ADMINS[0][1]
        )

    def test_make_username(self):
        adr = Address()
        self.assertEqual(make_username(adr), None)

        adr.save()
        self.assertEqual(make_username(adr), f"adr{adr.id}")

        adr = Address(name="Müller", first_name="")
        self.assertEqual(make_username(adr), "mueller")

        adr = Address(name="", first_name="Hans")
        self.assertEqual(make_username(adr), "hans")

        adr = Address(organization="Org", name="", first_name="")
        self.assertEqual(make_username(adr), "org")

        adr = Address(organization="Org", name="Müller", first_name="Hans")
        self.assertEqual(make_username(adr), "hans.mueller.org")

        adr = Address(name="Müller", first_name="Hans")
        self.assertEqual(make_username(adr), "hans.mueller")

        adr = Address(name="Müller", first_name="Hans Rudolf")
        self.assertEqual(make_username(adr), "hans.mueller")

        adr = Address(name="Müller", first_name="Hans-Rudolf")
        self.assertEqual(make_username(adr), "hansrudolf.mueller")

        adr = Address(name="Müller (123)", first_name="Hans (234)")
        self.assertEqual(make_username(adr), "hans.mueller123")

        adr = Address(name="Mü+ll-er", first_name="Ha_ns")
        self.assertEqual(make_username(adr), "hans.mueller")

        self.UserModel.objects.create(username="hans.mueller")
        suffix = 2
        while suffix < 20:
            self.assertEqual(make_username(adr), f"hans.mueller{suffix}")
            self.UserModel.objects.create(username=f"hans.mueller{suffix}")
            suffix += 1
        with self.assertRaisesRegex(RuntimeError, r"^Too many equal usernames"):
            make_username(adr)

    def test_build_account(self):
        account_prefix = "1312"
        self.assertEqual(build_account(account_prefix), account_prefix)

        building = Building.objects.create(name="b1", accounting_postfix=1)
        self.assertEqual(build_account(account_prefix, building=building), "1312001")

        ru1 = RentalUnit.objects.create(name="ru1", building=building)
        ru2 = RentalUnit.objects.create(name="ru2", building=building)
        ru_list = [ru1, ru2]
        self.assertEqual(
            build_account(account_prefix, building=building, rental_units=ru_list), "1312001"
        )
        self.assertEqual(build_account(account_prefix, rental_units=ru_list), "1312001")

        contract = Contract.objects.create(date=datetime.date.today())
        contract.rental_units.set(ru_list)
        self.assertEqual(
            build_account(
                account_prefix, building=building, rental_units=ru_list, contract=contract
            ),
            "1312001",
        )
        self.assertEqual(
            build_account(account_prefix, rental_units=ru_list, contract=contract), "1312001"
        )
        self.assertEqual(build_account(account_prefix, contract=contract), "1312001")

    def test_build_cost_center_number_from_building(self):
        """Test building argument with configuration permutations."""
        building_none = Building.objects.create(name="b1")
        building_cost_center = Building.objects.create(name="b2", cost_center="99")
        building_postfix = Building.objects.create(name="b3", accounting_postfix=1)
        building_both = Building.objects.create(name="b4", cost_center="99", accounting_postfix=1)
        self.assertEqual(build_cost_center_number(building=building_none), None)
        self.assertEqual(build_cost_center_number(building=building_cost_center), "99")
        self.assertEqual(build_cost_center_number(building=building_postfix), "1001")
        self.assertEqual(build_cost_center_number(building=building_both), "99")

    def test_build_cost_center_number_from_rental_units(self):
        """Test rental_units argument."""
        building_cost_center = Building.objects.create(name="b2", cost_center="99")
        building_postfix = Building.objects.create(name="b3", accounting_postfix=1)
        ru_cost_center = RentalUnit.objects.create(name="ru1", building=building_cost_center)
        ru_postfix = RentalUnit.objects.create(name="ru2", building=building_postfix)
        self.assertEqual(build_cost_center_number(), None)
        self.assertEqual(build_cost_center_number(rental_units=[]), None)
        self.assertEqual(build_cost_center_number(rental_units=[ru_cost_center]), "99")
        self.assertEqual(build_cost_center_number(rental_units=[ru_postfix]), "1001")
        self.assertEqual(
            build_cost_center_number(rental_units=[ru_postfix, ru_cost_center]), "1001"
        )
        self.assertEqual(
            build_cost_center_number(building=building_cost_center, rental_units=[ru_postfix]),
            "99",
        )

    def test_build_cost_center_number_from_contract(self):
        """Test contract argument."""
        building_cost_center = Building.objects.create(name="b2", cost_center="99")
        building_postfix = Building.objects.create(name="b3", accounting_postfix=1)
        contract = Contract.objects.create(date=datetime.date.today())
        ru_cost_center = RentalUnit.objects.create(name="ru1", building=building_cost_center)
        ru_postfix = RentalUnit.objects.create(name="ru2", building=building_postfix)
        self.assertEqual(build_cost_center_number(contract=contract), None)
        contract.rental_units.set([ru_postfix, ru_cost_center])
        # The rental unit list of a contract will be sorted by building name, so "b2" (cost center)
        # will be first and "b3" (postfix) second, so the cost center will be used.
        self.assertEqual(build_cost_center_number(contract=contract), "99")
        self.assertEqual(
            build_cost_center_number(rental_units=[ru_postfix], contract=contract), "1001"
        )
        self.assertEqual(build_cost_center_number(rental_units=[], contract=contract), None)
        self.assertEqual(
            build_cost_center_number(building=building_postfix, contract=contract), "1001"
        )

    def test_build_cost_center_number_invalid_arguments(self):
        """Test invalid arguments."""
        with self.assertRaises(AttributeError):
            build_cost_center_number(building="string")  # type: ignore[arg-type]
        with self.assertRaises(AttributeError):
            build_cost_center_number(rental_units="string")  # type: ignore[arg-type]
        with self.assertRaises(AttributeError):
            build_cost_center_number(rental_units=["string"])  # type: ignore[arg-type]
        with self.assertRaises(AttributeError):
            build_cost_center_number(contract="string")  # type: ignore[arg-type]
