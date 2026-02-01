# scripts/sync_bars_core.py
"""
Core bar sync logic. No CLI, no Lambda—just pure functions.
"""

import os
import time
import requests
from typing import Optional
from dataclasses import dataclass, asdict
from supabase import create_client, Client

# =============================================================================
# CONFIGURATION
# =============================================================================

INCLUDED_TYPES = {'bar', 'night_club', 'brewery'}

EXCLUDED_TYPES = {
    'liquor_store',
    'convenience_store',
    'grocery_or_supermarket',
    'supermarket',
    'meal_delivery',
    'meal_takeaway',
    'gas_station',
    'lodging',
}

MIN_RATING = 3.5
MIN_REVIEWS = 5

CITIES = {
    'charlotte': {
        'name': 'Charlotte',
        'center': {'lat': 35.2271, 'lng': -80.8431},
        'radius': 12000,
        'timezone': 'America/New_York',
    },
    'nyc-east-village': {
        'name': 'East Village',
        'center': {'lat': 40.7264, 'lng': -73.9838},
        'radius': 1500,
        'timezone': 'America/New_York',
    },
}


# =============================================================================
# DATA MODELS
# =============================================================================

@dataclass
class Bar:
    google_place_id: str
    name: str
    address: str
    latitude: float
    longitude: float
    types: list[str]
    price_level: Optional[int] = None
    rating: Optional[float] = None
    total_ratings: Optional[int] = None
    phone: Optional[str] = None
    website: Optional[str] = None
    hours: Optional[dict] = None
    primary_image_url: Optional[str] = None


# =============================================================================
# GOOGLE PLACES API
# =============================================================================

def fetch_places_nearby(
    api_key: str,
    lat: float,
    lng: float,
    radius: int,
    place_type: str,
    page_token: str = None
) -> dict:
    """Fetch places from Google Places Nearby Search API."""
    url = 'https://maps.googleapis.com/maps/api/place/nearbysearch/json'

    if page_token:
        params = {'key': api_key, 'pagetoken': page_token}
    else:
        params = {
            'key': api_key,
            'location': f'{lat},{lng}',
            'radius': radius,
            'type': place_type,
        }

    response = requests.get(url, params=params)
    response.raise_for_status()
    return response.json()


def fetch_place_details(api_key: str, place_id: str) -> dict:
    """Fetch detailed info for a specific place."""
    url = 'https://maps.googleapis.com/maps/api/place/details/json'

    params = {
        'key': api_key,
        'place_id': place_id,
        'fields': ','.join([
            'place_id', 'name', 'formatted_address', 'geometry', 'types',
            'price_level', 'rating', 'user_ratings_total',
            'formatted_phone_number', 'website', 'opening_hours', 'photos',
        ])
    }

    response = requests.get(url, params=params)
    response.raise_for_status()
    return response.json().get('result', {})


def fetch_all_places_for_city(
    api_key: str,
    city_config: dict,
    max_results: int = 100,
    on_progress: callable = None
) -> list[dict]:
    """
    Fetch all places for a city across all INCLUDED_TYPES.
    
    Args:
        api_key: Google Places API key
        city_config: City configuration dict
        max_results: Maximum places to return
        on_progress: Optional callback(message: str) for progress updates
    """
    all_places = []
    seen_place_ids = set()

    def log(msg: str):
        if on_progress:
            on_progress(msg)

    for place_type in INCLUDED_TYPES:
        log(f"Searching for type: {place_type}")

        page_token = None
        type_count = 0

        while True:
            result = fetch_places_nearby(
                api_key=api_key,
                lat=city_config['center']['lat'],
                lng=city_config['center']['lng'],
                radius=city_config['radius'],
                place_type=place_type,
                page_token=page_token
            )

            for place in result.get('results', []):
                place_id = place.get('place_id')

                if place_id in seen_place_ids:
                    continue

                place_types = set(place.get('types', []))
                if place_types & EXCLUDED_TYPES:
                    print(f"  Skipping excluded place: {place.get('name')}")
                    continue

                if not (place_types & INCLUDED_TYPES):
                    print(f"  Skipping non-included place: {place.get('name')} - types: {place_types}")
                    continue

                rating = place.get('rating', 0)
                reviews = place.get('user_ratings_total', 0)

                if rating < MIN_RATING or reviews < MIN_REVIEWS:
                    continue

                seen_place_ids.add(place_id)
                all_places.append(place)
                type_count += 1

            page_token = result.get('next_page_token')

            if not page_token or len(all_places) >= max_results:
                break

            time.sleep(2)

        log(f"Found {type_count} unique {place_type}(s)")

    log(f"Total unique places: {len(all_places)}")
    return all_places[:max_results]


# =============================================================================
# TRANSFORMATION
# =============================================================================

def transform_place_to_bar(place: dict, details: dict = None, api_key: str = None) -> Bar:
    """Transform Google Places data to our Bar model."""
    data = details or place
    location = data.get('geometry', {}).get('location', {})

    hours = None
    if details and 'opening_hours' in details:
        hours = parse_opening_hours(details['opening_hours'])

    photo_url = None
    if api_key and details and details.get('photos'):
        photo_ref = details['photos'][0].get('photo_reference')
        if photo_ref:
            photo_url = (
                f"https://maps.googleapis.com/maps/api/place/photo"
                f"?maxwidth=800&photo_reference={photo_ref}&key={api_key}"
            )

    relevant_types = [t for t in data.get('types', []) if t in INCLUDED_TYPES]

    return Bar(
        google_place_id=data.get('place_id'),
        name=data.get('name'),
        address=data.get('formatted_address') or data.get('vicinity'),
        latitude=location.get('lat'),
        longitude=location.get('lng'),
        types=relevant_types,
        price_level=data.get('price_level'),
        rating=data.get('rating'),
        total_ratings=data.get('user_ratings_total'),
        phone=details.get('formatted_phone_number') if details else None,
        website=details.get('website') if details else None,
        hours=hours,
        primary_image_url=photo_url,
    )


def parse_opening_hours(hours_data: dict) -> Optional[dict]:
    """Parse Google's opening_hours into our schema format."""
    if not hours_data or 'periods' not in hours_data:
        return None

    days = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday']
    result = {}

    for period in hours_data.get('periods', []):
        open_info = period.get('open', {})
        close_info = period.get('close', {})

        day_num = open_info.get('day')
        if day_num is None:
            continue

        day_name = days[day_num]
        open_time = open_info.get('time', '0000')
        close_time = close_info.get('time', '2359')

        result[day_name] = {
            'open': f"{open_time[:2]}:{open_time[2:]}",
            'close': f"{close_time[:2]}:{close_time[2:]}",
        }

    return result if result else None


# =============================================================================
# SUPABASE OPERATIONS
# =============================================================================

def ensure_city_exists(supabase: Client, city_slug: str, city_config: dict) -> str:
    """Ensure city exists in DB, return city_id."""
    result = supabase.table('cities').upsert({
        'slug': city_slug,
        'name': city_config['name'],
        'timezone': city_config['timezone'],
        'bounds': {
            'center': city_config['center'],
            'radius': city_config['radius'],
        },
        'is_active': True,
    }, on_conflict='slug').execute()

    return result.data[0]['id']


def upsert_bars_to_supabase(supabase: Client, city_id: str, bars: list[Bar]) -> dict:
    """Upsert bars to Supabase, return stats."""
    inserted = 0
    errors = []

    for bar in bars:
        try:
            bar_data = asdict(bar)
            bar_data['city_id'] = city_id
            bar_data['is_active'] = True

            supabase.table('bars').upsert(
                bar_data,
                on_conflict='google_place_id'
            ).execute()

            inserted += 1

        except Exception as e:
            errors.append({
                'place_id': bar.google_place_id,
                'name': bar.name,
                'error': str(e)
            })

    return {'inserted': inserted, 'errors': errors}


def soft_delete_bars(supabase: Client, city_id: str, active_place_ids: set):
    """Soft delete bars not in active_place_ids for the city."""
    deleted = 0
    errors = []

    return

def retrieve_bars_by_name(supabase: Client, palce_names: list[str]) -> list[dict]:
    """Retrieve bars from Supabase by their names."""
    try:
        response = supabase.table('bars')\
            .select('*')\
            .in_('name', palce_names)\
            .execute()
        return response.data
    except Exception as e:
        print(f"Error retrieving bars by name: {e}")
        return []

# =============================================================================
# MAIN SYNC FUNCTION
# =============================================================================

def sync_city(
    supabase: Client,
    google_api_key: str,
    city_slug: str,
    fetch_details: bool = False,
    max_results: int = 100,
    on_progress: callable = None
) -> dict:
    """
    Sync all bars for a city.
    
    Args:
        supabase: Supabase client
        google_api_key: Google Places API key
        city_slug: City identifier (e.g., 'charlotte')
        fetch_details: Whether to fetch full place details
        max_results: Maximum bars to sync
        on_progress: Optional callback for progress updates
    
    Returns:
        Dict with sync statistics
    """
    city_config = CITIES.get(city_slug)
    if not city_config:
        raise ValueError(f"Unknown city: {city_slug}. Available: {list(CITIES.keys())}")

    def log(msg: str):
        if on_progress:
            on_progress(msg)

    log(f"Syncing {city_config['name']}...")

    # Fetch places from Google
    places = fetch_all_places_for_city(
        api_key=google_api_key,
        city_config=city_config,
        max_results=max_results,
        on_progress=on_progress
    )

    # Transform to Bar objects
    bars = []
    for i, place in enumerate(places):
        details = None

        if fetch_details:
            try:
                log(f"Fetching details ({i+1}/{len(places)}): {place.get('name')}")
                details = fetch_place_details(google_api_key, place['place_id'])
                time.sleep(0.1)
            except Exception as e:
                log(f"Failed to fetch details for {place.get('name')}: {e}")

        bar = transform_place_to_bar(place, details, google_api_key)
        bars.append(bar)

    # Ensure city exists and get ID
    city_id = ensure_city_exists(supabase, city_slug, city_config)

    # Upsert bars
    stats = upsert_bars_to_supabase(supabase, city_id, bars)

    return {
        'city': city_slug,
        'city_name': city_config['name'],
        'places_found': len(places),
        'bars_processed': len(bars),
        **stats,
    }