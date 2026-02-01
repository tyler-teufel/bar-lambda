# lambda/sync_bars/handler.py
"""
AWS Lambda handler for bar sync.
"""

import os
import json
from supabase import create_client

# Import shared logic
from sync_bars_core import sync_city, CITIES


def handler(event, context):
    """
    Lambda entry point.
    
    Event payload:
    {
        "city": "charlotte" | "nyc-east-village" | "all",
        "fetch_details": false,
        "max_results": 100
    }
    """
    # Get config from environment
    supabase_url = os.environ['SUPABASE_URL']
    supabase_key = os.environ['SUPABASE_KEY']
    google_api_key = os.environ['GOOGLE_PLACES_API_KEY']

    # Parse event
    city = event.get('city', 'all')
    fetch_details = event.get('fetch_details', False)
    max_results = event.get('max_results', 100)

    # Initialize clients
    supabase = create_client(supabase_url, supabase_key)

    # Progress logs go to CloudWatch
    def log_progress(msg: str):
        print(f"[SYNC] {msg}")

    # Determine cities to sync
    cities_to_sync = list(CITIES.keys()) if city == 'all' else [city]

    results = []
    for city_slug in cities_to_sync:
        try:
            result = sync_city(
                supabase=supabase,
                google_api_key=google_api_key,
                city_slug=city_slug,
                fetch_details=fetch_details,
                max_results=max_results,
                on_progress=log_progress
            )
            results.append(result)

        except Exception as e:
            results.append({
                'city': city_slug,
                'error': str(e)
            })

    # Summary
    total_bars = sum(r.get('bars_processed', 0) for r in results)
    total_errors = sum(len(r.get('errors', [])) for r in results)

    return {
        'statusCode': 200,
        'body': json.dumps({
            'message': 'Sync complete',
            'total_bars': total_bars,
            'total_errors': total_errors,
            'results': results
        })
    }