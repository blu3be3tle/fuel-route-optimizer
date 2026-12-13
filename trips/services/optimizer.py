from math import atan2, cos, radians, sin, sqrt

from django.core.exceptions import ValidationError


EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(
        radians, [lat1, lon1, lat2, lon2]
    )

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        sin(dlat / 2) ** 2
        + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    )

    return 2 * EARTH_RADIUS_MILES * atan2(
        sqrt(a), sqrt(1 - a)
    )


def station_route_position(station, coordinates):
    """Approximate a station's position using its nearest route vertex."""
    best_distance = float("inf")
    best_position = 0.0
    cumulative = 0.0

    previous = coordinates[0]

    for index, coordinate in enumerate(coordinates):
        if index > 0:
            cumulative += haversine_miles(
                previous[1], previous[0],
                coordinate[1], coordinate[0],
            )

        distance = haversine_miles(
            station.latitude,
            station.longitude,
            coordinate[1],
            coordinate[0],
        )

        if distance < best_distance:
            best_distance = distance
            best_position = cumulative

        previous = coordinate

    return best_position, best_distance


def optimize_fuel_stops(
    route,
    matches,
    max_range_miles=500,
    mpg=10,
):
    if max_range_miles <= 0 or mpg <= 0:
        raise ValidationError("Range and MPG must be positive.")

    geometry = route["geometry"]
    coordinates = geometry["coordinates"]

    if geometry["type"] != "LineString":
        raise ValidationError("Only LineString routes are supported.")

    if len(coordinates) < 2:
        raise ValidationError("Route geometry is incomplete.")

    route_distance = route["distance_meters"] / 1609.344
    tank_capacity = max_range_miles / mpg

    stations = []

    for match in matches:
        station = match["station"]

        position, off_route_distance = station_route_position(
            station, coordinates
        )

        # Ignore candidates too far from the route.
        if off_route_distance > 2:
            continue

        if not 0 < position < route_distance:
            continue

        stations.append({
            "station": station,
            "position": position,
            "off_route_miles": off_route_distance,
            "price": float(station.retail_price),
        })

    stations.sort(key=lambda item: item["position"])

    # Starting with a full tank.
    current_position = 0.0
    fuel_remaining = tank_capacity
    stops = []
    total_cost = 0.0

    while route_distance - current_position > fuel_remaining * mpg:
        reachable = [
            item for item in stations
            if current_position < item["position"]
            <= current_position + fuel_remaining * mpg
        ]

        if not reachable:
            raise ValidationError(
                "Insufficient verified fuel stations to complete route."
            )

        # Prefer a cheaper reachable station if one exists.
        cheapest = min(reachable, key=lambda item: item["price"])
        chosen = cheapest

        distance_to_station = chosen["position"] - current_position
        fuel_remaining -= distance_to_station / mpg

        # Fill the tank at the selected station.
        gallons_purchased = tank_capacity - fuel_remaining
        purchase_cost = gallons_purchased * chosen["price"]

        total_cost += purchase_cost

        stops.append({
            "station_id": chosen["station"].opis_id,
            "name": chosen["station"].name,
            "city": chosen["station"].city,
            "state": chosen["station"].state,
            "latitude": chosen["station"].latitude,
            "longitude": chosen["station"].longitude,
            "price_per_gallon": chosen["price"],
            "gallons_purchased": round(gallons_purchased, 2),
            "purchase_cost": round(purchase_cost, 2),
            "route_position_miles": round(chosen["position"], 2),
        })

        current_position = chosen["position"]
        fuel_remaining = tank_capacity

        # Prevent repeatedly selecting the same station.
        stations = [
            item for item in stations
            if item["position"] > current_position
        ]

    fuel_consumed = route_distance / mpg

    # This is an estimate, not actual purchases made during the trip.
    estimated_fuel_cost = (
        fuel_consumed * min(
            (item["price"] for item in stations),
            default=min(
                (stop["price_per_gallon"] for stop in stops),
                default=0,
            ),
        )
        if route_distance > 0 else 0
    )

    return {
        "distance_miles": round(route_distance, 2),
        "fuel_economy_mpg": mpg,
        "max_range_miles": max_range_miles,
        "tank_capacity_gallons": round(tank_capacity, 2),
        "starting_fuel": "full",
        "estimated_fuel_consumed_gallons": round(fuel_consumed, 2),
        "estimated_fuel_cost": round(estimated_fuel_cost, 2),
        "fuel_stops": stops,
        "actual_refuelling_cost": round(total_cost, 2),
    }
