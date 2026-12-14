from django.test import TestCase

from report.nk.graph import NkGraph


class NkGraphTest(TestCase):
    def test_graph_initializes_with_period_names(self):
        graph = NkGraph("/tmp/test", period_name="2023/2024", previous_period_name="2022/2023")
        self.assertEqual(graph.period_name, "2023/2024")
        self.assertEqual(graph.previous_period_name, "2022/2023")

    def test_graph_defaults(self):
        graph = NkGraph("/tmp/test")
        self.assertEqual(graph.period_name, "Aktuelle Periode")
        self.assertEqual(graph.previous_period_name, "Vorherige Periode")

    def test_create_energy_consumption_graph_structure(self):
        """Test that create_energy_consumption_graph uses context data correctly."""
        import os
        from unittest.mock import patch

        graph = NkGraph("/tmp/test_graph")
        context = {
            "Euer": "Ihr",
            "energy_consumption_data": {
                "Heizung": {"section_normalized": 100.0, "unit_normalized": 80.0},
                "Warmwasser": {"section_normalized": 50.0, "unit_normalized": 60.0},
                "Strom": {"section_normalized": 200.0, "unit_normalized": 150.0},
            },
        }

        with patch("plotly.graph_objects.Figure.write_image") as mock_write:
            mock_write.return_value = None
            # Also patch os.path.isfile to return True so the method completes
            with patch.object(os.path, "isfile", return_value=True):
                result = graph.create_energy_consumption_graph(context)

        self.assertEqual(result, "/tmp/test_graph_energy_graph.pdf")
        mock_write.assert_called_once()

    def test_create_energy_timeseries_graph_with_previous_period(self):
        """Test that timeseries graph includes previous period data."""
        import os
        from unittest.mock import patch

        graph = NkGraph(
            "/tmp/test_ts",
            period_name="2023/2024",
            previous_period_name="2022/2023",
        )
        data = {
            "Heizung": {"prev": {"unit": 1000}, "curr": {"unit": 1200}},
            "Warmwasser": {"prev": {"unit": 500}, "curr": {"unit": 600}},
            "Strom": {"prev": {"unit": 2000}, "curr": {"unit": 1800}},
            "months_prev": 12,
            "months": 12,
        }
        context = {
            "graph_title": "Test Title",
            "graph_label_str": "Ihr",
        }

        with patch("plotly.graph_objects.Figure.write_image") as mock_write:
            with patch.object(os.path, "isfile", return_value=True):
                graph.create_energy_timeseries_graph(data, "/tmp/test_ts_output.pdf", context)

        mock_write.assert_called_once()

    def test_create_energy_timeseries_graph_without_heating(self):
        """Test that timeseries graph works without heating data (e.g. Gewerbe)."""
        import os
        from unittest.mock import patch

        graph = NkGraph("/tmp/test_ts")
        data = {
            "Warmwasser": {"prev": {"unit": 500}, "curr": {"unit": 600}},
            "Strom": {"prev": {"unit": 2000}, "curr": {"unit": 1800}},
            "months_prev": 12,
            "months": 12,
        }
        context = {
            "graph_title": "Test Title",
            "graph_label_str": "Ihr",
        }

        with patch("plotly.graph_objects.Figure.write_image") as mock_write:
            with patch.object(os.path, "isfile", return_value=True):
                graph.create_energy_timeseries_graph(data, "/tmp/test_ts_output.pdf", context)

        mock_write.assert_called_once()

    def test_create_energy_timeseries_graph_empty_data(self):
        """Test that timeseries graph returns early when no data is present."""
        import os
        from unittest.mock import patch

        graph = NkGraph("/tmp/test_ts")
        data = {
            "months_prev": 12,
            "months": 12,
        }
        context = {
            "graph_title": "Test Title",
            "graph_label_str": "Ihr",
        }

        with patch("plotly.graph_objects.Figure.write_image") as mock_write:
            with patch.object(os.path, "isfile", return_value=True):
                graph.create_energy_timeseries_graph(data, "/tmp/test_ts_output.pdf", context)

        # Should return early without calling write_image
        mock_write.assert_not_called()

    def test_create_energy_consumption_graph_skips_missing_category(self):
        """Test that energy consumption graph skips categories with None (missing)."""
        import os
        from unittest.mock import patch

        graph = NkGraph("/tmp/test_graph")
        context = {
            "Euer": "Ihr",
            "energy_consumption_data": {
                "Heizung": {"section_normalized": None, "unit_normalized": None},  # Missing cost
                "Warmwasser": {"section_normalized": 50.0, "unit_normalized": 60.0},
                "Strom": {"section_normalized": 200.0, "unit_normalized": 150.0},
            },
        }

        with patch("plotly.graph_objects.Figure.write_image") as mock_write:
            with patch.object(os.path, "isfile", return_value=True):
                result = graph.create_energy_consumption_graph(context)

        self.assertEqual(result, "/tmp/test_graph_energy_graph.pdf")
        mock_write.assert_called_once()

    def test_create_energy_consumption_graph_includes_zero_data(self):
        """Test that energy consumption graph includes categories with zero measured data."""
        import os
        from unittest.mock import patch

        graph = NkGraph("/tmp/test_graph")
        context = {
            "Euer": "Ihr",
            "energy_consumption_data": {
                "Heizung": {
                    "section_normalized": 100.0,
                    "unit_normalized": 0,
                },  # Exists but zero usage
                "Warmwasser": {"section_normalized": 50.0, "unit_normalized": 60.0},
                "Strom": {"section_normalized": 200.0, "unit_normalized": 150.0},
            },
        }

        with patch("plotly.graph_objects.Figure.write_image") as mock_write:
            with patch.object(os.path, "isfile", return_value=True):
                result = graph.create_energy_consumption_graph(context)

        self.assertEqual(result, "/tmp/test_graph_energy_graph.pdf")
        mock_write.assert_called_once()

    def test_create_energy_consumption_graph_returns_none_when_all_missing(self):
        """Test that energy consumption graph returns None when all categories are missing."""
        import os
        from unittest.mock import patch

        graph = NkGraph("/tmp/test_graph")
        context = {
            "Euer": "Ihr",
            "energy_consumption_data": {
                "Heizung": {"section_normalized": None, "unit_normalized": None},
                "Warmwasser": {"section_normalized": None, "unit_normalized": None},
                "Strom": {"section_normalized": None, "unit_normalized": None},
            },
        }

        with patch("plotly.graph_objects.Figure.write_image") as mock_write:
            with patch.object(os.path, "isfile", return_value=True):
                result = graph.create_energy_consumption_graph(context)

        self.assertIsNone(result)
        mock_write.assert_not_called()

    def test_create_energy_timeseries_graph_only_warmwasser(self):
        """Test that timeseries graph works when only Warmwasser has data."""
        import os
        from unittest.mock import patch

        graph = NkGraph("/tmp/test_ts")
        data = {
            "Warmwasser": {"prev": {"unit": 500}, "curr": {"unit": 600}},
            "months_prev": 12,
            "months": 12,
        }
        context = {
            "graph_title": "Test Title",
            "graph_label_str": "Ihr",
        }

        with patch("plotly.graph_objects.Figure.write_image") as mock_write:
            with patch.object(os.path, "isfile", return_value=True):
                graph.create_energy_timeseries_graph(data, "/tmp/test_ts_output.pdf", context)

        mock_write.assert_called_once()

    def test_create_energy_timeseries_graph_partial_data(self):
        """Test timeseries graph with some categories having only current or only previous data."""
        import os
        from unittest.mock import patch

        graph = NkGraph("/tmp/test_ts")
        data = {
            "Heizung": {"prev": {"unit": 0}, "curr": {"unit": 1200}},  # Only current
            "Warmwasser": {"prev": {"unit": 500}, "curr": {"unit": 0}},  # Only previous
            "Strom": {"prev": {"unit": 0}, "curr": {"unit": 0}},  # Neither
            "months_prev": 12,
            "months": 12,
        }
        context = {
            "graph_title": "Test Title",
            "graph_label_str": "Ihr",
        }

        with patch("plotly.graph_objects.Figure.write_image") as mock_write:
            with patch.object(os.path, "isfile", return_value=True):
                graph.create_energy_timeseries_graph(data, "/tmp/test_ts_output.pdf", context)

        mock_write.assert_called_once()
        # Should include Heizung and Warmwasser but not Strom
