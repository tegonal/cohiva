import report.tests.data as testdata

from .base import NkReportTestCase


class NKConfigTest(NkReportTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        testdata.create_nk_data(cls)

    def test_handle_empty_config_strings(self):
        """Empty string in ReportInputData should be considered as a missing config option."""
        self.configure_test_report_empty()
        item = self._add_report_item(
            "Test-Item",
            "Standard",
        )
        self._add_input(item, "billing_group", "")
        self._add_input(item, "Betrag", 0.0)
        cost_config = self.report.get_report_config()
        billing_group = cost_config[1].item_config.config.get("billing_group", "missing")
        amount = cost_config[1].item_config.config.get("Betrag", "missing")
        self.assertEqual(billing_group, "missing")
        self.assertEqual(amount, 0.0)
