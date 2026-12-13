
from types import SimpleNamespace
from io import StringIO
from unittest.mock import Mock, patch

from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from stations.services.matching import (
    compare_station_to_place,
    haversine_meters,
    names_match,
    normalize_name,
)
from stations.services.geocoding import GeoapifyClient
from stations.models import FuelStation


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
        result = compare_station_to_place(make_station(), make_feature(name="Mobil"))
        self.assertEqual(result["status"], "rejected")

    def test_missing_coordinates_are_rejected(self):
        result = compare_station_to_place(make_station(latitude=None), make_feature())
        self.assertEqual(result["status"], "rejected")


@override_settings(GEOAPIFY_API_KEY="test-api-key")
class GeoapifyStationGeocodingTests(SimpleTestCase):

    def setUp(self):
        self.client = GeoapifyClient()
        self.station = SimpleNamespace(
            name="PILOT TRAVEL CENTER #12",
            address="I-90 Exit 12",
            city="Albany",
            state="NY",
        )

    def _result(self, *, lat=42.65, lon=-73.75, name="Pilot", confidence=0.9,
                formatted="Pilot, Albany, NY"):
        return {
            "country_code": "us", "state_code": "NY", "city": "Albany",
            "name": name, "lat": lat, "lon": lon, "formatted": formatted,
            "result_type": "amenity", "rank": {"confidence": confidence},
        }

    def test_geocoded_coordinates_remain_review_and_use_address(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": [self._result()]}
        with patch.object(self.client.session, "get", return_value=response) as get:
            result = self.client.geocode_station(self.station)
        self.assertEqual(result["status"], "review")
        self.assertEqual((result["latitude"], result["longitude"]), (42.65, -73.75))
        self.assertFalse(result["ambiguous"])
        self.assertNotIn("street", get.call_args.kwargs["params"])

    def test_conventional_address_is_sent_as_street_context(self):
        self.station.address = "123 Main Street"
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": [self._result()]}
        with patch.object(self.client.session, "get", return_value=response) as get:
            self.client.geocode_station(self.station)
        self.assertEqual(get.call_args.kwargs["params"]["street"], "123 Main Street")

    def test_identity_mismatch_is_explained(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": [self._result(name="Mobil")]}
        with patch.object(self.client.session, "get", return_value=response):
            result = self.client.geocode_station(self.station)
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["reason"], "identity_mismatch")

    def test_state_mismatch_is_explained(self):
        response = Mock()
        response.raise_for_status.return_value = None
        wrong_state = self._result()
        wrong_state["state_code"] = "MA"
        response.json.return_value = {"results": [wrong_state]}
        with patch.object(self.client.session, "get", return_value=response):
            result = self.client.geocode_station(self.station)
        self.assertEqual(result["reason"], "state_mismatch")

    def test_no_result_is_explained(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": []}
        with patch.object(self.client.session, "get", return_value=response):
            result = self.client.geocode_station(self.station)
        self.assertEqual(result["reason"], "no_result")

    def test_equally_ranked_distinct_candidates_are_ambiguous(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": [
            self._result(lon=-73.75), self._result(lon=-73.76, formatted="Other Pilot"),
        ]}
        with patch.object(self.client.session, "get", return_value=response):
            result = self.client.geocode_station(self.station)
        self.assertEqual(result["status"], "review")
        self.assertTrue(result["ambiguous"])
        self.assertIsNone(result["latitude"])
        self.assertIsNone(result["longitude"])

    def test_invalid_coordinates_are_rejected(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": [self._result(lat=95)]}
        with patch.object(self.client.session, "get", return_value=response):
            result = self.client.geocode_station(self.station)
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["invalid_coordinate_candidates"], 1)
        self.assertIsNone(result["latitude"])


class GeocodeStationsCommandTests(TestCase):

    def create_station(self, opis_id, *, state="NY", address="I-90 Exit 12",
                       name="PILOT TRAVEL CENTER #12", **kwargs):
        return FuelStation.objects.create(
            opis_id=opis_id, name=name, address=address, city="Albany", state=state,
            retail_price="3.5000", min_observed_price="3.5000",
            max_observed_price="3.5000", **kwargs,
        )

    @patch("stations.management.commands.geocode_stations.GeoapifyClient")
    def test_dry_run_filters_and_prioritizes_without_api_calls(self, client_class):
        full_address = self.create_station(1, address="I-90 Exit 12")
        no_address = self.create_station(2, address="")
        other_state = self.create_station(3, state="MA")
        output = StringIO()
        call_command("geocode_stations", "--state", "NY", "--limit", "10", stdout=output)
        self.assertIn("API calls: 0; dry run", output.getvalue())
        listed = [line for line in output.getvalue().splitlines() if " | " in line]
        self.assertTrue(listed[0].startswith(f"[1/2] {full_address.opis_id} |"))
        self.assertTrue(listed[1].startswith(f"[2/2] {no_address.opis_id} |"))
        self.assertNotIn(str(other_state.opis_id), output.getvalue())
        client_class.assert_not_called()

    @override_settings(GEOAPIFY_API_KEY="test-api-key")
    @patch("stations.management.commands.geocode_stations.GeoapifyClient")
    def test_execute_saves_review_coordinates_and_caches_result(self, client_class):
        station = self.create_station(10)
        client_class.return_value.geocode_station.return_value = {
            "status": "review", "provider": "geoapify", "latitude": 42.65,
            "longitude": -73.75, "confidence": 0.9, "city_confidence": 0.9,
            "street_confidence": 0.8, "match_type": "full_match",
            "result_type": "amenity", "matched_address": "Pilot Albany",
            "ambiguous": False,
        }
        call_command("geocode_stations", "--state", "NY", "--execute",
                     "--delay", "0", "--batch-size", "1", "--limit", "5",
                     stdout=StringIO())
        station.refresh_from_db()
        self.assertEqual(station.geocoding_status, "review")
        self.assertEqual((station.latitude, station.longitude), (42.65, -73.75))
        self.assertIsNotNone(station.geocoded_at)
        self.assertEqual(station.geocoding_provider, "geoapify")
        client_class.return_value.geocode_station.assert_called_once()

    @patch("stations.management.commands.geocode_stations.GeoapifyClient")
    def test_rejected_results_show_and_persist_reason(self, client_class):
        station = self.create_station(12)
        client_class.return_value.geocode_station.return_value = {
            "status": "rejected", "reason": "identity_mismatch",
            "provider": "geoapify", "latitude": None, "longitude": None,
        }
        output = StringIO()
        call_command("geocode_stations", "--state", "NY", "--execute",
                     "--delay", "0", stdout=output)
        station.refresh_from_db()
        self.assertEqual(station.geocoding_status, "rejected")
        self.assertEqual(station.geocoding_rejection_reason, "identity_mismatch")
        self.assertIn("reason=identity_mismatch", output.getvalue())

    @patch("stations.management.commands.geocode_stations.GeoapifyClient")
    def test_retry_rejected_reprocesses_cached_rows(self, client_class):
        from django.utils import timezone
        station = self.create_station(
            13, geocoding_status="rejected", geocoding_rejection_reason="no_result",
            geocoded_at=timezone.now(),
        )
        client_class.return_value.geocode_station.return_value = {
            "status": "review", "reason": None, "provider": "geoapify",
            "latitude": 41.0, "longitude": -87.0, "ambiguous": False,
        }
        call_command("geocode_stations", "--state", "NY", "--execute",
                     "--retry-rejected", "--delay", "0", stdout=StringIO())
        station.refresh_from_db()
        client_class.return_value.geocode_station.assert_called_once()
        self.assertEqual(station.geocoding_status, "review")
        self.assertIsNone(station.geocoding_rejection_reason)

    @patch("stations.management.commands.geocode_stations.GeoapifyClient")
    def test_transient_api_error_is_not_cached(self, client_class):
        station = self.create_station(11)
        client_class.return_value.geocode_station.side_effect = RuntimeError("offline")
        call_command("geocode_stations", "--state", "NY", "--execute", "--delay", "0",
                     stderr=StringIO(), stdout=StringIO())
        station.refresh_from_db()
        self.assertIsNone(station.geocoding_status)
        self.assertIsNone(station.geocoded_at)

    def test_state_selection_is_required(self):
        with self.assertRaises(CommandError):
            call_command("geocode_stations", stdout=StringIO())

    @patch("stations.management.commands.geocode_stations.GeoapifyClient")
    def test_global_limit_round_robins_across_requested_states(self, client_class):
        ny_ids = {self.create_station(21 + i, state="NY").opis_id for i in range(12)}
        il_ids = {self.create_station(41 + i, state="IL").opis_id for i in range(12)}
        output = StringIO()
        call_command("geocode_stations", "--state", "NY", "--state", "IL",
                     "--limit", "20", stdout=output)
        listed = [line for line in output.getvalue().splitlines() if " | " in line]
        selected_ids = {int(line.split(" | ")[0].split()[-1]) for line in listed}
        self.assertEqual(len(listed), 20)
        self.assertEqual(len(selected_ids & ny_ids), 10)
        self.assertEqual(len(selected_ids & il_ids), 10)
        self.assertIn("Eligible before global limit: NY=12, IL=12", output.getvalue())
        self.assertIn("Selected by state: NY=10, IL=10 (total=20)", output.getvalue())
        client_class.assert_not_called()

    @patch("stations.management.commands.geocode_stations.GeoapifyClient")
    def test_retry_rejected_round_robins_when_both_states_have_candidates(self, client_class):
        from django.utils import timezone
        ny_ids = {self.create_station(
            61 + i, state="NY", geocoding_status="rejected",
            geocoding_rejection_reason="no_result", geocoded_at=timezone.now(),
        ).opis_id for i in range(12)}
        il_ids = {self.create_station(
            81 + i, state="IL", geocoding_status="rejected",
            geocoding_rejection_reason="no_result", geocoded_at=timezone.now(),
        ).opis_id for i in range(12)}
        output = StringIO()
        call_command("geocode_stations", "--state", "NY", "--state", "IL",
                     "--retry-rejected", "--limit", "20", stdout=output)
        listed = [line for line in output.getvalue().splitlines() if " | " in line]
        selected_ids = {int(line.split(" | ")[0].split()[-1]) for line in listed}
        self.assertEqual(len(listed), 20)
        self.assertEqual(len(selected_ids & ny_ids), 10)
        self.assertEqual(len(selected_ids & il_ids), 10)
        self.assertIn("Eligible before global limit: NY=12, IL=12", output.getvalue())
        client_class.assert_not_called()

