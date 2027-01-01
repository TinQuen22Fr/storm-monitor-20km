"""Offline checks: awareness_type mapping, unknown codes, areas without geocode."""
import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import vigilance as v  # noqa: E402


def feed(code, level, *areas):
    return {"warnings": [{"alert": {"info": [{
        "language": "fr-FR",
        "area": list(areas),
        "parameter": [
            {"valueName": "awareness_level", "value": f"{level}; x"},
            {"valueName": "awareness_type", "value": f"{code}; x"},
        ],
    }]}}]}


GIRONDE = {"areaDesc": "Gironde", "geocode": [{"valueName": "NUTS3", "value": "FR612"}]}


def full(fr, ad=None):
    with patch.object(v, "_fetch_meteoalarm", AsyncMock(return_value=fr)), \
         patch.object(v, "_fetch_meteoalarm_andorra", AsyncMock(return_value=ad or {"warnings": []})):
        return {a["id"]: a for a in asyncio.run(v.compute_full_france_vigilance())["areas"]}


class TestExtraction(unittest.TestCase):
    def test_flood_codes(self):
        for code in ("12", "13"):
            data = feed(code, 4, GIRONDE)
            self.assertEqual(v._extract_dept_alerts(data, "FR612")["pluie"]["level"], 4)
            self.assertEqual(full(data)["33"]["max_level"], 4)

    def test_area_without_geocode(self):
        data = feed("7", 3, {"areaDesc": "Côtes d'Armor"}, {"areaDesc": "Loire"})
        self.assertEqual(v._extract_dept_alerts(data, "FR521")["vagues-submersion"]["level"], 3)
        areas = full(data)
        self.assertEqual({i for i, a in areas.items() if a["max_level"] == 3}, {"22", "42"})

    def test_unknown_code_counts_and_warns_once(self):
        v._warned_types.clear()
        data = feed("99", 3, GIRONDE)
        with self.assertLogs(v.logger, "WARNING") as logs:
            areas = full(data, data)
            with patch.object(v, "_fetch_meteoalarm", AsyncMock(return_value=data)):
                point = asyncio.run(v.compute_vigilance_for_point(44.84, -0.58))
        self.assertEqual(len(logs.records), 1)
        for entry in (areas["33"], areas["AD"], point["departements"][0]):
            self.assertEqual(entry["max_level"], 3)
            self.assertTrue(all(p["level"] == 1 for p in entry["phenomena"]))


if __name__ == "__main__":
    unittest.main()
