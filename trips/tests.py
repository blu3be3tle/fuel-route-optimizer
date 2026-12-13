
from rest_framework.test import APITestCase
from unittest.mock import patch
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


class OptimizeTripAPITests(APITestCase):

    @patch("trips.views.optimize_fuel_stops")
    @patch("trips.views.match_route_stations")
    @patch("trips.views.GeoapifyPlacesClient")
    @patch("trips.views.OpenRouteServiceClient")
    @patch("trips.views.GeoapifyClient")
    def test_successful_trip_optimization(
        self,
        mock_geocoder,
        mock_route_client,
        mock_places_client,
        mock_matching,
        mock_optimizer,
    ):
        mock_geocoder.return_value.geocode_location.side_effect = [
            {
                "latitude": 40.7128,
                "longitude": -74.0060,
                "formatted": "New York, NY",
            },
            {
                "latitude": 42.3601,
                "longitude": -71.0589,
                "formatted": "Boston, MA",
            },
        ]

        mock_route_client.return_value.get_route.return_value = {
            "geometry": {
                "type": "LineString",
                "coordinates": [
                    [-74.0060, 40.7128],
                    [-71.0589, 42.3601],
                ],
            },
            "distance_meters": 343800,
            "duration_seconds": 15000,
        }

        mock_places_client.return_value.find_fuel_stations.return_value = [
            {"type": "Feature"},
            {"type": "Feature"},
        ]

        mock_matching.return_value = []

        mock_optimizer.return_value = {
            "distance_miles": 213.65,
            "fuel_economy_mpg": 10,
            "max_range_miles": 500,
            "tank_capacity_gallons": 50,
            "starting_fuel": "full",
            "estimated_fuel_consumed_gallons": 21.37,
            "estimated_fuel_cost": 86.82,
            "fuel_stops": [],
            "actual_refuelling_cost": 0,
        }

        response = self.client.post(
            "/api/trips/optimize/",
            {
                "start": "New York, NY",
                "destination": "Boston, MA",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["stations_discovered"], 2)
        self.assertEqual(response.data["verified_price_matches"], 0)
        self.assertEqual(response.data["fuel"]["fuel_stops"], [])

    def test_missing_start_is_rejected(self):
        response = self.client.post(
            "/api/trips/optimize/",
            {"destination": "Boston, MA"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_missing_destination_is_rejected(self):
        response = self.client.post(
            "/api/trips/optimize/",
            {"start": "New York, NY"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_blank_location_is_rejected(self):
        response = self.client.post(
            "/api/trips/optimize/",
            {
                "start": "   ",
                "destination": "Boston, MA",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    @patch("trips.views.GeoapifyClient")
    def test_geocoding_failure_returns_validation_error(
        self,
        mock_geocoder,
    ):
        mock_geocoder.return_value.geocode_location.side_effect = (
            ValueError("Location not found.")
        )

        response = self.client.post(
            "/api/trips/optimize/",
            {
                "start": "Invalid location",
                "destination": "Boston, MA",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
