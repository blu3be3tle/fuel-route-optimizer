from config.exceptions import ExternalProviderError, ProviderConfigurationError
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.exceptions import ValidationError, APIException
from django.core.exceptions import ValidationError as DjangoValidationError

from stations.services.geocoding import GeoapifyClient
from routing.services.route_client import OpenRouteServiceClient
from routing.services.places_client import GeoapifyPlacesClient
from stations.services.matching import match_route_stations
from trips.services.optimizer import optimize_fuel_stops
from trips.serializers import OptimizeTripSerializer


class UpstreamProviderAPIException(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_detail = "An external mapping or routing provider failed."
    default_code = "upstream_provider_error"


class ProviderConfigurationAPIException(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Trip service configuration is incomplete."
    default_code = "provider_configuration_error"


class OptimizeTripView(APIView):

    def post(self, request):
        serializer = OptimizeTripSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        start = serializer.validated_data["start"]
        destination = serializer.validated_data["destination"]

        try:
            geocoder = GeoapifyClient()

            origin = geocoder.geocode_location(start)
            target = geocoder.geocode_location(destination)

            route = OpenRouteServiceClient().get_route(
                (
                    origin["longitude"],
                    origin["latitude"],
                ),
                (
                    target["longitude"],
                    target["latitude"],
                ),
            )

            features = GeoapifyPlacesClient().find_fuel_stations(
                route["geometry"],
                buffer_meters=2000,
                limit=500,
            )

            matches = match_route_stations(features)

            optimization = optimize_fuel_stops(route, matches)

            return Response({
                "origin": origin,
                "destination": target,
                "route": {
                    "geometry": route["geometry"],
                    "distance_miles": optimization["distance_miles"],
                    "duration_seconds": route["duration_seconds"],
                },
                "fuel": optimization,
                "stations_discovered": len(features),
                "verified_price_matches": len(matches),
            })

        except ProviderConfigurationError:
            raise ProviderConfigurationAPIException() from None

        except ExternalProviderError:
            raise UpstreamProviderAPIException() from None

        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})

        except DjangoValidationError as exc:
            raise ValidationError({"detail": "; ".join(exc.messages)})

        except RuntimeError:
            raise APIException("Unable to optimize this trip.")

        except Exception as exc:
            raise APIException("Unable to optimize this trip.")
