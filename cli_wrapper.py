#!/usr/bin/env python3
# scripts/sync_bars_cli.py
"""
CLI tool for local bar sync development/testing.
"""

import os
import sys
import argparse

from dotenv import load_dotenv
from supabase import create_client

from sync_bars_core import sync_city, CITIES


def main():
    load_dotenv()

    parser = argparse.ArgumentParser(description='Sync bar data from Google Places to Supabase')
    parser.add_argument(
        '--city',
        choices=list(CITIES.keys()) + ['all'],
        default='all',
        help='City to sync'
    )
    parser.add_argument(
        '--fetch-details',
        action='store_true',
        help='Fetch full details (more API calls)'
    )
    parser.add_argument(
        '--max-results',
        type=int,
        default=100,
        help='Maximum bars per city'
    )

    args = parser.parse_args()

    # Validate environment
    required = ['SUPABASE_URL', 'SUPABASE_KEY', 'GOOGLE_PLACES_API_KEY']
    missing = [v for v in required if not os.environ.get(v)]

    if missing:
        print(f"❌ Missing environment variables: {', '.join(missing)}")
        sys.exit(1)

    supabase = create_client(
        os.environ['SUPABASE_URL'],
        os.environ['SUPABASE_KEY']
    )

    cities_to_sync = list(CITIES.keys()) if args.city == 'all' else [args.city]

    for city_slug in cities_to_sync:
        print(f"\n{'='*50}")
        print(f"Syncing {city_slug.upper()}")
        print('='*50)

        result = sync_city(
            supabase=supabase,
            google_api_key=os.environ['GOOGLE_PLACES_API_KEY'],
            city_slug=city_slug,
            fetch_details=args.fetch_details,
            max_results=args.max_results,
            on_progress=lambda msg: print(f"  {msg}")
        )

        print(f"\n  Results:")
        print(f"    Places found: {result['places_found']}")
        print(f"    Bars synced: {result['inserted']}")
        print(f"    Errors: {len(result['errors'])}")

    print("\n✅ Done!")


if __name__ == '__main__':
    main()