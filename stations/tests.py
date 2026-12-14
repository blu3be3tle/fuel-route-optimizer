
from types import SimpleNamespace
from io import StringIO
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command, CommandError
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from config.exceptions import ExternalProviderError, ProviderConfigurationError
from stations.services.matching import (
    compare_station_to_place,
    haversine_meters,
    names_match,
    normalize_name,
)
from stations.services.geocoding import GeoapifyClient
from stations.models import (
    FuelStation,
    StationCandidateResolutionEvent,
    StationVerificationEvent,
)
from stations.services.candidate_resolution import resolve_ambiguous_candidate
from stations.services.verification import manually_verify_station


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
            make_station(), make_feature(name="Mobil"))
        self.assertEqual(result["status"], "rejected")

    def test_missing_coordinates_are_rejected(self):
        result = compare_station_to_place(
            make_station(latitude=None), make_feature())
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
        self.assertEqual(
            (result["latitude"], result["longitude"]), (42.65, -73.75))
        self.assertFalse(result["ambiguous"])
        self.assertEqual(result["matched_name"], "Pilot")
        self.assertEqual(result["candidates"][0]["name"], "Pilot")
        self.assertEqual(result["candidates"][0]
                         ["formatted"], "Pilot, Albany, NY")
        self.assertNotIn("street", get.call_args.kwargs["params"])

    def test_conventional_address_is_sent_as_street_context(self):
        self.station.address = "123 Main Street"
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": [self._result()]}
        with patch.object(self.client.session, "get", return_value=response) as get:
            self.client.geocode_station(self.station)
        self.assertEqual(
            get.call_args.kwargs["params"]["street"], "123 Main Street")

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
            self._result(lon=-73.75), self._result(lon=-
                                                   73.76, formatted="Other Pilot"),
        ]}
        with patch.object(self.client.session, "get", return_value=response):
            result = self.client.geocode_station(self.station)
        self.assertEqual(result["status"], "review")
        self.assertTrue(result["ambiguous"])
        self.assertIsNone(result["latitude"])
        self.assertIsNone(result["longitude"])
        self.assertEqual(len(result["candidates"]), 2)
        self.assertEqual(
            {candidate["longitude"] for candidate in result["candidates"]},
            {-73.75, -73.76},
        )

    def test_invalid_coordinates_are_rejected(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": [self._result(lat=95)]}
        with patch.object(self.client.session, "get", return_value=response):
            result = self.client.geocode_station(self.station)
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["invalid_coordinate_candidates"], 1)
        self.assertIsNone(result["latitude"])

    @override_settings(GEOAPIFY_API_KEY="")
    def test_missing_api_key_is_a_configuration_error(self):
        with self.assertRaises(ProviderConfigurationError):
            GeoapifyClient()

    def test_provider_timeout_is_not_a_client_validation_error(self):
        with patch.object(
            self.client.session, "get",
            side_effect=requests.Timeout,
        ):
            with self.assertRaises(ExternalProviderError):
                self.client.geocode_location("Boston, MA")


class ManualStationVerificationTests(TestCase):

    def setUp(self):
        self.User = get_user_model()
        self.verifier = self.User.objects.create_user(
            username="auditor", password="test-password", is_staff=True,
        )
        change_permission = Permission.objects.get(
            content_type__app_label="stations", codename="change_fuelstation",
        )
        self.verifier.user_permissions.add(change_permission)
        self.station = self.create_station(9001)

    def create_station(self, opis_id, **overrides):
        values = {
            "opis_id": opis_id,
            "name": "PILOT TRAVEL CENTER #12",
            "address": "I-90 Exit 12",
            "city": "Albany",
            "state": "NY",
            "retail_price": "3.5000",
            "min_observed_price": "3.5000",
            "max_observed_price": "3.5000",
            "latitude": 42.65,
            "longitude": -73.75,
            "geocoding_status": "review",
            "geocoding_provider": "geoapify",
            "geocoding_matched_name": "Pilot",
            "matched_address": "Pilot, Albany, NY 12201, USA",
            "geocoding_confidence": 0.9,
            "geocoding_match_type": "full_match",
            "geocoding_result_type": "amenity",
            "geocoding_candidates": [{"name": "Pilot", "latitude": 42.65}],
        }
        values.update(overrides)
        return FuelStation.objects.create(**values)

    def verify(self, station=None, **overrides):
        arguments = {
            "verifier": self.verifier,
            "evidence_note": "Compared source station listing and map pin.",
            "evidence_source": "Official operator location page",
            "confirm_identity": True,
            "confirm_location": True,
            "measured_distance_meters": None,
        }
        arguments.update(overrides)
        return manually_verify_station((station or self.station).pk, **arguments)

    def create_ambiguous_station(self, opis_id=9002):
        candidates = [
            {
                "name": "Kwik Fill",
                "formatted": "Kwik Fill, 82 East Main Street, North East, PA 16428",
                "latitude": 42.2175744,
                "longitude": -79.8295021,
                "confidence": 0.6667,
                "match_type": "full_match",
                "result_type": "amenity",
            },
            {
                "name": "Kwik Fill",
                "formatted": "Kwik Fill, 163 South Lake Street, North East, PA 16428",
                "latitude": 42.2080593,
                "longitude": -79.837765,
                "confidence": 0.6667,
                "match_type": "full_match",
                "result_type": "amenity",
            },
            {
                "name": "Kwik Fill",
                "formatted": "Kwik Fill, 12201 East Main Road, North East, PA 16428",
                "latitude": 42.2320125,
                "longitude": -79.7829165,
                "confidence": 0.6667,
                "match_type": "full_match",
                "result_type": "amenity",
            },
        ]
        return self.create_station(
            opis_id,
            name="KWIK FILL #228",
            address="I-90, EXIT 45 & US-20",
            city="North East",
            state="PA",
            latitude=None,
            longitude=None,
            geocoding_status="review",
            geocoding_rejection_reason="ambiguous",
            geocoding_matched_name="Kwik Fill",
            matched_address=candidates[0]["formatted"],
            geocoding_provider="geoapify",
            geocoding_confidence=0.6667,
            geocoding_match_type=None,
            geocoding_result_type=None,
            geocoding_candidates=candidates,
        )

    def resolve_candidate(self, station, **overrides):
        arguments = {
            "resolver": self.verifier,
            "candidate_index": 2,
            "evidence_note": (
                "Compared station identity and I-90 Exit 45/US-20 location "
                "against the saved candidate address."),
            "evidence_source": "PennDOT interchange map; truck-stop directory",
            "confirm_identity": True,
            "confirm_location": True,
        }
        arguments.update(overrides)
        return resolve_ambiguous_candidate(station.pk, **arguments)

    def test_candidate_resolution_copies_selected_candidate_and_preserves_provenance(self):
        station = self.create_ambiguous_station()
        original_candidates = station.geocoding_candidates
        original_geocoded_at = station.geocoded_at
        event = self.resolve_candidate(station)

        station.refresh_from_db()
        selected = original_candidates[2]
        self.assertEqual(station.geocoding_status, "review")
        self.assertEqual(station.latitude, selected["latitude"])
        self.assertEqual(station.longitude, selected["longitude"])
        self.assertEqual(station.geocoding_matched_name, selected["name"])
        self.assertEqual(station.matched_address, selected["formatted"])
        self.assertEqual(station.geocoding_candidates, original_candidates)
        self.assertEqual(station.geocoding_provider, "geoapify")
        self.assertEqual(station.geocoding_confidence, 0.6667)
        self.assertIsNone(station.geocoding_match_type)
        self.assertIsNone(station.geocoding_result_type)
        self.assertEqual(station.geocoding_rejection_reason, "ambiguous")
        self.assertEqual(station.geocoded_at, original_geocoded_at)

        self.assertEqual(event.station, station)
        self.assertEqual(event.resolved_by, self.verifier)
        self.assertIsNotNone(event.resolved_at)
        self.assertEqual(event.candidate_index, 2)
        self.assertEqual(event.selected_candidate, selected)
        self.assertEqual(event.original_geocoding_snapshot["geocoding"]["candidates"],
                         original_candidates)
        self.assertEqual(event.original_geocoding_snapshot["geocoding"]["matched_address"],
                         original_candidates[0]["formatted"])
        self.assertTrue(event.identity_confirmed)
        self.assertTrue(event.location_confirmed)
        self.assertIn("Exit 45", event.evidence_note)
        self.assertIn("PennDOT", event.evidence_source)

    def test_candidate_resolution_rejects_invalid_candidate_indices(self):
        station = self.create_ambiguous_station()
        for index in (-1, 3, True):
            with self.subTest(index=index), self.assertRaises(ValidationError):
                self.resolve_candidate(station, candidate_index=index)
        station.refresh_from_db()
        self.assertIsNone(station.latitude)
        self.assertEqual(station.geocoding_status, "review")
        self.assertEqual(station.candidate_resolution_events.count(), 0)

    def test_candidate_resolution_requires_evidence_and_confirmation(self):
        station = self.create_ambiguous_station()
        for args in (
            {"evidence_note": ""},
            {"evidence_source": ""},
            {"confirm_identity": False},
            {"confirm_location": False},
        ):
            with self.subTest(args=args), self.assertRaises(ValidationError):
                self.resolve_candidate(station, **args)
        station.refresh_from_db()
        self.assertIsNone(station.latitude)
        self.assertEqual(station.candidate_resolution_events.count(), 0)

    def test_candidate_resolution_requires_station_change_permission(self):
        station = self.create_ambiguous_station()
        unauthorized = self.User.objects.create_user(
            username="candidate-viewer", password="x")
        with self.assertRaises(PermissionDenied):
            self.resolve_candidate(station, resolver=unauthorized)
        station.refresh_from_db()
        self.assertEqual(station.geocoding_status, "review")
        self.assertIsNone(station.latitude)
        self.assertEqual(station.candidate_resolution_events.count(), 0)

    def test_admin_candidate_resolution_then_manual_verification_are_separate(self):
        station = self.create_ambiguous_station()
        self.client.force_login(self.verifier)
        changelist = reverse("admin:stations_fuelstation_changelist")
        self.assertContains(self.client.get(changelist),
                            "Resolve one ambiguous geocoding candidate")
        response = self.client.post(changelist, {
            "action": "start_candidate_resolution",
            "index": "0",
            "select_across": "0",
            "_selected_action": [str(station.pk)],
        })
        resolve_url = reverse(
            "admin:stations_fuelstation_resolve_candidate", args=[station.pk])
        self.assertRedirects(response, resolve_url, fetch_redirect_response=False)
        self.assertContains(self.client.get(resolve_url), "12201 East Main Road")
        response = self.client.post(resolve_url, {
            "candidate_index": "2",
            "confirm_identity": "on",
            "confirm_location": "on",
            "evidence_note": "Confirmed #228 at I-90 Exit 45 and US-20.",
            "evidence_source": "PennDOT interchange record",
        })
        self.assertEqual(response.status_code, 302)
        station.refresh_from_db()
        self.assertEqual(station.geocoding_status, "review")
        self.assertEqual(station.latitude, 42.2320125)
        self.assertEqual(station.candidate_resolution_events.count(), 1)

        response = self.client.post(changelist, {
            "action": "start_manual_verification",
            "index": "0",
            "select_across": "0",
            "_selected_action": [str(station.pk)],
        })
        verify_url = reverse(
            "admin:stations_fuelstation_manual_verify", args=[station.pk])
        self.assertRedirects(response, verify_url, fetch_redirect_response=False)
        response = self.client.post(verify_url, {
            "confirm_identity": "on",
            "confirm_location": "on",
            "evidence_note": "Human reviewed the source and station location.",
            "evidence_source": "PennDOT interchange record",
            "measured_distance_meters": "",
        })
        self.assertEqual(response.status_code, 302)
        station.refresh_from_db()
        self.assertEqual(station.geocoding_status, "verified")
        self.assertEqual(station.verification_events.count(), 1)

    def test_success_records_manual_audit_and_preserves_geocoding_provenance(self):
        provenance = {
            "provider": self.station.geocoding_provider,
            "name": self.station.geocoding_matched_name,
            "address": self.station.matched_address,
            "confidence": self.station.geocoding_confidence,
            "candidates": self.station.geocoding_candidates,
        }
        event = self.verify(measured_distance_meters=42.5)
        self.station.refresh_from_db()
        self.assertEqual(self.station.geocoding_status, "verified")
        self.assertEqual(self.station.geocoding_provider,
                         provenance["provider"])
        self.assertEqual(self.station.geocoding_matched_name,
                         provenance["name"])
        self.assertEqual(self.station.matched_address, provenance["address"])
        self.assertEqual(self.station.geocoding_confidence,
                         provenance["confidence"])
        self.assertEqual(self.station.geocoding_candidates,
                         provenance["candidates"])
        self.assertEqual(event.verified_by, self.verifier)
        self.assertIsNotNone(event.verified_at)
        self.assertEqual(event.method, "manual_admin")
        self.assertEqual(event.evidence_source,
                         "Official operator location page")
        self.assertEqual(event.measured_distance_meters, 42.5)
        self.assertEqual(event.station_snapshot["name"], self.station.name)
        self.assertEqual(
            event.station_snapshot["geocoding_matched_name"], "Pilot")

    def test_measured_distance_is_optional(self):
        event = self.verify()
        self.assertIsNone(event.measured_distance_meters)

    def test_missing_evidence_or_human_confirmation_is_rejected(self):
        for args in (
            {"evidence_note": ""},
            {"evidence_source": ""},
            {"confirm_identity": False},
            {"confirm_location": False},
        ):
            with self.subTest(args=args), self.assertRaises(ValidationError):
                self.verify(**args)
        self.station.refresh_from_db()
        self.assertEqual(self.station.geocoding_status, "review")
        self.assertEqual(self.station.verification_events.count(), 0)

    def test_invalid_coordinates_and_identity_are_rejected(self):
        self.station.latitude = 91
        self.station.save(update_fields=["latitude"])
        with self.assertRaises(ValidationError):
            self.verify()
        self.station.latitude = 42.65
        self.station.geocoding_matched_name = "Mobil"
        self.station.save(update_fields=["latitude", "geocoding_matched_name"])
        with self.assertRaises(ValidationError):
            self.verify()
        self.station.refresh_from_db()
        self.assertEqual(self.station.geocoding_status, "review")
        self.assertEqual(self.station.verification_events.count(), 0)

    def test_user_without_permission_cannot_verify(self):
        unauthorized = self.User.objects.create_user(
            username="viewer", password="x")
        with self.assertRaises(PermissionDenied):
            self.verify(verifier=unauthorized)
        self.station.refresh_from_db()
        self.assertEqual(self.station.geocoding_status, "review")

    def test_event_failure_rolls_back_status_change(self):
        with patch(
            "stations.services.verification.StationVerificationEvent.objects.create",
            side_effect=RuntimeError("audit store unavailable"),
        ):
            with self.assertRaises(RuntimeError):
                self.verify()
        self.station.refresh_from_db()
        self.assertEqual(self.station.geocoding_status, "review")
        self.assertEqual(self.station.verification_events.count(), 0)

    def test_changelist_action_completes_manual_verification(self):
        self.client.force_login(self.verifier)
        changelist_url = reverse("admin:stations_fuelstation_changelist")
        page = self.client.get(changelist_url)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Manually verify one selected station")

        response = self.client.post(changelist_url, {
            "action": "start_manual_verification",
            "index": "0",
            "select_across": "0",
            "_selected_action": [str(self.station.pk)],
        })
        manual_verify_url = reverse(
            "admin:stations_fuelstation_manual_verify", args=[self.station.pk]
        )
        self.assertRedirects(response, manual_verify_url,
                             fetch_redirect_response=False)
        form_page = self.client.get(manual_verify_url)
        self.assertEqual(form_page.status_code, 200)
        self.assertContains(form_page, "confirm_identity")

        response = self.client.post(manual_verify_url, {
            "confirm_identity": "on",
            "confirm_location": "on",
            "evidence_note": "Compared official station listing to the mapped location.",
            "evidence_source": "Operator website, location page",
            "measured_distance_meters": "",
        })
        self.assertEqual(response.status_code, 302)
        self.station.refresh_from_db()
        self.assertEqual(self.station.geocoding_status, "verified")
        event = self.station.verification_events.get()
        self.assertEqual(event.verified_by, self.verifier)

    def test_ordinary_admin_edit_cannot_set_verified_status(self):
        admin_user = self.User.objects.create_superuser(
            username="admin2", email="admin2@example.com", password="test-password",
        )
        self.client.force_login(admin_user)
        change_url = reverse(
            "admin:stations_fuelstation_change", args=[self.station.pk])
        page = self.client.get(change_url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'name="geocoding_status"')
        self.client.post(
            change_url, {"geocoding_status": "verified", "_save": "Save"})
        self.station.refresh_from_db()
        self.assertEqual(self.station.geocoding_status, "review")

    def test_ordinary_admin_edit_cannot_change_station_identity_or_coordinates(self):
        station = self.create_ambiguous_station(opis_id=9003)
        self.client.force_login(self.verifier)
        change_url = reverse(
            "admin:stations_fuelstation_change", args=[station.pk])
        page = self.client.get(change_url)
        self.assertEqual(page.status_code, 200)
        for field in (
            "opis_id", "name", "address", "city", "state",
            "latitude", "longitude",
        ):
            self.assertNotContains(page, f'name="{field}"')

        self.client.post(change_url, {
            "opis_id": "9004",
            "name": "OTHER STATION",
            "address": "1 Changed Street",
            "city": "Changed City",
            "state": "MA",
            "latitude": "41.0",
            "longitude": "-71.0",
            "retail_price": "3.5000",
            "min_observed_price": "3.5000",
            "max_observed_price": "3.5000",
            "price_observations": "1",
            "_save": "Save",
        })
        station.refresh_from_db()
        self.assertEqual(station.opis_id, 9003)
        self.assertEqual(station.name, "KWIK FILL #228")
        self.assertEqual(station.address, "I-90, EXIT 45 & US-20")
        self.assertEqual(station.city, "North East")
        self.assertEqual(station.state, "PA")
        self.assertIsNone(station.latitude)
        self.assertIsNone(station.longitude)
        self.assertEqual(station.geocoding_status, "review")
        self.assertEqual(station.candidate_resolution_events.count(), 0)
        self.assertEqual(station.verification_events.count(), 0)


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
        call_command("geocode_stations", "--state", "NY",
                     "--limit", "10", stdout=output)
        self.assertIn("API calls: 0; dry run", output.getvalue())
        listed = [line for line in output.getvalue().splitlines()
                  if " | " in line]
        self.assertTrue(listed[0].startswith(
            f"[1/2] {full_address.opis_id} |"))
        self.assertTrue(listed[1].startswith(f"[2/2] {no_address.opis_id} |"))
        self.assertNotIn(f"] {other_state.opis_id} |", output.getvalue())
        client_class.assert_not_called()

    @override_settings(GEOAPIFY_API_KEY="test-api-key")
    @patch("stations.management.commands.geocode_stations.GeoapifyClient")
    def test_execute_saves_review_coordinates_and_caches_result(self, client_class):
        station = self.create_station(10)
        client_class.return_value.geocode_station.return_value = {
            "status": "review", "provider": "geoapify", "latitude": 42.65,
            "matched_name": "Pilot",
            "candidates": [{"name": "Pilot", "latitude": 42.65}],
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
        self.assertEqual(
            (station.latitude, station.longitude), (42.65, -73.75))
        self.assertIsNotNone(station.geocoded_at)
        self.assertEqual(station.geocoding_provider, "geoapify")
        self.assertEqual(station.geocoding_matched_name, "Pilot")
        self.assertEqual(station.geocoding_candidates[0]["name"], "Pilot")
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
        self.assertEqual(station.geocoding_rejection_reason,
                         "identity_mismatch")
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
        client_class.return_value.geocode_station.side_effect = RuntimeError(
            "offline")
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
        ny_ids = {self.create_station(
            21 + i, state="NY").opis_id for i in range(12)}
        il_ids = {self.create_station(
            41 + i, state="IL").opis_id for i in range(12)}
        output = StringIO()
        call_command("geocode_stations", "--state", "NY", "--state", "IL",
                     "--limit", "20", stdout=output)
        listed = [line for line in output.getvalue().splitlines()
                  if " | " in line]
        selected_ids = {
            int(line.split(" | ")[0].split()[-1]) for line in listed}
        self.assertEqual(len(listed), 20)
        self.assertEqual(len(selected_ids & ny_ids), 10)
        self.assertEqual(len(selected_ids & il_ids), 10)
        self.assertIn(
            "Eligible before global limit: NY=12, IL=12", output.getvalue())
        self.assertIn(
            "Selected by state: NY=10, IL=10 (total=20)", output.getvalue())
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
        listed = [line for line in output.getvalue().splitlines()
                  if " | " in line]
        selected_ids = {
            int(line.split(" | ")[0].split()[-1]) for line in listed}
        self.assertEqual(len(listed), 20)
        self.assertEqual(len(selected_ids & ny_ids), 10)
        self.assertEqual(len(selected_ids & il_ids), 10)
        self.assertIn(
            "Eligible before global limit: NY=12, IL=12", output.getvalue())
        client_class.assert_not_called()
