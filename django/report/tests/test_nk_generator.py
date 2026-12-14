import datetime
import os

from django.conf import settings
from django.test import tag

import report.tests.data as testdata
from geno.models import Contract, Invoice
from report.nk.bill import NkBill
from report.nk.generator import NkReportGenerator
from report.tests.test_nk_bill import NKBillTest

from .base import NkReportTestCase


class NKReportGeneratorTest(NkReportTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        testdata.create_nk_data(cls)

    def test_load_rental_units(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        self.assertEqual(report.get_warnings(), [])
        self.assertEqual(
            len(report.rental_units),
            len(self.rentalunits_for_report) + 3,
        )
        self.assertEqual(report.rental_units[0].id, -1)
        self.assertEqual(report.rental_units[0].name, "allg")
        self.assertEqual(report.rental_units[0].is_virtual, True)
        self.assertEqual(report.rental_units[1].id, -2)
        self.assertEqual(report.rental_units[1].name, "pauschal")
        self.assertEqual(report.rental_units[1].is_virtual, True)
        self.assertEqual(report.rental_units[2].id, -3)
        self.assertEqual(report.rental_units[2].name, "strom_pauschal")
        self.assertEqual(report.rental_units[2].is_virtual, True)

    def test_rental_units_assigned_to_sections(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        section = report.get_section_by_id("wohnen")
        self.assertEqual(len(section._rental_units), 2)
        self.assertEqual(section.area, 120.0)

    def test_load_contracts(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        self.assertEqual(report.get_warnings(), [])
        # Make sure only contracts from the report were loaded
        report_contracts = Contract.objects.filter(
            rental_units__building__in=self.report_config.buildings.all()
        )
        self.assertEqual(
            len(report.contracts),
            report_contracts.count() + len([c for c in report.contracts if c.is_virtual]),
        )
        self.assertTrue(Contract.objects.count() > report_contracts.count())

    def test_assign_rental_units_to_contracts(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        for idx in range(report.num_months):
            self.assertEqual(
                report.rental_units[3].assigned_contract_per_month[idx].id, self.contracts[0].id
            )

    def test_assign_rental_units_to_contracts_with_change(self):
        self.configure_test_report_empty()
        self.contracts[0].date_end = datetime.date(2023, 9, 30)
        self.contracts[0].save()

        new_contract = Contract.objects.create(
            date=datetime.datetime(2023, 12, 1), state="unterzeichnet"
        )
        new_contract.rental_units.set([self.rentalunits_for_report[0]])
        new_contract.contractors.set([self.addresses[0]])
        new_contract.save()

        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()
        for idx in range(3):
            # Old contract
            self.assertEqual(
                report.rental_units[3].assigned_contract_per_month[idx].id, self.contracts[0].id
            )
        for idx in range(3, 5):
            # Virtual contract "Leerstand"
            self.assertEqual(
                report.rental_units[3].assigned_contract_per_month[idx],
                report.get_virtual_contract_by_name("Leerstand"),
            )
        for idx in range(5, report.num_months):
            # New contract
            self.assertEqual(
                report.rental_units[3].assigned_contract_per_month[idx].id, new_contract.id
            )

    # Tests TODO
    # - contract with a different billing_contract
    #

    def test_wb_reference_load_costs(self):
        self.configure_test_report_wb_reference()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.load_costs()
        self.assertEqual(report.get_warnings(), [])
        self.assertEqual(len(report.costs), 16)
        check_count = 0
        for cost in report.costs:
            check_count += 1
            if cost.name == "Hauswartung (Service, Heizung, Lüftung)":
                self.assertEqual(cost.billing_group, "Hauswartung, Service Heizung/Lüftung")
                self.assertEqual(cost.cost_type_id, "simple_total")
            elif cost.name == "Internet/WLAN":
                self.assertEqual(cost.cost_type_id, "per_rental_unit")
            elif cost.name == "Lift":
                self.assertEqual(cost.cost_type_id, "simple_total")
                self.assertEqual(cost.billing_group, "Lift")
            else:
                # print(f" - Not checked: {cost.name}")
                check_count -= 1
        self.assertEqual(check_count, 3)
        ## Check order
        self.assertEqual(report.costs[0].name, "Hauswartung (Service, Heizung, Lüftung)")
        self.assertEqual(report.costs[1].name, "Reinigung")
        self.assertEqual(report.costs[-2].name, "Internet/WLAN")
        self.assertEqual(report.costs[-1].name, "Verwaltungsaufwand")

    @tag("slow-test")
    def test_report_wb_reference_dryrun(self):
        self.configure_test_report_wb_reference()

        report_generator = NkReportGenerator(self.report, True, settings.SMEDIA_ROOT)
        report_generator.generate()
        status_msg = report_generator.get_status_message()
        self.assertTrue(
            status_msg.startswith(
                ("Nebenkostenabrechung mit WARNUNGEN erstellt", "Nebenkostenabrechnung erstellt")
            )
        )

    def test_to_json_structure(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        data = report.to_json()
        self.assertEqual(data["version"], NkReportGenerator.EXPORT_VERSION)
        self.assertEqual(data["start_year"], report.start_year)
        self.assertEqual(data["start_month"], report.start_month)
        self.assertEqual(data["num_months"], report.num_months)
        self.assertEqual(len(data["dates"]), report.num_months)
        self.assertIn("start", data["dates"][0])
        self.assertIn("end", data["dates"][0])
        self.assertEqual(len(data["rental_units"]), len(report.rental_units))
        self.assertEqual(len(data["contracts"]), len(report.contracts))
        self.assertEqual(data["building"]["id"], report.building.id)

    def test_rental_unit_to_json(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        ru = report.rental_units[3]  # First non-virtual rental unit
        data = ru.to_json()
        self.assertEqual(data["id"], ru.id)
        self.assertEqual(data["name"], ru.name)
        self.assertIn("section", data)
        self.assertIn("area", data)
        self.assertIn("contract_ids", data)

    def test_contract_to_json(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        contract = report.contracts[0]
        data = contract.to_json()
        self.assertEqual(data["id"], contract.id)
        self.assertIn("date_start", data)
        self.assertIn("date_end", data)
        self.assertIn("rental_unit_ids", data)

    def test_export_json_data_creates_file(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.export_json_data()
        self.assertTrue(len(report._output_files) > 0)
        json_file = report._output_files[-1]["temp_file"]
        self.assertTrue(json_file.endswith("data.json"))
        import json

        with open(json_file) as f:
            data = json.load(f)
        self.assertEqual(data["version"], NkReportGenerator.EXPORT_VERSION)
        self.assertEqual(len(data["rental_units"]), len(report.rental_units))
        self.assertEqual(len(data["contracts"]), len(report.contracts))

    def test_load_previous_period_data(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.export_json_data()
        json_file = report._output_files[-1]["temp_file"]

        # Load the exported file as a previous period
        report2 = NkReportGenerator(self.report, True, output_root="/tmp/")
        key = report2.load_previous_period_data(json_file)
        self.assertIn(key, report2.previous_data)
        self.assertEqual(report2.previous_data[key]["version"], NkReportGenerator.EXPORT_VERSION)
        self.assertEqual(len(report2.previous_data[key]["rental_units"]), len(report.rental_units))

    def test_load_previous_period_data_with_custom_key(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.export_json_data()
        json_file = report._output_files[-1]["temp_file"]

        report2 = NkReportGenerator(self.report, True, output_root="/tmp/")
        key = report2.load_previous_period_data(json_file, period_key="my_period")
        self.assertEqual(key, "my_period")
        self.assertIn("my_period", report2.previous_data)

    def test_load_previous_period_data_version_handling(self):
        import json as json_mod

        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")

        # Create a mock previous period file with version 1
        mock_data = {
            "version": 1,
            "start_year": 2022,
            "start_month": 7,
            "num_months": 12,
            "dates": [{"start": "2022-07-01", "end": "2022-07-31"}],
            "costs": [],
            "rental_units": [],
            "building": None,
            "contracts": [],
        }
        mock_file = "/tmp/test_previous_period.json"
        with open(mock_file, "w") as f:
            json_mod.dump(mock_data, f)

        _key = report.load_previous_period_data(mock_file, period_key="2022/2023")
        self.assertEqual(report.previous_data["2022/2023"]["version"], 1)
        self.assertEqual(report.previous_data["2022/2023"]["start_year"], 2022)

    def test_transform_v0_to_v1(self):
        """Test transformation of old report_nk.py format (version 0) to new format."""
        import json as json_mod

        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")

        # Create a mock old-format (version 0) JSON file
        old_data = {
            "start_year": 2022,
            "start_month": 7,
            "dates": [
                {"start": "2022-07-01", "end": "2022-07-31"},
                {"start": "2022-08-01", "end": "2022-08-31"},
            ],
            "objects": [
                {
                    "id": 1,
                    "name": "001a",
                    "label": "Wohnung 001a",
                    "section": "Wohnen",
                    "area": 100.0,
                    "volume": 250.0,
                    "min_occupancy": 3,
                    "rooms": 4,
                    "allgemein": False,
                    "akonto_obj": 1200.0,
                    "nk_pauschal_obj": 0.0,
                    "strom_pauschal_obj": 0.0,
                    "rent_net": 24000.0,
                    "contracts": [11],
                },
                {
                    "id": -1,
                    "name": "0000",
                    "label": "Allgemein",
                    "section": "Allgemein",
                    "area": 0.0,
                    "volume": 0.0,
                    "min_occupancy": 0,
                    "rooms": 0,
                    "allgemein": False,
                    "akonto_obj": 0.0,
                    "nk_pauschal_obj": 0.0,
                    "strom_pauschal_obj": 0.0,
                    "rent_net": 0.0,
                    "contracts": [],
                },
            ],
            "costs": [
                {
                    "name": "Hauswartung",
                    "category": "hauswart",
                    "amount": 5000.0,
                    "section_weights": "default",
                    "object_weights": "area",
                    "cost_split": {
                        "total": {
                            "monthly": {"amount": [12 * [5000.0 / 12]], "weight": [12 * [410.0]]},
                            "annual": {"amount": 5000.0, "weight": 410.0},
                        },
                        "sections": {
                            "Wohnen": {
                                "monthly": {"amount": [12 * [1000.0]], "weight": [12 * [100.0]]},
                                "annual": {"amount": 12000.0, "weight": 1200.0},
                            }
                        },
                        "objects": {
                            "001a": {
                                "monthly": {"amount": [12 * [100.0]], "weight": [12 * [10.0]]},
                                "annual": {"amount": 1200.0, "weight": 120.0},
                            }
                        },
                    },
                },
                {
                    "name": "Strom_Total",
                    "category": "strom",
                    "amount_from_objects": "chf_total",
                    "cost_split": {},
                },
            ],
            "contracts": {
                "11": {
                    "id": 11,
                    "date": "2022-01-01",
                    "date_end": None,
                    "billing_date_start": "2022-01-01",
                    "billing_date_end": None,
                    "akonto_billing": 1200.0,
                    "contact_formal": "Sie",
                    "objects": {"001a": {"amount_sum": 1200.0}},
                },
                "-5": {
                    "id": -5,
                    "virtual": "Allgemein",
                    "period_start": "2022-07-01",
                    "period_end": "2022-08-31",
                    "akonto_billing": 0,
                },
            },
            "active_contracts": ["11", "-5"],
            "virtual_contracts": {"-1": "Gästezimmer", "-5": "Allgemein"},
            "section_weights": {"default": {"Allgemein": 1.0, "Wohnen": 1.0}},
            "monthly_weights": {"default": [1.0] * 12},
            "strom_total": {"total": {"kwh": [0] * 12, "chf": [0] * 12}},
        }

        mock_file = "/tmp/test_old_period.json"
        with open(mock_file, "w") as f:
            json_mod.dump(old_data, f)

        key = report.load_previous_period_data(mock_file, period_key="2022/2023")
        data = report.previous_data[key]

        # Verify version was set to current
        self.assertEqual(data["version"], NkReportGenerator.EXPORT_VERSION)

        # Verify simple fields
        self.assertEqual(data["start_year"], 2022)
        self.assertEqual(data["start_month"], 7)
        self.assertEqual(data["num_months"], 2)

        # Verify dates transformed to ISO strings
        self.assertEqual(data["dates"][0]["start"], "2022-07-01")
        self.assertEqual(data["dates"][0]["end"], "2022-07-31")

        # Verify objects -> rental_units
        self.assertEqual(len(data["rental_units"]), 2)
        ru = data["rental_units"][0]
        self.assertEqual(ru["id"], 1)
        self.assertEqual(ru["name"], "001a")
        self.assertEqual(ru["section"]["id"], "wohnen")
        self.assertEqual(ru["section"]["name"], "Wohnen")
        self.assertEqual(ru["area"], 100.0)
        self.assertEqual(ru["akonto"], 1200.0)
        self.assertFalse(ru["is_virtual"])

        # Verify virtual unit
        ru_virt = data["rental_units"][1]
        self.assertTrue(ru_virt["is_virtual"])
        self.assertEqual(ru_virt["name"], "0000")

        # Verify costs transformed
        self.assertEqual(len(data["costs"]), 2)
        cost = data["costs"][0]
        self.assertEqual(cost["name"], "Hauswartung")
        self.assertEqual(cost["cost_type_id"], "simple_total")
        self.assertIn("COST", cost["total_values"])
        self.assertIn("WEIGHT", cost["total_values"])
        self.assertIn("OLD_amount", cost)
        self.assertIn("OLD_object_weights", cost)

        # Verify Strom cost type inference
        strom_cost = data["costs"][1]
        self.assertEqual(strom_cost["cost_type_id"], "zev_stromallmend")
        self.assertIn("OLD_amount_from_objects", strom_cost)

        # Verify contracts transformed (dict -> list)
        self.assertEqual(len(data["contracts"]), 2)
        contract_ids = [c["id"] for c in data["contracts"]]
        self.assertIn(11, contract_ids)
        self.assertIn(-5, contract_ids)

        # Verify virtual contract
        virt_contract = [c for c in data["contracts"] if c["id"] == -5][0]
        self.assertTrue(virt_contract["is_virtual"])
        self.assertEqual(virt_contract["name"], "Allgemein")

        # Verify old fields preserved with OLD_ prefix
        self.assertIn("OLD_active_contracts", data)
        self.assertEqual(data["OLD_active_contracts"], ["11", "-5"])
        self.assertIn("OLD_virtual_contracts", data)
        self.assertIn("OLD_section_weights", data)
        self.assertIn("OLD_monthly_weights", data)
        self.assertIn("OLD_strom_total", data)

    def test_transform_v0_no_version_field(self):
        """Test that JSON without a version field is treated as version 0."""
        import json as json_mod

        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")

        # Old JSON without version field
        old_data = {
            "start_year": 2021,
            "start_month": 7,
            "dates": [{"start": "2021-07-01", "end": "2021-07-31"}],
            "objects": [],
            "costs": [],
            "contracts": {},
        }

        mock_file = "/tmp/test_no_version.json"
        with open(mock_file, "w") as f:
            json_mod.dump(old_data, f)

        key = report.load_previous_period_data(mock_file, period_key="2021/2022")
        data = report.previous_data[key]

        # Should be transformed to current version
        self.assertEqual(data["version"], NkReportGenerator.EXPORT_VERSION)
        self.assertEqual(data["start_year"], 2021)
        self.assertEqual(data["num_months"], 1)

    def test_load_previous_data_skipped_when_not_configured(self):
        """Test that load_previous_data() does nothing when no previous period is configured."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()

        # Should not raise and previous_data should remain empty
        report.load_previous_data()
        self.assertEqual(report.previous_data, {})

    def test_load_previous_data_from_settings(self):
        """Test that load_previous_data loads data from configured settings."""

        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.export_json_data()
        json_file = report._output_files[-1]["temp_file"]

        # Configure previous period on a new report
        report2 = NkReportGenerator(self.report, True, output_root="/tmp/")
        report2.load_rental_units()
        report2.load_contracts()

        # Manually set settings to simulate configuration
        report2.settings["Vorperiode:Bezeichnung"] = "2022/2023"
        report2.settings["Vorperiode:Datei"] = json_file

        report2.load_previous_data()

        self.assertIn("2022/2023", report2.previous_data)
        self.assertEqual(
            report2.previous_data["2022/2023"]["version"], NkReportGenerator.EXPORT_VERSION
        )

    def test_load_from_json_roundtrip(self):
        """Test that load_from_json restores state from to_json output."""
        self.configure_test_report_wb_reference()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.load_costs()
        report.split_costs_by_objects()
        report.assign_rental_unit_months_to_contracts()
        data = report.to_json()

        # Create a fresh generator and load the data
        report2 = NkReportGenerator(self.report, True, output_root="/tmp/")
        report2.load_from_json(data)

        # Verify simple scalar fields
        self.assertEqual(report2.start_year, report.start_year)
        self.assertEqual(report2.start_month, report.start_month)
        self.assertEqual(report2.num_months, report.num_months)

        # Verify dates
        self.assertEqual(len(report2.dates), len(report.dates))
        self.assertEqual(report2.dates[0]["start"], report.dates[0]["start"])
        self.assertEqual(report2.dates[0]["end"], report.dates[0]["end"])

        # Verify sections
        self.assertEqual(len(report2.sections), len(report.sections))
        self.assertEqual(report2.sections[0].id, report.sections[0].id)
        self.assertEqual(report2.sections[0].name, report.sections[0].name)

        # Verify rental units
        self.assertEqual(len(report2.rental_units), len(report.rental_units))
        for ru1, ru2 in zip(report.rental_units, report2.rental_units):
            self.assertEqual(ru2.id, ru1.id)
            self.assertEqual(ru2.name, ru1.name)
            self.assertEqual(ru2.area, ru1.area)
            if ru1.section:
                self.assertIsNotNone(ru2.section)
                self.assertEqual(ru2.section.id, ru1.section.id)

        # Verify costs
        self.assertEqual(len(report2.costs), len(report.costs))
        for c1, c2 in zip(report.costs, report2.costs):
            self.assertEqual(c2.name, c1.name)
            self.assertEqual(c2.cost_type_id, c1.cost_type_id)

        # Verify contracts
        self.assertEqual(len(report2.contracts), len(report.contracts))
        for ct1, ct2 in zip(report.contracts, report2.contracts):
            self.assertEqual(ct2.id, ct1.id)
            self.assertEqual(ct2.date_start, ct1.date_start)
            self.assertEqual(ct2.date_end, ct1.date_end)
            self.assertEqual(ct2.is_virtual, ct1.is_virtual)

    def test_load_from_json_resolves_contract_rental_units(self):
        """Test that load_from_json resolves contract.rental_units references."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()
        data = report.to_json()

        report2 = NkReportGenerator(self.report, True, output_root="/tmp/")
        report2.load_from_json(data)

        # Find a non-virtual contract with rental units
        for contract in report2.contracts:
            if not contract.is_virtual and contract.rental_units:
                self.assertIsInstance(contract.rental_units[0], type(report.rental_units[0]))
                break
        else:
            self.fail("No non-virtual contract with rental units found")

    def test_load_from_json_resolves_assigned_contracts(self):
        """Test that load_from_json resolves rental_unit.assigned_contract_per_month."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()
        data = report.to_json()

        report2 = NkReportGenerator(self.report, True, output_root="/tmp/")
        report2.load_from_json(data)

        # Find a non-virtual rental unit with assigned contracts
        for ru in report2.rental_units:
            if not ru.is_virtual and ru.assigned_contract_per_month:
                for contract in ru.assigned_contract_per_month.values():
                    self.assertIsInstance(contract, type(report.contracts[0]))
                break
        else:
            self.fail("No non-virtual rental unit with assigned contracts found")

    def test_exception_when_no_costs_defined(self):
        """Test that generate() raises an exception if no costs are found."""
        self.configure_test_report_empty()
        rg = NkReportGenerator(self.report, True, output_root="/tmp/")

        with self.assertRaises(ValueError):
            self.generate_with_mock_output(rg)

    def test_minimal_report_without_bill_generation(self):
        """Test that bills are not generated if the option is not set."""
        self.configure_test_report_minimal()
        rg = NkReportGenerator(self.report, True, output_root="/tmp/")
        self.assertFalse(rg.create_bill_documents)

        mocks = self.generate_with_mock_output(rg)
        self.assertFalse(mocks["create_qrbill"].called)

    def test_regenerate_bill_fails_without_invoice(self):
        """Test that regenerate_bill fails when there is no existing invoice (dry_run=True)."""
        rg, mocks = self._contract_from_report(dry_run=True)

        # No invoice should be created in dry run mode
        self.assertEqual(Invoice.objects.count(), 0)
        contract = rg.get_contract_by_id(self.contracts[0].id)

        # Create a new generator and regenerate the bill
        rg2 = NkReportGenerator(self.report, True, output_root="/tmp/")
        assert contract.id is not None
        regeneration_data = {"contract_id": contract.id}
        mocks2 = self.generate_with_mock_output(rg2, regeneration_data=regeneration_data)

        # Verify regeneration failed
        self.assertFalse(mocks2["create_qrbill"].called)
        self.assertFalse(mocks2["create_final_pdf"].called)
        self.assertEqual(mocks2["return_value"], "ERROR")
        self.assertIn("Could not find corresponding invoice", rg2.log[-1])

    def test_regenerate_bill_minimal(self):
        """Test that regenerate_bill can regenerate a bill using loaded JSON data."""
        self.assertEqual(Invoice.objects.count(), 0)
        rg, mocks = self._contract_from_report(dry_run=False)
        num_invoices = Invoice.objects.count()

        # Make sure the test contract has an invoice created
        self.assertEqual(
            Invoice.objects.filter(contract=self.contracts[0])
            .filter(invoice_category=NkBill.get_invoice_category())
            .count(),
            1,
        )
        contract = rg.get_contract_by_id(self.contracts[0].id)

        # Create a new generator and regenerate the bill
        rg2 = NkReportGenerator(self.report, False, output_root="/tmp/")
        assert contract.id is not None
        regeneration_data = {"contract_id": contract.id}
        mocks2 = self.generate_with_mock_output(rg2, regeneration_data=regeneration_data)

        # Verify regeneration succeeded
        self.assertTrue(mocks2["create_qrbill"].called)
        self.assertTrue(mocks2["create_final_pdf"].called)
        self.assertEqual(mocks2["return_value"], "OK")
        self.assertIn("Bill regenerated", rg2.log[-1])

        # Verify the output files have been updated
        self.assertEqual(mocks2["add_output_files_to_report"].call_count, 1)
        self.assertTrue(mocks2["add_output_files_to_report"].call_args.kwargs["update"])

        # Verify that no new invoices were created during regeneration
        self.assertEqual(Invoice.objects.count(), num_invoices)

        # Compare the context of the regenerated bill with the original
        self.assertEqual(mocks2["create_qrbill"].call_count, 1)
        original_call = mocks["create_qrbill"].call_args_list[0]
        # ref_number
        self.assertEqual(mocks2["create_qrbill"].call_args.args[0], original_call.args[0])
        # address
        self.assertEqual(mocks2["create_qrbill"].call_args.args[1], original_call.args[1])
        # context
        # original_call.args[2]["bill_lines"][0]["total"] = "99.99"
        self.assertEqual(mocks2["create_qrbill"].call_args.args[2], original_call.args[2])
        # output_filename
        self.assertEqual(mocks2["create_qrbill"].call_args.args[3], original_call.args[3])

        # No akonto recommendation for minimal case here
        self.assertEqual(mocks["create_akonto_recommendation"].call_count, 0)
        self.assertEqual(mocks2["create_akonto_recommendation"].call_count, 0)

        # Compare the context of the rental unit file generation
        original_call = mocks["create_rental_unit_files"].call_args_list[0]
        # ru
        self.assertEqual(
            mocks2["create_rental_unit_files"].call_args.args[1].id, original_call.args[1].id
        )
        # context
        for key in original_call.args[0]:
            if key not in ("section",):
                self.assertEqual(
                    mocks2["create_rental_unit_files"].call_args.args[0][key],
                    original_call.args[0][key],
                    f"Mismatch in {key}",
                )

    def test_regenerate_bill_wb_reference(self):
        """Test that regenerate_bill can regenerate a bill using loaded JSON data."""
        self.assertEqual(Invoice.objects.count(), 0)
        rg, mocks = self._contract_from_report(
            dry_run=False, wb_reference=True, akonto_payments=True
        )
        contract = rg.get_contract_by_id(self.contracts[0].id)

        # Make sure the test contract has an invoice created
        self.assertEqual(
            Invoice.objects.filter(contract=self.contracts[0])
            .filter(invoice_category=NkBill.get_invoice_category())
            .count(),
            1,
        )

        # Create a new generator and regenerate the bill
        rg2 = NkReportGenerator(self.report, False, output_root="/tmp/")
        assert contract.id is not None
        regeneration_data = {"contract_id": contract.id}
        mocks2 = self.generate_with_mock_output(rg2, regeneration_data=regeneration_data)

        # Verify that the akonto recommendation is created with the same context
        self.assertGreaterEqual(mocks["create_akonto_recommendation"].call_count, 1)
        self.assertEqual(mocks2["create_akonto_recommendation"].call_count, 1)
        original_call = mocks["create_akonto_recommendation"].call_args_list[0]
        self.assertEqual(
            mocks2["create_akonto_recommendation"].call_args.args[0], original_call.args[0]
        )

        # Compare the context of the rental unit file generation
        original_call = mocks["create_rental_unit_files"].call_args_list[0]
        # ru
        self.assertEqual(
            mocks2["create_rental_unit_files"].call_args.args[1].id, original_call.args[1].id
        )
        # context
        for key in original_call.args[0]:
            if key not in ("section",):
                self.assertEqual(
                    mocks2["create_rental_unit_files"].call_args.args[0][key],
                    original_call.args[0][key],
                    f"Mismatch in {key}",
                )

    def _contract_from_report(
        self, dry_run: bool = True, wb_reference: bool = False, akonto_payments: bool = False
    ) -> tuple[NkReportGenerator, dict]:
        """Helper to get a non-virtual contract from the minimal report."""
        if wb_reference:
            self.configure_test_report_wb_reference()
        else:
            self.configure_test_report_minimal()
        rg = NkReportGenerator(self.report, dry_run, output_root="/tmp/")
        rg.create_bill_documents = True

        if akonto_payments:
            # Create an akonto payment so that an akonto recommendation is generated
            for contract in self.contracts[0:2]:
                NKBillTest._create_akonto_invoices(contract, rg.dates)

        # Generate with mocked output to avoid actual PDF generation
        mocks = self.generate_with_mock_output(rg)

        # Verify generation succeeded
        self.assertTrue(mocks["create_qrbill"].called)

        # Move the data to the final location (which was skipped due to mocking)
        os.rename(
            f"/tmp/report/{self.report.id}/tmp/data.json",
            f"/tmp/report/{self.report.id}/data.json",
        )

        return rg, mocks
