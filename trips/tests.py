
from rest_framework.test import APITestCase
from unittest.mock import patch
from decimal import Decimal
from types import SimpleNamespace

from config.exceptions import ExternalProviderError, ProviderConfigurationError
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from trips.services.optimizer import haversine_miles, optimize_fuel_stops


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
        station = make_station(101, longitude=6.0, price="4.00")

        result = optimize_fuel_stops(
            make_route(600),
            [{"station": station}],
        )

        self.assertEqual(len(result["fuel_stops"]), 1)
        self.assertEqual(result["fuel_stops"][0]["station_id"], 101)

        self.assertAlmostEqual(
            result["fuel_stops"][0]["gallons_purchased"],
            10.0,
            delta=0.2,
        )

        self.assertAlmostEqual(
            result["projected_refuelling_cost"],
            40.0,
            delta=1.0,
        )

    def test_route_fails_when_no_station_is_reachable(self):
        with self.assertRaises(ValidationError):
            optimize_fuel_stops(
                make_route(600),
                [],
            )

    def test_station_exactly_at_maximum_range_is_reachable(self):
        station = make_station(111, longitude=6.0, price="4.00")
        exact_range = haversine_miles(0.0, 0.0, 0.0, 6.0)
        result = optimize_fuel_stops(
            make_route(600), [{"station": station}],
            max_range_miles=exact_range,
        )
        self.assertEqual([s["station_id"]
                         for s in result["fuel_stops"]], [111])

    def test_equal_price_stations_use_furthest_reachable_station(self):
        near = make_station(112, longitude=4.0, price="4.00")
        far = make_station(113, longitude=6.0, price="4.00")
        result = optimize_fuel_stops(make_route(600), [
            {"station": near}, {"station": far},
        ])
        self.assertEqual([s["station_id"]
                         for s in result["fuel_stops"]], [113])

    def test_destination_reachable_after_partial_purchase(self):
        station = make_station(114, longitude=6.0, price="4.00")
        result = optimize_fuel_stops(make_route(600), [{"station": station}])
        stop = result["fuel_stops"][0]
        distance_after_stop = result["distance_miles"] - \
            stop["route_position_miles"]
        fuel_on_arrival = (
            result["max_range_miles"] - stop["route_position_miles"]) / result["fuel_economy_mpg"]
        self.assertLess(stop["gallons_purchased"],
                        result["tank_capacity_gallons"])
        self.assertGreaterEqual(
            fuel_on_arrival + stop["gallons_purchased"],
            distance_after_stop / result["fuel_economy_mpg"],
        )

    def test_fuel_cost_fields_have_distinct_meanings(self):
        station = make_station(115, longitude=6.0, price="4.00")
        result = optimize_fuel_stops(make_route(600), [{"station": station}])
        self.assertAlmostEqual(
            result["estimated_fuel_cost"], 240.0, delta=0.02)
        self.assertAlmostEqual(
            result["projected_refuelling_cost"], 40.0, delta=0.02)

    def test_estimated_fuel_cost_is_unavailable_without_verified_prices(self):
        result = optimize_fuel_stops(make_route(200), [])
        self.assertIsNone(result["estimated_fuel_cost"])

    def test_cheaper_intermediate_target_is_not_skipped(self):
        pricey = make_station(201, longitude=6.0, price="5.00")
        cheap_target = make_station(202, longitude=9.0, price="2.00")
        beyond = make_station(203, longitude=12.0, price="4.00")
        result = optimize_fuel_stops(make_route(1250), [
            {"station": pricey}, {"station": cheap_target}, {"station": beyond},
        ])
        ids = [stop["station_id"] for stop in result["fuel_stops"]]
        self.assertIn(202, ids)
        self.assertLess(ids.index(202), ids.index(203))

    def test_nearer_cheaper_station_considered_before_farther_expensive(self):
        near = make_station(211, longitude=4.0, price="2.00")
        far = make_station(212, longitude=6.0, price="5.00")
        result = optimize_fuel_stops(make_route(800), [
            {"station": near}, {"station": far},
        ])
        self.assertEqual(result["fuel_stops"][0]["station_id"], 211)

    def test_full_stop_sequence_price_attribution_and_cost_sum(self):
        stations = [make_station(i, longitude=x, price=p) for i, x, p in [
            (221, 6.0, "5.00"), (222, 9.0, "2.00"),
            (223, 15.0, "4.00"), (224, 21.0, "4.00")
        ]]
        result = optimize_fuel_stops(make_route(1650),
                                     [{"station": s} for s in stations])
        stops = result["fuel_stops"]
        self.assertEqual([s["station_id"]
                         for s in stops], [221, 222, 223, 224])
        expected_prices = {s.opis_id: float(s.retail_price) for s in stations}
        for stop in stops:
            self.assertEqual(stop["price_per_gallon"],
                             expected_prices[stop["station_id"]])
            self.assertAlmostEqual(stop["purchase_cost"],
                                   stop["gallons_purchased"] *
                                   stop["price_per_gallon"],
                                   delta=0.02)
            self.assertLessEqual(stop["gallons_purchased"], 50)
        self.assertAlmostEqual(result["projected_refuelling_cost"],
                               sum(s["purchase_cost"] for s in stops), delta=0.02)

    def test_unreachable_cheaper_station_is_not_used(self):
        station = make_station(203, longitude=6.0, price="4.00")
        unreachable = make_station(204, longitude=15.0, price="1.00")
        result = optimize_fuel_stops(make_route(900), [
            {"station": station}, {"station": unreachable},
        ])
        self.assertTrue(result["fuel_stops"])
        self.assertNotEqual(result["fuel_stops"][0]["station_id"], 204)

    def test_multiple_stops_on_long_route(self):
        stations = [make_station(i, longitude=x) for i, x in
                    [(301, 6.0), (302, 12.0), (303, 18.0)]]
        result = optimize_fuel_stops(make_route(1400),
                                     [{"station": s} for s in stations])
        self.assertGreaterEqual(len(result["fuel_stops"]), 2)

    def test_purchase_is_partial_and_within_capacity(self):
        station = make_station(401, longitude=6.0)
        result = optimize_fuel_stops(make_route(600), [{"station": station}])
        stop = result["fuel_stops"][0]
        self.assertLess(stop["gallons_purchased"], 50)
        self.assertAlmostEqual(stop["gallons_purchased"], 10.0, delta=0.2)

    def test_rejects_invalid_geometry(self):
        with self.assertRaises(ValidationError):
            optimize_fuel_stops({"geometry": {"type": "Point", "coordinates": []},
                                 "distance_meters": 1000}, [])
        with self.assertRaises(ValidationError):
            optimize_fuel_stops({"geometry": {"type": "LineString", "coordinates": [[0, 0]]},
                                 "distance_meters": 1000}, [])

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

    @patch("trips.views.GeoapifyClient", side_effect=ProviderConfigurationError())
    def test_missing_provider_configuration_returns_503(self, mock_geocoder):
        response = self.client.post(
            "/api/trips/optimize/",
            {"start": "New York, NY", "destination": "Boston, MA"},
            format="json",
        )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.data["detail"], "Trip service configuration is incomplete.")

    @patch("trips.views.GeoapifyClient")
    def test_external_provider_failure_returns_502(self, mock_geocoder):
        mock_geocoder.return_value.geocode_location.side_effect = ExternalProviderError()
        response = self.client.post(
            "/api/trips/optimize/",
            {"start": "New York, NY", "destination": "Boston, MA"},
            format="json",
        )
        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.data["detail"],
            "An external mapping or routing provider failed.",
        )

    def test_invalid_client_input_returns_400_without_provider_calls(self):
        with patch("trips.views.GeoapifyClient") as mock_geocoder:
            response = self.client.post(
                "/api/trips/optimize/",
                {"start": " ", "destination": "Boston, MA"},
                format="json",
            )
        self.assertEqual(response.status_code, 400)
        mock_geocoder.assert_not_called()

    @patch("trips.views.optimize_fuel_stops", side_effect=ValidationError(
        "Insufficient verified fuel stations to complete route."))
    @patch("trips.views.match_route_stations", return_value=[])
    @patch("trips.views.GeoapifyPlacesClient")
    @patch("trips.views.OpenRouteServiceClient")
    @patch("trips.views.GeoapifyClient")
    def test_optimizer_validation_error_is_not_hidden_as_server_error(
        self, mock_geocoder, mock_route, mock_places, mock_matching,
        mock_optimizer,
    ):
        mock_geocoder.return_value.geocode_location.side_effect = [
            {"latitude": 40.7, "longitude": -74.0},
            {"latitude": 42.3, "longitude": -71.0},
        ]
        mock_route.return_value.get_route.return_value = {
            "geometry": {"type": "LineString", "coordinates": [
                [-74.0, 40.7], [-71.0, 42.3],
            ]},
            "distance_meters": 343800,
            "duration_seconds": 15000,
        }

        response = self.client.post(
            "/api/trips/optimize/",
            {"start": "New York, NY", "destination": "Boston, MA"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.data["detail"],
            "Insufficient verified fuel stations to complete route.",
        )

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

        original_geometry = {
            "type": "LineString",
            "coordinates": [
                [-74.0060 + i * 0.0001, 40.7128 + (i % 2) * 0.0001]
                for i in range(20_000)
            ],
        }
        route_response = {
            "geometry": original_geometry,
            "distance_meters": 343800,
            "duration_seconds": 15000,
        }
        mock_route_client.return_value.get_route.return_value = route_response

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
            "projected_refuelling_cost": 0,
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
        self.assertIs(
            mock_places_client.return_value.find_fuel_stations.call_args.args[0],
            original_geometry,
        )
        self.assertIs(
            mock_optimizer.call_args.args[0]["geometry"], original_geometry)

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
