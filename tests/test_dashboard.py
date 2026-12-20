"""Tests for Module 10: SmartWaste Streamlit Dashboard."""

from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest

from dashboard.service import SmartWasteDashboardService

DASHBOARD_DIR = Path(__file__).resolve().parent.parent / "dashboard"


class TestSmartWasteDashboardService(unittest.TestCase):
    """Verify SmartWasteDashboardService orchestrates existing services."""

    def setUp(self) -> None:
        self.service = SmartWasteDashboardService(seed=42)

    def test_initial_main_metrics_and_bin_monitoring(self) -> None:
        """Verify initial KPIs and bin monitoring rows."""
        metrics = self.service.get_main_metrics()
        self.assertEqual(metrics["total_bins"], 5)
        self.assertEqual(metrics["available_vehicles"], 2)
        self.assertEqual(metrics["total_waste_collected_kg"], 0.0)
        self.assertEqual(metrics["fuel_consumed_per_ton"], 0.0)

        bins = self.service.get_bin_monitoring_data()
        self.assertEqual(len(bins), 5)
        self.assertIn("fill_percentage", bins[0])
        self.assertIn("collection_requested", bins[0])

    def test_full_simulation_lifecycle_and_reset(self) -> None:
        """Test sensor cycle -> simulation -> breakdown -> process waste -> reset."""
        cycle = self.service.generate_new_sensor_readings()
        self.assertGreater(len(cycle["requests_sent"]), 0)
        self.assertGreater(
            self.service.get_main_metrics()["pending_collection_requests"], 0
        )

        sim_out = self.service.run_simulation()
        self.assertIsNotNone(sim_out["simulation"])
        metrics = self.service.get_main_metrics()
        self.assertGreater(metrics["total_waste_collected_kg"], 0.0)
        self.assertGreater(metrics["total_fuel_consumed_liters"], 0.0)
        self.assertGreater(metrics["fuel_consumed_per_ton"], 0.0)

        # Fleet management data
        fleet = self.service.get_fleet_management_data()
        self.assertEqual(len(fleet["vehicles"]), 2)
        self.assertGreater(fleet["total_simulated_fuel_liters"], 0.0)

        # Performance comparison (optimised vs baseline)
        perf = self.service.get_performance_data()
        self.assertGreater(perf["baseline"]["distance_travelled_km"], 0.0)
        self.assertGreaterEqual(
            perf["baseline"]["distance_travelled_km"],
            perf["optimised"]["distance_travelled_km"],
        )

        # Process waste
        diversion = self.service.process_waste()
        self.assertGreater(diversion["total_collected_kg"], 0.0)
        div_data = self.service.get_landfill_diversion_data()
        self.assertGreater(div_data["diversion_percentage"], 0.0)

        # Vehicle breakdown
        breakdown = self.service.simulate_vehicle_breakdown("VEH-001")
        self.assertEqual(breakdown["vehicle_id"], "VEH-001")
        self.assertEqual(
            self.service.get_main_metrics()["available_vehicles"], 1
        )

        # Reset simulation
        self.service.reset_simulation()
        reset_metrics = self.service.get_main_metrics()
        self.assertEqual(reset_metrics["available_vehicles"], 2)
        self.assertEqual(reset_metrics["total_waste_collected_kg"], 0.0)
        self.assertEqual(reset_metrics["pending_collection_requests"], 0)

    def test_citizen_complaint_submission(self) -> None:
        """Verify citizen complaint invokes workflow and records extraction/validation."""
        result = self.service.submit_citizen_complaint(
            "The bin at the Bus Station is overflowing, please collect urgently!"
        )
        self.assertIn("extracted_report", result)
        self.assertIn("validation_result", result)
        self.assertTrue(result["is_valid"])

    def test_citizen_clarification_conversation_flow(self) -> None:
        """Verify multi-turn clarification conversation updates state and messages."""
        first = self.service.submit_citizen_complaint(
            "Something looks weird over there."
        )
        self.assertEqual(first["status"], "needs_clarification")
        self.assertTrue(self.service.awaiting_clarification)
        self.assertEqual(len(self.service.citizen_conversation), 2)
        self.assertEqual(
            self.service.citizen_conversation[1]["content"],
            "Could you please clarify?\n"
            "- Where did you notice the issue?\n"
            "- What exactly is happening?",
        )

        second = self.service.submit_citizen_complaint(
            "At the bus station. Garbage is overflowing."
        )
        self.assertTrue(second["is_valid"])
        self.assertFalse(self.service.awaiting_clarification)
        self.assertEqual(len(self.service.citizen_conversation), 4)
        self.assertEqual(
            self.service.citizen_conversation[3]["content"],
            "Report understood\nBus Station → Overflowing bin → Collection request.",
        )

        self.service.clear_citizen_conversation()
        self.assertEqual(self.service.citizen_conversation, [])


class TestStreamlitPagesRender(unittest.TestCase):
    """Verify Streamlit main app and all four pages render without errors."""

    def test_main_app_renders_and_runs_simulation(self) -> None:
        at = AppTest.from_file(str(DASHBOARD_DIR / "app.py"), default_timeout=15)
        at.run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.metric), 7)

        # Click "Run simulation" in the sidebar
        run_btn = next(b for b in at.sidebar.button if b.label == "Run simulation")
        run_btn.click().run()
        self.assertFalse(at.exception)
        # Total waste collected should now be non-zero
        self.assertNotEqual(at.metric[4].value, "0.0")

    def test_bin_monitoring_page_renders(self) -> None:
        at = AppTest.from_file(
            str(DASHBOARD_DIR / "pages" / "1_Bin_Monitoring.py"),
            default_timeout=15,
        )
        at.run()
        self.assertFalse(at.exception)

    def test_fleet_management_page_renders(self) -> None:
        at = AppTest.from_file(
            str(DASHBOARD_DIR / "pages" / "2_Fleet_Management.py"),
            default_timeout=15,
        )
        at.run()
        self.assertFalse(at.exception)

    def test_landfill_diversion_page_renders(self) -> None:
        at = AppTest.from_file(
            str(DASHBOARD_DIR / "pages" / "3_Landfill_Diversion.py"),
            default_timeout=15,
        )
        at.run()
        self.assertFalse(at.exception)

    def test_performance_page_renders(self) -> None:
        at = AppTest.from_file(
            str(DASHBOARD_DIR / "pages" / "4_Performance.py"),
            default_timeout=15,
        )
        at.run()
        self.assertFalse(at.exception)


if __name__ == "__main__":
    unittest.main()
