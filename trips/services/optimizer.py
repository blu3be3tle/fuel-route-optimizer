from math import atan2, cos, radians, sin, sqrt

from django.core.exceptions import ValidationError


EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * atan2(sqrt(a), sqrt(1 - a))


def station_route_position(station, coordinates):
    """Approximate route position using the nearest route vertex."""
    best_distance = float("inf")
    best_position = 0.0
    cumulative = 0.0
    previous = coordinates[0]
    for index, coordinate in enumerate(coordinates):
        if index:
            cumulative += haversine_miles(
                previous[1], previous[0], coordinate[1], coordinate[0]
            )
        distance = haversine_miles(
            station.latitude, station.longitude, coordinate[1], coordinate[0]
        )
        if distance < best_distance:
            best_distance, best_position = distance, cumulative
        previous = coordinate
    return best_position, best_distance


def optimize_fuel_stops(route, matches, max_range_miles=500, mpg=10):
    if max_range_miles <= 0 or mpg <= 0:
        raise ValidationError("Range and MPG must be positive.")
    try:
        geometry = route["geometry"]
        coordinates = geometry["coordinates"]
        route_distance = float(route["distance_meters"]) / 1609.344
    except (KeyError, TypeError, ValueError):
        raise ValidationError("Route geometry or distance is invalid.")
    if (not isinstance(geometry, dict)
            or geometry.get("type") != "LineString"
            or not isinstance(coordinates, (list, tuple))
            or len(coordinates) < 2):
        raise ValidationError("Only complete LineString routes are supported.")
    if route_distance <= 0:
        raise ValidationError("Route distance must be positive.")

    capacity = max_range_miles / mpg
    stations = []
    for match in matches:
        station = match["station"]
        position, off_route = station_route_position(station, coordinates)
        if off_route <= 2 and 0 < position < route_distance:
            stations.append({"station": station, "position": position,
                             "price": float(station.retail_price)})
    stations.sort(key=lambda item: item["position"])

    epsilon = 1e-9
    position, fuel = 0.0, capacity
    current_station = None
    stops, total_cost = [], 0.0

    def travel_to(target):
        nonlocal position, fuel, current_station
        distance = target["position"] - position
        if distance < -epsilon or distance > fuel * mpg + epsilon:
            raise ValidationError("Insufficient fuel to reach the selected station.")
        fuel -= distance / mpg
        position = target["position"]
        current_station = target

    def purchase(gallons):
        nonlocal fuel, total_cost
        gallons = min(max(0.0, gallons), capacity - fuel)
        if gallons <= epsilon:
            return
        # Report and total the same cent-rounded transaction amount.
        reported_gallons = round(gallons, 2)
        cost = round(reported_gallons * current_station["price"], 2)
        obj = current_station["station"]
        stops.append({
            "station_id": obj.opis_id, "name": obj.name,
            "city": obj.city, "state": obj.state,
            "latitude": obj.latitude, "longitude": obj.longitude,
            "price_per_gallon": current_station["price"],
            "gallons_purchased": reported_gallons,
            "purchase_cost": cost,
            "route_position_miles": round(position, 2),
        })
        total_cost += cost
        fuel += gallons

    while route_distance - position > fuel * mpg + epsilon:
        if current_station is None:
            # The initial tank is sunk fuel. Reach the least expensive
            # available station before any purchase; tie-break farther ahead.
            reachable = [s for s in stations
                         if s["position"] - position <= fuel * mpg + epsilon]
            if not reachable:
                raise ValidationError("Insufficient verified fuel stations to complete route.")
            station = min(reachable, key=lambda s: (s["price"], -s["position"]))
            travel_to(station)
            continue

        future = [s for s in stations if s["position"] > position + epsilon]
        cheaper = [s for s in future
                   if s["price"] < current_station["price"]
                   and s["position"] - position <= max_range_miles + epsilon]
        if cheaper:
            # Buy only enough to reach the nearest strictly cheaper price.
            target = min(cheaper, key=lambda s: s["position"])
            target_distance = target["position"] - position
            purchase(target_distance / mpg - fuel)
        elif route_distance - position <= max_range_miles + epsilon:
            # Destination is the terminal target: do not buy surplus fuel.
            target = {"position": route_distance}
            purchase((route_distance - position) / mpg - fuel)
        else:
            # No cheaper station is reachable, so fill for the next leg.
            purchase(capacity - fuel)
            reachable = [s for s in future
                         if s["position"] - position <= fuel * mpg + epsilon]
            if not reachable:
                raise ValidationError("Insufficient verified fuel stations to complete route.")
            target = max(reachable, key=lambda s: s["position"])

        # Travel is a distinct transition; purchases are always recorded at
        # current_station before leaving it, never at the destination target.
        if target["position"] >= route_distance - epsilon:
            distance = route_distance - position
            if distance > fuel * mpg + epsilon:
                raise ValidationError("Insufficient fuel to reach the destination.")
            fuel -= distance / mpg
            position = route_distance
            break
        travel_to(target)

    consumed = route_distance / mpg
    return {
        "distance_miles": round(route_distance, 2),
        "fuel_economy_mpg": mpg,
        "max_range_miles": max_range_miles,
        "tank_capacity_gallons": round(capacity, 2),
        "starting_fuel": "full",
        "estimated_fuel_consumed_gallons": round(consumed, 2),
        "estimated_fuel_cost": round(total_cost, 2),
        "fuel_stops": stops,
        "actual_refuelling_cost": round(total_cost, 2),
    }
