
from types import SimpleNamespace

from django.test import SimpleTestCase

from stations.services.matching import (
    compare_station_to_place,
    haversine_meters,
    names_match,
    normalize_name,
)


def make_station(name="PILOT TRAVEL CENTERS #222",
                 latitude=42.0, longitude=-72.0):
    return SimpleNamespace(
        name=name,
        latitude=latitude,
        longitude=longitude,
    )


def make_feature(name="Pilot", latitude=42.0, longitude=-72.0):
    return {
        "type": "Feature",
        "properties": {
            "name": name,
            "formatted": "Test address",
        },
        "geometry": {
            "type": "Point",
            "coordinates": [longitude, latitude],
        },
    }


class StationMatchingTests(SimpleTestCase):

    def test_normalize_name_removes_generic_words(self):
        tokens = normalize_name("PILOT TRAVEL CENTERS #222")

        self.assertEqual(tokens, {"pilot"})

    def test_matching_business_names(self):
        self.assertTrue(
            names_match("PILOT TRAVEL CENTERS #222", "Pilot")
        )

    def test_different_business_names_do_not_match(self):
        self.assertFalse(
            names_match("ALLTOWN MARKETS #839", "Mobil")
        )

    def test_empty_names_do_not_match(self):
        self.assertFalse(names_match("", "Pilot"))

    def test_haversine_same_location_is_zero(self):
        distance = haversine_meters(42.0, -72.0, 42.0, -72.0)

        self.assertEqual(distance, 0)

    def test_station_within_100m_is_verified(self):
        result = compare_station_to_place(
            make_station(),
            make_feature(),
        )

        self.assertEqual(result["status"], "verified")

    def test_station_between_100_and_300m_needs_review(self):
        result = compare_station_to_place(
            make_station(),
            make_feature(latitude=42.0018),
        )

        self.assertEqual(result["status"], "review")

    def test_station_beyond_300m_is_rejected(self):
        result = compare_station_to_place(
            make_station(),
            make_feature(latitude=42.009),
        )

        self.assertEqual(result["status"], "rejected")

    def test_different_business_identity_is_rejected(self):
        result = compare_station_to_place(
            make_station(),
            make_feature(name="Mobil"),
        )

        self.assertEqual(result["status"], "rejected")

    def test_missing_coordinates_are_rejected(self):
        result = compare_station_to_place(
            make_station(latitude=None),
            make_feature(),
        )

        self.assertEqual(result["status"], "rejected")
