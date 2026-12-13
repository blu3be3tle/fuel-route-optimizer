
from decimal import Decimal
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from trips.services.optimizer import optimize_fuel_stops


def make_station(opis_id, longitude, price="4.00"):
    return SimpleNamespace(
        opis_id=opis_id,
        name=f"Station {opis_id}",
        city="Test City",
        state="NY",
        latitude=0.0,
        longitude=longitude,
        retail_price=Decimal(price),
    )


def make_route(distance_miles):

    coordinates = []
    longitude = 0.0

    while longitude < distance_miles / 69.0:
        coordinates.append([longitude, 0.0])
        longitude += 1.0

    coordinates.append([distance_miles / 69.0, 0.0])

    return {
        "geometry": {
            "type": "LineString",
            "coordinates": coordinates,
        },
        "distance_meters": distance_miles * 1609.344,
    }


class FuelOptimizerTests(SimpleTestCase):

    def test_short_route_requires_no_fuel_stop(self):
        result = optimize_fuel_stops(
            make_route(200),
            [],
        )

        self.assertEqual(result["fuel_stops"], [])
        self.assertEqual(result["estimated_fuel_consumed_gallons"], 20.0)

    def test_long_route_selects_reachable_station(self):
        station = make_station(101, longitude=6.0)

        result = optimize_fuel_stops(
            make_route(600),
            [{"station": station}],
        )

        self.assertEqual(len(result["fuel_stops"]), 1)
        self.assertEqual(result["fuel_stops"][0]["station_id"], 101)

    def test_route_fails_when_no_station_is_reachable(self):
        with self.assertRaises(ValidationError):
            optimize_fuel_stops(
                make_route(600),
                [],
            )

    def test_rejects_non_positive_range(self):
        with self.assertRaises(ValidationError):
            optimize_fuel_stops(
                make_route(200),
                [],
                max_range_miles=0,
            )

    def test_rejects_non_positive_mpg(self):
        with self.assertRaises(ValidationError):
            optimize_fuel_stops(
                make_route(200),
                [],
                mpg=0,
            )
