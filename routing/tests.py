
import json
import requests
from unittest.mock import Mock, patch

from config.exceptions import ExternalProviderError, ProviderConfigurationError
from django.test import SimpleTestCase, override_settings

from routing.services.route_client import OpenRouteServiceClient
from routing.services.places_client import GeoapifyPlacesClient


class OpenRouteServiceClientTests(SimpleTestCase):

    @override_settings(ORS_API_KEY="test-api-key")
    def setUp(self):
        self.client = OpenRouteServiceClient()

    @override_settings(ORS_API_KEY="test-api-key")
    def test_successful_route_response(self):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {
            "features": [
                {
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [
                            [-74.006, 40.7128],
                            [-71.0589, 42.3601],
                        ],
                    },
                    "properties": {
                        "summary": {
                            "distance": 343800,
                            "duration": 15000,
                        },
                    },
                }
            ]
        }

        with patch.object(
            self.client.session,
            "post",
            return_value=mock_response,
        ) as mock_post:
            result = self.client.get_route(
                (-74.006, 40.7128),
                (-71.0589, 42.3601),
            )

        self.assertEqual(result["distance_meters"], 343800)
        self.assertEqual(result["duration_seconds"], 15000)
        self.assertEqual(result["geometry"]["type"], "LineString")

        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(
            payload["coordinates"],
            [[-74.006, 40.7128], [-71.0589, 42.3601]],
        )

    @override_settings(ORS_API_KEY="")
    def test_missing_api_key_raises_error(self):
        with self.assertRaises(ProviderConfigurationError):
            OpenRouteServiceClient()

    def test_http_error_raises_provider_error(self):
        mock_response = Mock()
        mock_response.ok = False
        mock_response.status_code = 500
        mock_response.text = "Server error"

        with patch.object(
            self.client.session,
            "post",
            return_value=mock_response,
        ):
            with self.assertRaises(ExternalProviderError):
                self.client.get_route((0, 0), (1, 1))

    def test_network_timeout_raises_provider_error(self):
        with patch.object(
            self.client.session, "post", side_effect=requests.Timeout,
        ):
            with self.assertRaises(ExternalProviderError):
                self.client.get_route((0, 0), (1, 1))

    def test_empty_route_response_raises_provider_error(self):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {"features": []}

        with patch.object(
            self.client.session,
            "post",
            return_value=mock_response,
        ):
            with self.assertRaises(ExternalProviderError):
                self.client.get_route((0, 0), (1, 1))

    def test_missing_response_fields_raise_provider_error(self):
        mock_response = Mock()
        mock_response.ok = True
        mock_response.json.return_value = {
            "features": [{"geometry": {}}]
        }

        with patch.object(
            self.client.session,
            "post",
            return_value=mock_response,
        ):
            with self.assertRaises(ExternalProviderError):
                self.client.get_route((0, 0), (1, 1))




class GeoapifyPlacesClientTests(SimpleTestCase):

    @override_settings(GEOAPIFY_API_KEY="")
    def test_missing_api_key_is_a_configuration_error(self):
        with self.assertRaises(ProviderConfigurationError):
            GeoapifyPlacesClient()

    @override_settings(GEOAPIFY_API_KEY="test-api-key")
    def test_network_timeout_raises_provider_error(self):
        client = GeoapifyPlacesClient()
        route = {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}
        with patch.object(
            client.session, "post", side_effect=requests.Timeout,
        ):
            with self.assertRaises(ExternalProviderError):
                client.find_fuel_stations(route)

    @override_settings(GEOAPIFY_API_KEY="test-api-key")
    def test_long_route_geometry_is_simplified_under_byte_limit(self):
        client = GeoapifyPlacesClient()
        coordinates = [[index * 0.0001, (index % 2) * 0.01]
                       for index in range(20_000)]
        original = {"type": "LineString", "coordinates": coordinates}
        original_coordinates = [point[:] for point in coordinates]
        response = Mock(ok=True)
        response.json.return_value = {"type": "FeatureCollection", "features": []}

        with patch.object(client.session, "post", return_value=response) as post:
            client.find_fuel_stations(original)

        sent = post.call_args.kwargs["json"]["filter"]["geometry"]
        sent_bytes = len(json.dumps(sent, separators=(",", ":"),
                                  ensure_ascii=False).encode("utf-8"))
        self.assertEqual(sent["type"], "LineString")
        self.assertEqual(sent["coordinates"][0], coordinates[0])
        self.assertEqual(sent["coordinates"][-1], coordinates[-1])
        self.assertLessEqual(sent_bytes, client.MAX_FILTER_GEOMETRY_BYTES)
        self.assertLess(len(sent["coordinates"]), len(coordinates))
        self.assertEqual(original["coordinates"], original_coordinates)
