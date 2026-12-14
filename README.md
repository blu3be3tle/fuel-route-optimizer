# Fuel Route Optimizer

Fuel Route Optimizer is a Django backend assessment project that builds a driving route, discovers nearby fuel places, matches them against imported fuel-station records, and proposes refuelling stops using stored prices. Station locations enter the route pipeline only after human review and manual verification.

## Features

- Accepts U.S. origin and destination place descriptions.
- Geocodes the two endpoints, requests a driving route, and searches for fuel places near that route.
- Imports OPIS station identity and retail-price data from the included CSV.
- Supports targeted station geocoding, saved candidate evidence, rejection reasons, and retrying cached rejections.
- Separates geocoder candidate resolution from manual station verification.
- Records candidate-resolution and manual-verification audit events.
- Matches verified station records against route-discovered Places results using business-name and coordinate checks.
- Optimizes partial fuel purchases along the fixed route and reports modeled fuel costs.
- Validates request fields, station coordinates, route geometry, fuel range, MPG, and verification evidence.

Geocoding a station does not verify it. A successful trip request is also not guaranteed: the route must have enough verified and matched stations to satisfy the vehicle range.

## Technology stack

| Component | Role |
|---|---|
| Python | Application language. The repository virtual environment was checked with Python 3.14.6. |
| Django 6.1.4 | Project configuration, ORM, admin, migrations, and management commands. |
| Django REST Framework 3.18.3 | JSON API view, request validation, and response handling. |
| SQLite | Database configured by default at `db.sqlite3` in the repository root. |
| `requests` | HTTP calls to Geoapify and OpenRouteService. |
| `python-dotenv` | Loads local environment values from `.env`. |
| Geoapify | Endpoint/station geocoding and route-buffer fuel-place discovery. |
| OpenRouteService (ORS) | Driving-car route geometry, distance, and duration. |
| Django test runner | Runs the application’s `TestCase` and `SimpleTestCase` suites. `pytest` and `pytest-django` are also pinned in `requirements.txt`. |

All pinned dependencies are listed in [`requirements.txt`](requirements.txt). Although `psycopg` is installed, the checked-in settings configure SQLite, not PostgreSQL.

## Repository layout

The tree below reflects the checked-in project files. Generated files, the local database, virtual environments, and caches are omitted.

```text
fuel-route-optimizer/
├── config/                                      # Django project configuration
│   ├── __init__.py
│   ├── settings.py                              # Environment-backed security settings, apps, middleware and SQLite
│   ├── exceptions.py                            # External-provider and configuration failure types
│   ├── urls.py                                  # Admin and /api/trips/ root routes
│   ├── asgi.py                                  # ASGI application entry point
│   └── wsgi.py                                  # WSGI application entry point
├── data/                                        # Included assessment input data
│   └── fuel-prices-for-be-assessment.csv        # OPIS station identity and price observations
├── routing/                                     # External route and Places clients
│   ├── __init__.py
│   ├── apps.py                                  # Django app configuration
│   ├── admin.py                                 # No routing models registered
│   ├── models.py                                # No persisted routing models
│   ├── views.py                                 # No independent routing views
│   ├── services/
│   │   ├── __init__.py
│   │   ├── route_client.py                      # OpenRouteService directions client
│   │   └── places_client.py                     # Geoapify Places client and request-only geometry simplification
│   ├── migrations/
│   │   └── __init__.py                          # No routing schema migrations
│   └── tests.py                                 # ORS and Places client tests
├── stations/                                    # Station records, evidence and admin workflows
│   ├── __init__.py
│   ├── apps.py                                  # Django app configuration
│   ├── models.py                                # FuelStation and audit-event models
│   ├── admin.py                                 # Read-only provenance and dedicated admin actions
│   ├── forms.py                                 # Candidate-resolution and manual-verification forms
│   ├── views.py                                 # No independent station API views
│   ├── services/
│   │   ├── __init__.py
│   │   ├── geocoding.py                         # Geoapify station/place geocoding and evidence validation
│   │   ├── matching.py                          # Station identity and point-distance matching
│   │   ├── candidate_resolution.py               # Audited selection from saved ambiguous candidates
│   │   └── verification.py                      # Separate audited manual verification service
│   ├── management/
│   │   ├── __init__.py
│   │   └── commands/
│   │       ├── __init__.py
│   │       ├── import_fuel_stations.py           # CSV normalization and OPIS-ID upsert
│   │       └── geocode_stations.py               # Fair, filtered dry-run/execute station geocoding
│   ├── templates/admin/stations/fuelstation/
│   │   ├── resolve_candidate.html                # Human candidate-selection confirmation form
│   │   └── manual_verify.html                    # Separate station-verification confirmation form
│   ├── migrations/
│   │   ├── __init__.py
│   │   ├── 0001_initial.py                      # Initial FuelStation schema and indexes
│   │   ├── 0002_fuelstation_geocoded_at_and_more.py # Initial provider/confidence/address provenance
│   │   ├── 0003_fuelstation_geocoding_city_confidence_and_more.py # Status and result/confidence fields
│   │   ├── 0004_fuelstation_geocoding_rejection_reason.py # Rejection-reason field
│   │   ├── 0005_fuelstation_geocoding_candidates_and_more.py # Candidate evidence and verification audit model
│   │   └── 0006_stationcandidateresolutionevent.py # Candidate-resolution audit model
│   └── tests.py                                 # Matching, geocoding, import, resolution and verification tests
├── trips/                                       # Trip API and optimizer
│   ├── __init__.py
│   ├── apps.py                                  # Django app configuration
│   ├── admin.py                                 # No trip models registered
│   ├── models.py                                # No persisted trip model
│   ├── serializers.py                           # Start/destination request validation
│   ├── urls.py                                  # /optimize/ route
│   ├── views.py                                 # Optimization request orchestration and response
│   ├── services/
│   │   ├── __init__.py
│   │   └── optimizer.py                         # Fuel-stop selection and cost calculations
│   ├── migrations/
│   │   └── __init__.py                          # No trip schema migrations
│   └── tests.py                                 # Optimizer and API tests
├── .gitignore                                   # Excludes .env, databases, virtualenvs and generated files
├── .env.example                                 # Blank environment-variable template; contains no credentials
├── manage.py                                    # Django command-line entry point
├── requirements.txt                             # Pinned Python dependencies
└── README.md                                    # Project, setup, API and workflow documentation
```

There is no top-level `tests/` directory or dedicated `pytest.ini`/`pyproject.toml` test configuration; tests live in each Django app and run with Django’s default test runner. The checked-in `.env.example` contains blank values only; a local `.env` is ignored by Git.

## Architecture

- **`config`** — Environment-backed Django settings, shared provider exceptions, and the root URL configuration. It installs `stations`, `routing`, `trips`, and Django REST Framework.
- **`stations`** — `FuelStation` and audit models; CSV import and targeted geocoding commands; Geoapify geocoding; station-to-place matching; candidate resolution; manual verification; and the Django admin workflows.
- **`routing`** — OpenRouteService directions and Geoapify Places clients. Its Django view and model modules contain no additional route API or persisted routing model.
- **`trips`** — the trip request serializer/view and the fuel-stop optimizer.

```mermaid
flowchart LR
    C[Client or Postman] --> API[DRF endpoint<br/>OptimizeTripView]
    API --> G[Geoapify geocoder<br/>origin and destination]
    G --> R[ORS driving-car route]
    R --> P[Geoapify Places<br/>fuel features near route]
    P --> M[Station matching service]
    DB[(SQLite<br/>FuelStation records)] --> M
    M --> O[Fuel-stop optimizer]
    O --> API
    API --> C

    CSV[Assessment CSV] --> I[Import command]
    I --> DB
    ADMIN[Station admin workflows] --> DB
```

### Trip request lifecycle

1. `POST /api/trips/optimize/` reaches `OptimizeTripView`.
2. `OptimizeTripSerializer` requires `start` and `destination` strings, each at most 255 characters, and trims surrounding whitespace.
3. Geoapify geocodes the origin and destination separately, restricted to U.S. results.
4. ORS receives their longitude/latitude pairs and returns the driving route geometry, distance in meters, and duration in seconds.
5. Geoapify Places searches a 2,000-meter buffer around the route for `service.vehicle.fuel` features, with a maximum request limit of 500.
6. `match_route_stations` queries database stations whose status is `verified` and whose coordinates are present.
7. Each verified CSV station is compared to returned Places features. The matching service requires overlapping normalized business-name tokens and a distance of at most 100 meters. Results between 100 and 300 meters are classified as needing review but are not returned as matches; results farther than 300 meters are rejected.
8. The optimizer estimates each matched station’s position and distance from the route, then retains stations within 2 miles of the route and strictly between the route endpoints.
9. The optimizer chooses stations and purchase amounts subject to the 500-mile range and available prices. If it cannot construct a feasible itinerary, it raises a validation error and the endpoint returns HTTP 400.
10. The response includes route geometry and duration, optimization output, number of Places features, and number of station-to-place matches.

The API returns full route GeoJSON and ordered refuelling stops with coordinates so a client such as Postman or a map front end can display them. This repository does not include a browser-based map renderer.

```mermaid
sequenceDiagram
    participant Client
    participant API as OptimizeTripView
    participant Geo as Geoapify Geocoder
    participant ORS as OpenRouteService
    participant Places as Geoapify Places
    participant DB as Stations database
    participant Match as Matching service
    participant Engine as Fuel-stop optimizer

    Client->>API: POST start, destination
    API->>API: Validate and trim input
    API->>Geo: Geocode start (U.S.)
    Geo-->>API: Origin coordinates and formatted result
    API->>Geo: Geocode destination (U.S.)
    Geo-->>API: Destination coordinates and formatted result
    API->>ORS: Request driving-car route
    ORS-->>API: Full route geometry, distance, duration
    API->>Places: Search fuel category along simplified route filter
    Places-->>API: Fuel-place features
    API->>Match: Match features against verified stations
    Match->>DB: Query verified records with coordinates
    DB-->>Match: Station records and prices
    Match-->>API: Name/distance-qualified station matches
    API->>Engine: Optimize using full-resolution route geometry
    Engine-->>API: Fuel plan or validation error
    API-->>Client: JSON response or HTTP error
```

## Database design

### `FuelStation`

Stores one imported station per OPIS ID, with CSV identity (`name`, `address`, `city`, `state`), rack ID, retail price, minimum/maximum observed price, and observation count. Latitude and longitude are nullable until geocoding evidence is available. Geocoding provider, confidence values, result and match types, matched name/address, timestamp, status, rejection reason, and the complete candidate list are stored separately from the original CSV identity.

`opis_id` is unique and indexed. The model also defines indexes for state/city and retail price. Geocoding status is nullable and supports `review`, `verified`, and `rejected`.

### Audit models

- **`StationCandidateResolutionEvent`** has a protected foreign key to `FuelStation` and a protected user reference to the resolver. It records timestamp, saved candidate index and contents, original geocoding snapshot, evidence note/source, and explicit identity/location confirmations.
- **`StationVerificationEvent`** similarly references the station and verifying user. It records timestamp, method, evidence note/source, optional measured distance, and station/geocoding snapshot.

These relationships are one-to-many: a station can have multiple resolution or verification events, and a user can create multiple events. `on_delete=PROTECT` preserves audit references. Candidate and snapshot evidence is stored in JSON fields.

```mermaid
erDiagram
    FUEL_STATION ||--o{ STATION_CANDIDATE_RESOLUTION_EVENT : "has resolution history"
    FUEL_STATION ||--o{ STATION_VERIFICATION_EVENT : "has verification history"
    AUTH_USER ||--o{ STATION_CANDIDATE_RESOLUTION_EVENT : "resolved by"
    AUTH_USER ||--o{ STATION_VERIFICATION_EVENT : "verified by"

    FUEL_STATION {
        bigint opis_id UK
        string name
        string address
        string city
        string state
        decimal retail_price
        float latitude
        float longitude
        string geocoding_status
        json geocoding_candidates
    }
    STATION_CANDIDATE_RESOLUTION_EVENT {
        bigint id PK
        bigint station_id FK
        bigint resolved_by_id FK
        datetime resolved_at
        int candidate_index
        json selected_candidate
        json original_geocoding_snapshot
        text evidence_note
        string evidence_source
    }
    STATION_VERIFICATION_EVENT {
        bigint id PK
        bigint station_id FK
        bigint verified_by_id FK
        datetime verified_at
        string method
        text evidence_note
        string evidence_source
        float measured_distance_meters
        json station_snapshot
    }
    AUTH_USER {
        bigint id PK
    }
```

`routing` and `trips` do not define application database models in this project.

## Importing fuel-station data

The included [`data/fuel-prices-for-be-assessment.csv`](data/fuel-prices-for-be-assessment.csv) contains the assessment’s OPIS Truckstop ID, name, address, city, state, rack ID, and retail price. Imported price data supplies station pricing; it does not itself provide verified coordinates.

```bash
# Uses data/fuel-prices-for-be-assessment.csv by default
python manage.py import_fuel_stations

# Explicit path
python manage.py import_fuel_stations --file data/fuel-prices-for-be-assessment.csv
```

The importer validates required columns and positive numeric prices, skips state codes outside its U.S.-state allowlist, removes exact duplicate rows, then groups observations by OPIS ID. For each ID it chooses the most frequent `(name, address, city, state, rack_id)` tuple (with deterministic tie ordering), uses the median price quantized to four decimal places, and stores minimum, maximum, and count of observations. It upserts by unique OPIS ID in a transaction, updating imported identity/price fields while leaving geocoding fields alone.

`--clear` is available but deletes all existing `FuelStation` rows before importing; it should not be used casually because station audit rows protect their station references.

Imported records become eligible for route matching only after usable coordinates are present and a human has set their status to `verified` through the dedicated verification workflow.

## Geocoding and station matching

### Targeted geocoding

`geocode_stations` is a controlled management command. Without `--execute`, it performs a dry run and reports eligible counts by state plus the selected records; it makes no API calls. Candidates are ordered to prefer a non-empty address, then selected round-robin across requested states. A usable station name is required.

```bash
# Preview candidates, fairly interleaved across states; no API calls
python manage.py geocode_stations --state IL --state IN --limit 20 --batch-size 5

# Execute a small batch (up to one Geoapify station-geocoding request per selected record)
python manage.py geocode_stations --state PA --city "North East" --limit 10 --batch-size 2 --delay 1 --execute

# Retry previously rejected, coordinate-less records after query strategy changes
python manage.py geocode_stations --state NY --limit 10 --retry-rejected --execute
```

Other supported filters are `--address-contains` and `--name-contains`. `--limit` is the total selection cap, `--batch-size` controls progress batches, and `--delay` is the pause between API calls. The default selection excludes already geocoded records and records with coordinates. Rejected results require the explicit `--retry-rejected` option. The command selects by state and text fields; it has no OPIS-ID argument.

### Geocoder evidence and status meanings

For station geocoding, Geoapify receives station name, city, state, country, and amenity type, with up to five results. Conventional address text is passed as street context; highway/exit/intersection descriptions are intentionally not sent as street names. Results are checked for U.S. country, matching state, matching city, overlapping normalized identity tokens, and finite latitude/longitude within valid geographic ranges. Rejection reasons include no result, country/state/city mismatch, identity mismatch, and invalid coordinates.

The best-confidence result is saved with provider evidence. If equally ranked candidates point to distinct coordinates, the record is marked `review` with the candidate list and no chosen station coordinates. Otherwise its coordinates may be saved, but the status remains `review`. A geocoder confidence score is evidence about the returned result, not proof that a CSV record and a physical station are identical.

Place matching is a separate step performed for trip requests. It compares already verified CSV stations to Places results by token overlap and distance. The matching service’s transient “verified” result means a name-and-location match within 100 meters; it does not write or change a station’s database verification status. The optimizer applies a further 2-mile route-proximity cutoff.

## Human review and verification

Only users with `stations.change_fuelstation` can use the dedicated admin flows. OPIS identity, coordinates, geocoding status, and provenance are read-only in ordinary station admin editing; dedicated service workflows are the authorized way to resolve a candidate or verify a station.

### Resolve an ambiguous candidate

1. In **Admin → Fuel Stations**, filter to review records and select exactly one record with ambiguous saved candidates.
2. Choose **Resolve one ambiguous geocoding candidate**.
3. Select one saved candidate, confirm its business identity and physical location, and enter a non-empty evidence note and source.
4. Submit. The service validates the selection, matching name tokens, and coordinate ranges within a database transaction. It copies the selected candidate’s name, formatted address, and coordinates into the geocoding fields and writes a `StationCandidateResolutionEvent`.

The station remains `review`. The complete original candidate list and provider provenance are retained; the event also snapshots the original geocoding state.

### Manually verify the station

Candidate resolution and station verification are deliberately separate. After reviewing the resolved coordinates and evidence:

1. Select the single review-status station in the Fuel Stations changelist.
2. Choose **Manually verify one selected station**.
3. Confirm identity and location, provide an evidence note/source, and optionally enter a measured distance.
4. Submit. The service requires valid coordinates and a stored identity-name match, checks the user permission, creates a `StationVerificationEvent` with a station/provenance snapshot, and changes status to `verified` atomically.

Ordinary admin editing cannot directly set status to verified. Geocoder confidence or candidate resolution alone never verifies a station.

```mermaid
stateDiagram-v2
    [*] --> Ungeocoded: CSV import / null status
    Ungeocoded --> ReviewWithCoordinates: one valid geocoder result
    Ungeocoded --> AmbiguousReview: tied locations / candidates saved
    Ungeocoded --> Rejected: no acceptable result
    Rejected --> ReviewWithCoordinates: explicit retry succeeds
    Rejected --> Rejected: explicit retry rejected
    AmbiguousReview --> ReviewWithCoordinates: human resolves saved candidate
    ReviewWithCoordinates --> Verified: separate manual verification
    ReviewWithCoordinates --> ReviewWithCoordinates: place matching does not change DB status
```

## Fuel-stop optimization

`optimize_fuel_stops()` in `trips/services/optimizer.py` defaults to a **500-mile maximum range** and **10 MPG**, giving a **50-gallon tank**. The vehicle starts with a full tank. Partial purchases are supported and capped at tank capacity. Stops and fuel purchases are attributed to the station physically reached before the purchase is made.

The implementation operates on the fixed route’s distance coordinate and verified, Places-matched stations:

1. If remaining route distance is within current fuel range, finish without buying unnecessary fuel.
2. At the start, consider only stations reachable on the full starting tank and choose the lowest-price reachable station (breaking equal-price ties toward the farther one).
3. At a reached station, if a cheaper future station is reachable within the vehicle’s maximum range, purchase only enough to get to the nearest such cheaper station.
4. Otherwise, if the destination is within range, buy only what is needed to reach it.
5. Otherwise fill the tank and travel to the furthest reachable future station. Raise a validation error if none is reachable.

Each purchase records station ID/name/location, price per gallon, gallons purchased, purchase cost, and route position. Per-stop costs are rounded to cents and `projected_refuelling_cost` sums those purchase costs.

`estimated_fuel_cost` has a different meaning: estimated route fuel consumed (`distance / MPG`) multiplied by the average price of optimizer-eligible verified on-route stations. It is an approximate trip fuel-use estimate, not planned purchases or a completed transaction. It is `null` when no eligible station prices are available.

This is a greedy, price-aware strategy, not a general shortest-path solver. It assumes known prices, continuous partial refuelling, full starting fuel, a fixed ordered route, and station positions on that route. The code does not establish a general global-optimality guarantee. Route positions and off-route distances are approximated using the nearest route geometry vertex, and stations farther than 2 miles from the route are discarded.

```mermaid
flowchart TD
    A[Start with full tank] --> B{Destination reachable?}
    B -- Yes --> Z[Finish without buying]
    B -- No --> C{At a station?}
    C -- No --> D{Any station reachable?}
    D -- Yes --> E[Travel to cheapest reachable station]
    E --> B
    D -- No --> X[Route infeasible]
    C -- Yes --> F{Cheaper station reachable?}
    F -- Yes --> G[Buy enough to reach nearest cheaper station]
    G --> H[Travel to that station]
    H --> B
    F -- No --> I{Destination within range?}
    I -- Yes --> J[Buy only fuel needed for destination]
    J --> Z
    I -- No --> K{Any station reachable after filling?}
    K -- Yes --> L[Fill tank and travel to furthest reachable station]
    L --> B
    K -- No --> X
```

## API

### `POST /api/trips/optimize/`

Send JSON with `Content-Type: application/json`. No endpoint-specific authentication or permission classes are defined in the view.

```bash
curl -X POST http://127.0.0.1:8000/api/trips/optimize/ \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json' \
  -d '{"start":"Chicago, IL","destination":"Boston, MA"}'
```

Request fields:

| Field | Type | Validation |
|---|---|---|
| `start` | string | Required, non-blank after trimming, at most 255 characters. |
| `destination` | string | Required, non-blank after trimming, at most 255 characters. |

Successful response fields are returned directly in a DRF `Response` (there is no separate response serializer):

| Field | Contents |
|---|---|
| `origin`, `destination` | Geoapify latitude, longitude, and formatted place text. |
| `route.geometry` | Full route geometry returned by ORS. |
| `route.distance_miles` | ORS route distance converted to miles. |
| `route.duration_seconds` | ORS route duration. |
| `fuel` | Optimizer settings/results, estimated consumption and cost, ordered `fuel_stops`, and projected purchase cost. |
| `stations_discovered` | Number of Geoapify Places features returned (up to 500). |
| `verified_price_matches` | Number of station-to-Places matches before the optimizer’s route-proximity and endpoint filters. |

Each `fuel_stops` item includes `station_id`, `name`, `city`, `state`, coordinates, `price_per_gallon`, `gallons_purchased`, `purchase_cost`, and `route_position_miles`.

Error behavior:

- Invalid or missing input, a location that Geoapify cannot resolve, or an optimizer feasibility error returns HTTP **400**. For example, an impossible itinerary returns a `detail` message: `Insufficient verified fuel stations to complete route.`
- Missing provider configuration returns HTTP **503**.
- Geoapify/ORS request failures or invalid provider responses return HTTP **502** with a generic provider error; provider response bodies and credentials are not returned to clients.
- Other unexpected exceptions are converted to HTTP **500** with `Unable to optimize this trip.`
- Unsupported methods are handled by DRF as method-not-allowed responses.

No live success payload is included here; the response field descriptions above reflect the current view and optimizer.

## External services and request limits

The application reads `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`, `GEOAPIFY_API_KEY`, and `ORS_API_KEY` from the process environment; `python-dotenv` loads values from the repository-root `.env` file. `DJANGO_SECRET_KEY` is required. `DJANGO_DEBUG` defaults to `false`; `DJANGO_ALLOWED_HOSTS` defaults to `localhost,127.0.0.1`. API keys are needed only for live Geoapify/ORS calls. Never commit `.env` or include real keys in logs, requests shared for support, or documentation.

For one uncached trip, the endpoint makes two Geoapify geocoding requests, one ORS directions request, and one Geoapify Places request: four external requests total, including one directions request. If the assessment's two-to-three-call preference counts every geocoding and Places request, this is one request over that target; reducing it safely would require changing or caching a required provider operation. Station-batch geocoding is separate and makes up to one Geoapify request per selected station when `--execute` is supplied. Dry-run candidate selection makes none. Geocoding results and timestamps are stored in the database so the normal command skips already geocoded records; rejected records are retried only when requested.

The Places client uses a simplified copy of the ORS geometry for the Places filter and caps its serialized size at **80 KiB**. The full-resolution ORS geometry remains in the route object, is returned to the caller, and is passed to the optimizer. The Places request accepts a limit up to 500 and the endpoint requests 500, so a response of 500 features may be capped rather than exhaustive. Endpoint and station geocoding are separate requests; route trip results are not cached by this application.

## Installation and local development

Prerequisites: Python 3.14 (the repository environment was checked with 3.14.6), `pip`, Geoapify and ORS API keys for live trip requests, and the included CSV file. The application is configured for SQLite locally.

```bash
git clone <repository-url>
cd fuel-route-optimizer

python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# Create the ignored local environment file and fill in the blank values.
cp .env.example .env
# Set DJANGO_SECRET_KEY to a locally generated random value. For development,
# keep DJANGO_DEBUG=true and the localhost allowed-host defaults.
# Add Geoapify and ORS API keys only if you will make live trip requests.

python manage.py migrate
python manage.py import_fuel_stations
python manage.py createsuperuser
python manage.py check
python manage.py test
python manage.py runserver
```

The API is available at `http://127.0.0.1:8000/api/trips/optimize/`; the Django admin is at `http://127.0.0.1:8000/admin/`. The geocoding command defaults to dry run. A Django secret is required for application startup; API keys are needed for live geocoding, routing, and Places requests, not for migrations or CSV import.

Settings default to `DEBUG=False` and local-only allowed hosts. Set explicit production `DJANGO_ALLOWED_HOSTS`, keep `DJANGO_DEBUG=false`, and provide a strong private `DJANGO_SECRET_KEY` in deployment configuration. The local development `.env` is ignored by Git.

## Tests

Run the project’s Django test suite with:

```bash
python manage.py test
```

Tests cover input validation and API behavior, ORS and Places client handling, long-geometry simplification, station matching, station import/geocoding, manual candidate resolution and verification, and fuel-stop decisions and accounting. External HTTP calls in tests are mocked.
