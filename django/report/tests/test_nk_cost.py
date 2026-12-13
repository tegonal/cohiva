import csv
import datetime
import io
import os
import tempfile

import report.tests.data as testdata
from geno.models import Contract, RentalUnitSectionWeights
from report.nk.cost import (
    NkCost,
    NkCostValueType,
    NkPerRentalUnitCost,
    NkTotalCost,
    NkTotalCostContractFactor,
)
from report.nk.generator import NkReportGenerator
from report.nk.measurement_data import NkMeasurementDataContractFactors

from .base import NkReportTestCase


class NKReportCostTest(NkReportTestCase):
    # def setUpClass(cls):
    #    super().setUpClass()
    # def setUp(self):
    #    super().setUp()

    # @classmethod
    # def tearDownClass(cls):
    #    super().tearDownClass()

    # def tearDown(self):
    #    super().tearDown()

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        testdata.create_nk_data(cls)

    def test_split_costs_unit_weights(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        config = {
            "name": "Unit weight Test",
        }
        cost = NkCost(report, config)
        cost.split_costs()
        self.assertEqual(len(cost.rental_unit_values), len(report.rental_units))
        self.assertEqual(len(cost.section_values), len(report.sections))
        self.assertAlmostEqual(
            cost.total_values[NkCostValueType.WEIGHT].amount,
            len(self.rentalunits_for_report) * report.num_months,
        )

    def test_split_costs_total_by_area(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        cost1 = 31915.00
        config = {
            "name": "Test",
            "object_weights": "area",
            "Betrag": cost1,
        }
        cost = NkTotalCost(report, config)
        cost.load_input_data()
        cost.split_costs()
        # pprint(cost.rental_unit_values)
        # pprint(cost.total_values)
        total_area = float(sum([ru.area for ru in self.rentalunits_for_report]))
        self.assertAlmostEqual(cost.total_values[NkCostValueType.COST].amount, cost1)
        self.assertEqual(cost.total_values[NkCostValueType.USAGE].name, "Fläche")
        self.assertEqual(cost.total_values[NkCostValueType.USAGE].unit, "m2")
        self.assertAlmostEqual(cost.total_values[NkCostValueType.USAGE].amount, total_area)
        self.assertAlmostEqual(
            cost1 / total_area * self.rentalunits[0].area,
            cost.rental_unit_values[self.rentalunits[0].id][NkCostValueType.COST].amount,
        )

    def test_split_costs_with_section_weights(self):
        """
        Test that NkTotalCost correctly applies section_weights when splitting costs.

        Two NkTotalCost instances are compared:
        - default section weights (all sections weighted equally at 1.0)
        - "reinigung" section weights (Wohnen=0.7, Gewerbe=1.0, Lager=1.0, Allgemein=0.0)

        Test data (from geno testdata):
        - 001a: Wohnung, area=100  → wohnen section
        - 001b: Wohnung, area=20   → wohnen section
        - G001: Gewerbe, area=200  → gewerbe section
        - G002: Gewerbe, area=50   → gewerbe section
        - L001: Lager,   area=10   → lager section
        - L002: Lager,   area=30   → lager section
        """
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()

        # Cost 1: default section weights — all sections weighted equally
        cost1 = 31915.00
        default_cost = NkTotalCost(
            report,
            {
                "name": "Wasser_Abwasser",
                "object_weights": "area",
                "Betrag": cost1,
            },
        )
        default_cost.load_input_data()
        default_cost.split_costs()

        # Cost 2: "reinigung" section weights — Wohnen=0.7, Gewerbe=1.0, Lager=1.0, Allgemein=0.0
        cost2 = 43875.95
        reinigung_cost = NkTotalCost(
            report,
            {
                "name": "Reinigung",
                "object_weights": "area",
                "section_weights": str(RentalUnitSectionWeights.objects.get(name="reinigung").id),
                "Betrag": cost2,
            },
        )
        reinigung_cost.load_input_data()
        reinigung_cost.split_costs()

        # Expected weights for default (section weight 1.0 for all sections):
        # total weighted area = 100 + 20 + 200 + 50 + 10 + 30 = 410
        total_area_default = 100 + 20 + 200 + 50 + 10 + 30  # 410

        # Expected weights for reinigung (Wohnen=0.7, Gewerbe=1.0, Lager=1.0, Allgemein=0.0):
        # total weighted area = 0.7*120 + 1.0*250 + 1.0*40 = 84 + 250 + 40 = 374
        total_area_reinigung = 0.7 * (100 + 20) + 1.0 * (200 + 50) + 1.0 * (10 + 30)  # 374

        ru = self.rentalunits[0]  # 001a: Wohnung, area=100 → wohnen section

        # With default section weights, cost is proportional to area alone
        expected_default_ru = cost1 * float(ru.area) / total_area_default
        self.assertAlmostEqual(
            default_cost.rental_unit_values[ru.id][NkCostValueType.COST].amount,
            expected_default_ru,
            places=2,
        )

        # With "reinigung" section weights, the Wohnung unit's area is scaled by 0.7
        expected_reinigung_ru = cost2 * (0.7 * float(ru.area)) / total_area_reinigung
        self.assertAlmostEqual(
            reinigung_cost.rental_unit_values[ru.id][NkCostValueType.COST].amount,
            expected_reinigung_ru,
            places=2,
        )

        # Verify section totals reflect the section weights
        expected_default_wohnen = cost1 * (100 + 20) / total_area_default
        self.assertAlmostEqual(
            default_cost.section_values["wohnen"][NkCostValueType.COST].amount,
            expected_default_wohnen,
            places=2,
        )

        expected_reinigung_wohnen = cost2 * (0.7 * (100 + 20)) / total_area_reinigung
        self.assertAlmostEqual(
            reinigung_cost.section_values["wohnen"][NkCostValueType.COST].amount,
            expected_reinigung_wohnen,
            places=2,
        )

    def test_per_rental_unit_cost(self):
        """
        Test NkCostPerRentalUnit covers all three calculation paths:

        1. Fixed fee by rental unit name (G001 → 100 CHF/month)
        2. fee_per_unit + min_occupancy × fee_per_person
           - 001a (min_occupancy=3): 5 + 3×4 = 17 CHF/month
           - 001b (min_occupancy=1): 5 + 1×4 =  9 CHF/month
        3. Zero — no min_occupancy, no fixed fee (G002, L001, L002 → 0 CHF/month)

        """
        self.configure_test_report_empty()
        rg = NkReportGenerator(self.report, True, output_root="/tmp/")
        rg.load_rental_units()

        cost = NkPerRentalUnitCost(
            rg,
            {
                "name": "Internet/WLAN",
                "fee_per_unit": 5.0,
                "fee_per_person": 4.0,
                "fixed_fees": {"G001": 100},
            },
        )
        cost.load_input_data()
        cost.split_costs()

        num_months = rg.num_months
        ru_001a = self.rentalunits[0]  # Wohnung, min_occupancy=3
        ru_001b = self.rentalunits[1]  # Wohnung, min_occupancy=1
        ru_G001 = self.rentalunits[2]  # Gewerbe, fixed fee = 100 CHF/month
        ru_G002 = self.rentalunits[3]  # Gewerbe, no min_occupancy → 0

        # Path 2: fee_per_unit + min_occupancy × fee_per_person
        self.assertAlmostEqual(
            cost.rental_unit_values[ru_001a.id][NkCostValueType.COST].amount,
            (5.0 + 3 * 4.0) * num_months,  # 17 CHF/month × 12
        )
        self.assertAlmostEqual(
            cost.rental_unit_values[ru_001b.id][NkCostValueType.COST].amount,
            (5.0 + 1 * 4.0) * num_months,  # 9 CHF/month × 12
        )

        # Path 1: fixed fee by name
        self.assertAlmostEqual(
            cost.rental_unit_values[ru_G001.id][NkCostValueType.COST].amount,
            100.0 * num_months,  # 100 CHF/month × 12
        )

        # Path 3: zero (no min_occupancy, no fixed fee)
        self.assertAlmostEqual(
            cost.rental_unit_values[ru_G002.id][NkCostValueType.COST].amount,
            0.0,
        )

        # Section totals aggregate correctly
        self.assertAlmostEqual(
            cost.section_values["wohnen"][NkCostValueType.COST].amount,
            (17.0 + 9.0) * num_months,  # 001a + 001b
        )
        self.assertAlmostEqual(
            cost.section_values["gewerbe"][NkCostValueType.COST].amount,
            100.0 * num_months,  # G001 only (G002 = 0)
        )
        self.assertAlmostEqual(
            cost.section_values["lager"][NkCostValueType.COST].amount,
            0.0,
        )

        # Grand total
        self.assertAlmostEqual(
            cost.total_values[NkCostValueType.COST].amount,
            (17.0 + 9.0 + 100.0) * num_months,
        )

    def test_nk_cost_to_json(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        config = {"name": "JSON Test"}
        cost = NkCost(report, config)
        cost.split_costs()
        data = cost.to_json()
        self.assertEqual(data["cost_type_id"], cost.cost_type_id)
        self.assertEqual(data["name"], "JSON Test")
        self.assertIn("total_values", data)
        self.assertIn("section_values", data)
        self.assertIn("rental_unit_values", data)
        self.assertIn("COST", data["total_values"])
        self.assertIn("WEIGHT", data["total_values"])

    def test_nk_total_cost_to_json(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        config = {"name": "Total JSON Test", "object_weights": "area", "Betrag": 1000.0}
        cost = NkTotalCost(report, config)
        cost.load_input_data()
        cost.split_costs()
        data = cost.to_json()
        self.assertEqual(data["cost_type_id"], "simple_total")
        self.assertEqual(data["rental_unit_usage"], "area")
        self.assertEqual(data["total_amount"], 1000.0)
        self.assertIn("COST", data["total_values"])
        self.assertIn("USAGE", data["total_values"])

    def test_nk_per_rental_unit_cost_to_json(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        config = {
            "name": "PerUnit JSON Test",
            "fee_per_unit": 5.0,
            "fee_per_person": 4.0,
            "fixed_fees": {"G001": 100},
        }
        cost = NkPerRentalUnitCost(report, config)
        cost.load_input_data()
        cost.split_costs()
        data = cost.to_json()
        self.assertEqual(data["cost_type_id"], "per_rental_unit")
        self.assertEqual(data["fee_per_unit"], 5.0)
        self.assertEqual(data["fee_per_person"], 4.0)
        self.assertEqual(data["fixed_fees"], {"G001": 100})

    def test_nk_cost_from_json_roundtrip(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        config = {"name": "JSON Test"}
        cost = NkCost(report, config)
        cost.split_costs()
        data = cost.to_json()

        restored = NkCost.from_json(report, data)
        self.assertEqual(restored.name, cost.name)
        self.assertEqual(restored.billing_group, cost.billing_group)
        self.assertEqual(restored.cost_type_id, cost.cost_type_id)
        self.assertEqual(
            restored.total_values[NkCostValueType.COST].amount,
            cost.total_values[NkCostValueType.COST].amount,
        )

    def test_nk_total_cost_from_json_roundtrip(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        config = {"name": "Total JSON Test", "object_weights": "area", "Betrag": 1000.0}
        cost = NkTotalCost(report, config)
        cost.load_input_data()
        cost.split_costs()
        data = cost.to_json()

        restored = NkCost.from_json(report, data)
        self.assertEqual(restored.cost_type_id, "simple_total")
        self.assertEqual(restored.rental_unit_usage, "area")
        self.assertEqual(restored._total_amount, 1000.0)
        self.assertEqual(
            restored.total_values[NkCostValueType.COST].amount,
            cost.total_values[NkCostValueType.COST].amount,
        )

    def test_nk_per_rental_unit_cost_from_json_roundtrip(self):
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        config = {
            "name": "PerUnit JSON Test",
            "fee_per_unit": 5.0,
            "fee_per_person": 4.0,
            "fixed_fees": {"G001": 100},
        }
        cost = NkPerRentalUnitCost(report, config)
        cost.load_input_data()
        cost.split_costs()
        data = cost.to_json()

        restored = NkCost.from_json(report, data)
        self.assertEqual(restored.cost_type_id, "per_rental_unit")
        self.assertEqual(restored.fee_per_unit, 5.0)
        self.assertEqual(restored.fee_per_person, 4.0)
        self.assertEqual(restored.fixed_fees, {"G001": 100})


class NkTotalCostContractFactorTest(NkReportTestCase):
    """Tests for NkTotalCostContractFactor and related measurement data."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        testdata.create_nk_data(cls)

    def _create_contract_factor_csv(self, rows):
        """Helper to create a temporary CSV file with contract factor data.

        rows: list of dicts with keys: rental_unit, contract_id, date_from, date_to, factor
        """
        fd, path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f, delimiter=";")
            writer.writerow(
                ["Mietobjekt ID", "Vertrag ID", "Datum von", "Datum bis", "Factor"]
            )
            for row in rows:
                writer.writerow(
                    [
                        row["rental_unit"],
                        row["contract_id"],
                        row["date_from"],
                        row["date_to"],
                        row["factor"],
                    ]
                )
        return path

    def _create_single_factor_config(self, report, csv_path, total_amount=12000.0):
        """Create a NkTotalCostContractFactor with a single factor CSV."""
        return {
            "name": "TestFactor",
            "Betrag": total_amount,
            "measurement_data": {
                "class": NkMeasurementDataContractFactors,
                "file": csv_path,
                "headers": {
                    "rental_unit": "Mietobjekt ID",
                    "contract_id": "Vertrag ID",
                    "date_from": "Datum von",
                    "date_to": "Datum bis",
                    "factor": "Factor",
                },
            },
        }

    def test_measurement_data_reads_csv(self):
        """Test that NkMeasurementDataContractFactors reads a simple CSV correctly."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()

        csv_path = self._create_contract_factor_csv(
            [
                {
                    "rental_unit": self.rentalunits[0].id,
                    "contract_id": self.contracts[0].id,
                    "date_from": "01.07.2023",
                    "date_to": "30.06.2024",
                    "factor": "100",
                },
                {
                    "rental_unit": self.rentalunits[1].id,
                    "contract_id": self.contracts[1].id,
                    "date_from": "01.07.2023",
                    "date_to": "30.06.2024",
                    "factor": "50",
                },
            ]
        )

        config = {
            "class": NkMeasurementDataContractFactors,
            "file": csv_path,
            "headers": {
                "rental_unit": "Mietobjekt ID",
                "contract_id": "Vertrag ID",
                "date_from": "Datum von",
                "date_to": "Datum bis",
                "factor": "Factor",
            },
        }
        md = NkMeasurementDataContractFactors(report, config)
        md.load()

        self.assertIn(self.rentalunits[0].id, md.data)
        self.assertIn(self.rentalunits[1].id, md.data)
        self.assertEqual(md.data[self.rentalunits[0].id][0]["factor"], 100.0)
        self.assertEqual(md.data[self.rentalunits[1].id][0]["factor"], 50.0)

        os.unlink(csv_path)

    def test_measurement_data_validates_gap(self):
        """Test that a gap in periods raises an error."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()

        csv_path = self._create_contract_factor_csv(
            [
                {
                    "rental_unit": self.rentalunits[0].id,
                    "contract_id": self.contracts[0].id,
                    "date_from": "01.07.2023",
                    "date_to": "31.12.2023",
                    "factor": "100",
                },
                {
                    "rental_unit": self.rentalunits[0].id,
                    "contract_id": self.contracts[0].id,
                    "date_from": "01.02.2024",
                    "date_to": "30.06.2024",
                    "factor": "100",
                },
            ]
        )

        config = {
            "class": NkMeasurementDataContractFactors,
            "file": csv_path,
            "headers": {
                "rental_unit": "Mietobjekt ID",
                "contract_id": "Vertrag ID",
                "date_from": "Datum von",
                "date_to": "Datum bis",
                "factor": "Factor",
            },
        }
        md = NkMeasurementDataContractFactors(report, config)
        with self.assertRaises(ValueError) as cm:
            md.load()
        self.assertIn("Gap", str(cm.exception))

        os.unlink(csv_path)

    def test_measurement_data_validates_overlap(self):
        """Test that overlapping periods raise an error."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()

        csv_path = self._create_contract_factor_csv(
            [
                {
                    "rental_unit": self.rentalunits[0].id,
                    "contract_id": self.contracts[0].id,
                    "date_from": "01.07.2023",
                    "date_to": "31.12.2023",
                    "factor": "100",
                },
                {
                    "rental_unit": self.rentalunits[0].id,
                    "contract_id": self.contracts[0].id,
                    "date_from": "01.12.2023",
                    "date_to": "30.06.2024",
                    "factor": "100",
                },
            ]
        )

        config = {
            "class": NkMeasurementDataContractFactors,
            "file": csv_path,
            "headers": {
                "rental_unit": "Mietobjekt ID",
                "contract_id": "Vertrag ID",
                "date_from": "Datum von",
                "date_to": "Datum bis",
                "factor": "Factor",
            },
        }
        md = NkMeasurementDataContractFactors(report, config)
        with self.assertRaises(ValueError) as cm:
            md.load()
        self.assertIn("Gap", str(cm.exception))

        os.unlink(csv_path)

    def test_total_cost_contract_factor_single(self):
        """Test cost distribution with a single factor per rental unit."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        # Create CSV with one factor per rental unit for the full period
        rows = []
        for i, ru in enumerate(self.rentalunits_for_report):
            rows.append(
                {
                    "rental_unit": ru.id,
                    "contract_id": self.contracts[i].id,
                    "date_from": "01.07.2023",
                    "date_to": "30.06.2024",
                    "factor": str(ru.area),
                }
            )
        csv_path = self._create_contract_factor_csv(rows)

        config = self._create_single_factor_config(report, csv_path)
        cost = NkTotalCostContractFactor(report, config)
        cost.load_input_data()
        cost.split_costs()

        total_area = float(sum(ru.area for ru in self.rentalunits_for_report))
        total_cost = 12000.0

        self.assertAlmostEqual(
            cost.total_values[NkCostValueType.COST].amount, total_cost
        )
        self.assertAlmostEqual(
            cost.total_values[NkCostValueType.USAGE].amount, total_area
        )

        # Check first rental unit gets correct proportion
        ru = self.rentalunits_for_report[0]
        expected_cost = total_cost * float(ru.area) / total_area
        self.assertAlmostEqual(
            cost.rental_unit_values[ru.id][NkCostValueType.COST].amount,
            expected_cost,
            places=2,
        )

        os.unlink(csv_path)

    def test_total_cost_contract_factor_contract_change(self):
        """Test cost distribution with a contract change mid-period."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()

        # Modify first contract to end mid-period
        first_contract = self.contracts[0]
        first_contract.date_end = datetime.date(2023, 9, 30)
        first_contract.billing_date_end = datetime.date(2023, 9, 30)
        first_contract.save()

        # Create second contract for the same rental unit
        ru = self.rentalunits[0]
        address = first_contract.contractors.first()
        second_contract = Contract.objects.create(
            comment="Second contract for 001a",
            state="unterzeichnet",
            date=datetime.date(2023, 10, 1),
            billing_date_start=datetime.date(2023, 10, 1),
        )
        second_contract.rental_units.set([ru])
        second_contract.contractors.set([address])
        second_contract.save()

        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        # Create CSV with two factors for the rental unit with contract change
        rows = []
        for i, ru_item in enumerate(self.rentalunits_for_report):
            if ru_item.id == ru.id:
                # Two periods for the rental unit with contract change
                rows.append(
                    {
                        "rental_unit": ru_item.id,
                        "contract_id": first_contract.id,
                        "date_from": "01.07.2023",
                        "date_to": "30.09.2023",
                        "factor": "100",
                    }
                )
                rows.append(
                    {
                        "rental_unit": ru_item.id,
                        "contract_id": second_contract.id,
                        "date_from": "01.10.2023",
                        "date_to": "30.06.2024",
                        "factor": "200",
                    }
                )
            else:
                rows.append(
                    {
                        "rental_unit": ru_item.id,
                        "contract_id": self.contracts[i].id,
                        "date_from": "01.07.2023",
                        "date_to": "30.06.2024",
                        "factor": str(ru_item.area),
                    }
                )
        csv_path = self._create_contract_factor_csv(rows)

        config = self._create_single_factor_config(report, csv_path)
        cost = NkTotalCostContractFactor(report, config)
        cost.load_input_data()
        cost.split_costs()

        ru_usage = cost.rental_unit_values[ru.id][NkCostValueType.USAGE].amount
        self.assertAlmostEqual(ru_usage, 300.0, places=2)

        os.unlink(csv_path)

    def test_total_cost_contract_factor_vacant_period(self):
        """Test cost distribution with a vacant period (LEERSTAND)."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()

        # End first contract mid-period
        first_contract = self.contracts[0]
        first_contract.date_end = datetime.date(2023, 9, 30)
        first_contract.billing_date_end = datetime.date(2023, 9, 30)
        first_contract.save()

        # Don't create a second contract - this creates a vacant period
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        # Create CSV with a vacant period (contract_id = 0)
        rows = []
        for i, ru in enumerate(self.rentalunits_for_report):
            if ru.id == self.rentalunits[0].id:
                rows.append(
                    {
                        "rental_unit": ru.id,
                        "contract_id": first_contract.id,
                        "date_from": "01.07.2023",
                        "date_to": "30.09.2023",
                        "factor": "100",
                    }
                )
                rows.append(
                    {
                        "rental_unit": ru.id,
                        "contract_id": 0,
                        "date_from": "01.10.2023",
                        "date_to": "30.06.2024",
                        "factor": "50",
                    }
                )
            else:
                rows.append(
                    {
                        "rental_unit": ru.id,
                        "contract_id": self.contracts[i].id,
                        "date_from": "01.07.2023",
                        "date_to": "30.06.2024",
                        "factor": str(ru.area),
                    }
                )
        csv_path = self._create_contract_factor_csv(rows)

        config = self._create_single_factor_config(report, csv_path)
        cost = NkTotalCostContractFactor(report, config)
        cost.load_input_data()
        cost.split_costs()

        ru_usage = cost.rental_unit_values[self.rentalunits[0].id][
            NkCostValueType.USAGE
        ].amount
        self.assertAlmostEqual(ru_usage, 150.0, places=2)

        os.unlink(csv_path)

    def test_total_cost_contract_factor_missing_rental_unit(self):
        """Test that missing rental unit data raises an error."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        # Only provide data for one rental unit
        csv_path = self._create_contract_factor_csv(
            [
                {
                    "rental_unit": self.rentalunits[0].id,
                    "contract_id": self.contracts[0].id,
                    "date_from": "01.07.2023",
                    "date_to": "30.06.2024",
                    "factor": "100",
                },
            ]
        )

        config = self._create_single_factor_config(report, csv_path)
        cost = NkTotalCostContractFactor(report, config)
        with self.assertRaises(ValueError) as cm:
            cost.load_input_data()
        self.assertIn("No contract factor data", str(cm.exception))

        os.unlink(csv_path)

    def test_csv_template_generation_single_cost(self):
        """Test CSV template generation with one NkTotalCostContractFactor."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        csv_content = NkTotalCostContractFactor.generate_csv_template(
            report, ["Heizkosten"]
        )

        reader = csv.reader(io.StringIO(csv_content), delimiter=";")
        rows = list(reader)

        # Check header
        self.assertEqual(rows[0][0], "Liegenschaft")
        self.assertEqual(rows[0][6], "Datum bis")
        self.assertEqual(rows[0][7], "Heizkosten")

        # Check data rows (one per rental unit, skip empty/warning rows)
        data_rows = [
            r for r in rows[1:] if r and r[0] and not r[0].startswith("ACHTUNG")
        ]
        self.assertEqual(len(data_rows), len(self.rentalunits_for_report))

        # Check first data row
        first_row = data_rows[0]
        self.assertEqual(int(first_row[1]), self.rentalunits_for_report[0].id)
        self.assertEqual(first_row[3], str(self.contracts[0].id))
        self.assertEqual(first_row[4], str(self.contracts[0]))
        self.assertEqual(first_row[5], "01.07.2023")
        self.assertEqual(first_row[6], "30.06.2024")
        self.assertEqual(first_row[7], "")

        # Check warning note
        warning_row = [r for r in rows if r and r[0].startswith("ACHTUNG")]
        self.assertEqual(len(warning_row), 1)

    def test_csv_template_generation_multiple_costs(self):
        """Test CSV template generation with multiple NkTotalCostContractFactors."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        csv_content = NkTotalCostContractFactor.generate_csv_template(
            report, ["Heizkosten", "Wasserkosten"]
        )

        reader = csv.reader(io.StringIO(csv_content), delimiter=";")
        rows = list(reader)

        # Check header has both factor columns
        self.assertEqual(rows[0][7], "Heizkosten")
        self.assertEqual(rows[0][8], "Wasserkosten")

    def test_csv_template_generation_with_contract_change(self):
        """Test CSV template with rental units that have contract changes."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()

        # End first contract mid-period
        first_contract = self.contracts[0]
        first_contract.date_end = datetime.date(2023, 9, 30)
        first_contract.billing_date_end = datetime.date(2023, 9, 30)
        first_contract.save()

        address = first_contract.contractors.first()
        second_contract = Contract.objects.create(
            comment="Second contract",
            state="unterzeichnet",
            date=datetime.date(2023, 10, 1),
            billing_date_start=datetime.date(2023, 10, 1),
        )
        second_contract.rental_units.set([self.rentalunits[0]])
        second_contract.contractors.set([address])
        second_contract.save()

        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        csv_content = NkTotalCostContractFactor.generate_csv_template(
            report, ["Heizkosten"]
        )

        reader = csv.reader(io.StringIO(csv_content), delimiter=";")
        rows = list(reader)
        data_rows = [
            r for r in rows[1:] if r and r[0] and not r[0].startswith("ACHTUNG")
        ]

        # Find rows for the rental unit with contract change
        ru_id = self.rentalunits[0].id
        ru_rows = [r for r in data_rows if len(r) > 1 and int(r[1]) == ru_id]

        # Should have two rows: one for each contract period
        self.assertEqual(len(ru_rows), 2)
        self.assertEqual(ru_rows[0][3], str(first_contract.id))
        self.assertEqual(ru_rows[0][6], "30.09.2023")
        self.assertEqual(ru_rows[1][3], str(second_contract.id))
        self.assertEqual(ru_rows[1][5], "01.10.2023")

    def test_csv_template_generation_with_vacant_gap(self):
        """Test CSV template with a vacant gap between contracts."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()

        # End first contract mid-period, no second contract
        first_contract = self.contracts[0]
        first_contract.date_end = datetime.date(2023, 9, 30)
        first_contract.billing_date_end = datetime.date(2023, 9, 30)
        first_contract.save()

        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        csv_content = NkTotalCostContractFactor.generate_csv_template(
            report, ["Heizkosten"]
        )

        reader = csv.reader(io.StringIO(csv_content), delimiter=";")
        rows = list(reader)
        data_rows = [
            r for r in rows[1:] if r and r[0] and not r[0].startswith("ACHTUNG")
        ]

        # Find rows for the rental unit with vacant period
        ru_id = self.rentalunits[0].id
        ru_rows = [r for r in data_rows if len(r) > 1 and int(r[1]) == ru_id]

        # Should have two rows: contract and vacant
        self.assertEqual(len(ru_rows), 2)
        self.assertEqual(ru_rows[0][3], str(first_contract.id))
        self.assertEqual(ru_rows[0][6], "30.09.2023")
        self.assertEqual(ru_rows[1][3], "0")
        self.assertEqual(ru_rows[1][4], "LEERSTAND")
        self.assertEqual(ru_rows[1][5], "01.10.2023")
        self.assertEqual(ru_rows[1][6], "30.06.2024")

    def test_nk_total_cost_contract_factor_json_roundtrip(self):
        """Test JSON serialization/deserialization roundtrip."""
        self.configure_test_report_empty()
        report = NkReportGenerator(self.report, True, output_root="/tmp/")
        report.load_rental_units()
        report.load_contracts()
        report.assign_rental_unit_months_to_contracts()

        rows = []
        for i, ru in enumerate(self.rentalunits_for_report):
            rows.append(
                {
                    "rental_unit": ru.id,
                    "contract_id": self.contracts[i].id,
                    "date_from": "01.07.2023",
                    "date_to": "30.06.2024",
                    "factor": str(ru.area),
                }
            )
        csv_path = self._create_contract_factor_csv(rows)

        config = self._create_single_factor_config(report, csv_path)
        cost = NkTotalCostContractFactor(report, config)
        cost.load_input_data()
        cost.split_costs()

        data = cost.to_json()
        self.assertEqual(data["cost_type_id"], "total_contract_factor")
        self.assertIn("measurement_data", data)

        restored = NkCost.from_json(report, data)
        self.assertEqual(restored.cost_type_id, "total_contract_factor")
        self.assertEqual(restored.rental_unit_usage, "contract_factor")
        self.assertEqual(
            restored.total_values[NkCostValueType.COST].amount,
            cost.total_values[NkCostValueType.COST].amount,
        )

        os.unlink(csv_path)

    def test_report_has_template_action(self):
        """Test that the report admin action is present when configured."""
        self.configure_test_report_empty()

        # Without TotalContractFactor costs, action should not be present
        actions = self.report.get_object_actions()
        action_paths = [a["path"] for a in actions]
        self.assertNotIn(
            f"/report/download_contract_factor_template/{self.report.pk}/",
            action_paths,
        )

        # Add a TotalContractFactor cost
        item = self._add_report_item("TestFactor", "TotalContractFactor")
        self._add_input(item, "Betrag", 1000.0)
        self._add_input(item, "Mietobjekte_file", "")
        self._add_input(item, "Mietobjekte_file_headers_rental_unit", "Mietobjekt ID")
        self._add_input(item, "Mietobjekte_file_headers_contract_id", "Vertrag ID")
        self._add_input(item, "Mietobjekte_file_headers_date_from", "Datum von")
        self._add_input(item, "Mietobjekte_file_headers_date_to", "Datum bis")
        self._add_input(item, "Mietobjekte_file_headers_factor", "Factor")

        actions = self.report.get_object_actions()
        action_paths = [a["path"] for a in actions]
        self.assertIn(
            f"/report/download_contract_factor_template/{self.report.pk}/",
            action_paths,
        )
