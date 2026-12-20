"""Tests for Module 8: Landfill Diversion Agent."""

import unittest

from agents import (
    DestinationFacility,
    LandfillDiversionAgent,
    WasteCategory,
    build_default_facility_policies,
)
from communication import AgentMessage, MessageBus, MessageType
from models import Waste, WasteType


class TestLandfillDiversionAgent(unittest.TestCase):
    """Verify waste categorization, facility rules, mass balance, and diversion."""

    def setUp(self) -> None:
        self.bus = MessageBus()
        self.agent = LandfillDiversionAgent(message_bus=self.bus)

    def test_mixed_waste_load_diverts_from_landfill_and_balances_mass(self) -> None:
        """Mixed clean load routes organic->compost, recyclables->recycle, other->landfill."""
        mixed_load = [
            {"category": "organic", "weight_kg": 90.0, "source_bin_id": "BIN-001"},
            {"category": "plastic", "weight_kg": 25.0, "source_bin_id": "BIN-003"},
            {"category": "paper", "weight_kg": 20.0, "source_bin_id": "BIN-003"},
            {"category": "metal", "weight_kg": 10.0, "source_bin_id": "BIN-003"},
            {"category": "glass", "weight_kg": 15.0, "source_bin_id": "BIN-003"},
            {"category": "other", "weight_kg": 30.0, "source_bin_id": "BIN-004"},
        ]

        report = self.agent.process_collected_waste(mixed_load)

        self.assertEqual(report["total_collected_kg"], 190.0)
        self.assertEqual(report["composted_kg"], 90.0)
        self.assertEqual(report["recycled_kg"], 70.0)
        self.assertEqual(report["landfill_kg"], 30.0)
        self.assertEqual(
            report["recycled_kg"] + report["composted_kg"] + report["landfill_kg"],
            report["total_collected_kg"],
        )
        # 160 / 190 = 84.21% diverted from landfill
        self.assertAlmostEqual(report["diversion_rate_pct"], 84.21, places=2)
        self.assertEqual(report["rejected_destinations"], [])
        self.assertTrue(report["report_published"])

        dashboard_msgs = self.bus.receive("WasteDashboard", MessageType.INFORM)
        self.assertEqual(len(dashboard_msgs), 1)
        self.assertEqual(dashboard_msgs[0].data["total_collected_kg"], 190.0)

    def test_contaminated_waste_rejected_and_routed_to_landfill(self) -> None:
        """Contaminated organic or plastic waste is rejected and sent to landfill."""
        load = [
            {"category": "organic", "weight_kg": 40.0, "contaminated": True},
            {"category": "plastic", "weight_kg": 20.0, "contaminated": True},
            {"category": "paper", "weight_kg": 30.0, "contaminated": False},
        ]

        report = self.agent.process_collected_waste(load)

        self.assertEqual(report["total_collected_kg"], 90.0)
        self.assertEqual(report["composted_kg"], 0.0)
        self.assertEqual(report["recycled_kg"], 30.0)
        self.assertEqual(report["landfill_kg"], 60.0)
        self.assertEqual(len(report["rejected_destinations"]), 2)
        rejected_by = {r["rejected_by"] for r in report["rejected_destinations"]}
        self.assertEqual(
            rejected_by,
            {
                DestinationFacility.COMPOSTING.value,
                DestinationFacility.RECYCLING.value,
            },
        )

    def test_closed_or_unsupported_facility_rejects_to_landfill(self) -> None:
        """Closed composting facility or glass-excluded recycling diverts safely."""
        policies = build_default_facility_policies()
        policies[DestinationFacility.COMPOSTING].is_open = False
        policies[DestinationFacility.RECYCLING].accepted_categories.discard(
            WasteCategory.GLASS
        )

        agent = LandfillDiversionAgent(
            message_bus=self.bus,
            facility_policies=policies,
        )
        load = [
            {"category": "organic", "weight_kg": 50.0},
            {"category": "glass", "weight_kg": 25.0},
            {"category": "metal", "weight_kg": 25.0},
        ]

        report = agent.process_collected_waste(load)

        self.assertEqual(report["total_collected_kg"], 100.0)
        self.assertEqual(report["composted_kg"], 0.0)
        self.assertEqual(report["recycled_kg"], 25.0)
        self.assertEqual(report["landfill_kg"], 75.0)
        self.assertEqual(len(report["rejected_destinations"]), 2)

    def test_facility_capacity_limit_splits_overflow_to_landfill(self) -> None:
        """Recycling facility capacity cap diverts overflow while preserving mass."""
        policies = build_default_facility_policies()
        policies[DestinationFacility.RECYCLING].max_capacity_kg = 50.0

        agent = LandfillDiversionAgent(facility_policies=policies)
        report = agent.process_collected_waste(
            [{"category": "plastic", "weight_kg": 80.0}]
        )

        self.assertEqual(report["total_collected_kg"], 80.0)
        self.assertEqual(report["recycled_kg"], 50.0)
        self.assertEqual(report["landfill_kg"], 30.0)
        self.assertEqual(len(report["rejected_destinations"]), 1)
        self.assertIn(
            "maximum capacity", report["rejected_destinations"][0]["reason"]
        )

    def test_receive_via_message_bus_and_waste_models(self) -> None:
        """Agent ingests MessageBus payloads and Waste domain objects."""
        self.bus.publish(
            AgentMessage(
                sender="VEH-001",
                receiver="LandfillDiversionAgent",
                message_type=MessageType.INFORM,
                data={
                    "waste_items": [
                        {
                            "source_bin_id": "BIN-003",
                            "composition": {"plastic": 30.0, "paper": 20.0, "residual": 10.0},
                        }
                    ]
                },
            )
        )
        haz_waste = Waste(
            waste_id="W-002",
            waste_type=WasteType.HAZARDOUS,
            weight_kg=60.0,
            source_bin_id="BIN-002",
        )

        report = self.agent.process_collected_waste([haz_waste])

        self.assertEqual(report["total_collected_kg"], 120.0)
        self.assertEqual(report["recycled_kg"], 50.0)
        self.assertEqual(report["landfill_kg"], 70.0)
        self.assertEqual(report["composted_kg"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
