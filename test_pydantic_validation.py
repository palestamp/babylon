#!/usr/bin/env python3
"""
Simple test script to verify Pydantic validation works correctly.
"""

import sys
import os
sys.path.append('/Users/stas/projects/babylon/webapp')

# Set up Django environment
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'webapp.settings')
os.environ.setdefault('DJANGO_DEVELOPMENT', '1')

import django
django.setup()

from herodotus.schemas import DateRangeQueryParams
from datetime import datetime

def test_pydantic_validation():
    print("Testing Pydantic validation...")
    
    # Test 1: Valid date formats
    try:
        params1 = DateRangeQueryParams(
            start_date="2023-01-01",
            end_date="2023-12-31"
        )
        print(f"✓ YYYY-MM-DD format works: {params1.start_date}, {params1.end_date}")
    except Exception as e:
        print(f"✗ YYYY-MM-DD format failed: {e}")
    
    # Test 2: Valid datetime formats
    try:
        params2 = DateRangeQueryParams(
            start_date="2023-01-01 12:00",
            end_date="2023-12-31 18:30"
        )
        print(f"✓ YYYY-MM-DD HH:MM format works: {params2.start_date}, {params2.end_date}")
    except Exception as e:
        print(f"✗ YYYY-MM-DD HH:MM format failed: {e}")
    
    # Test 3: None values
    try:
        params3 = DateRangeQueryParams(
            start_date=None,
            end_date=None
        )
        print(f"✓ None values work: {params3.start_date}, {params3.end_date}")
    except Exception as e:
        print(f"✗ None values failed: {e}")
    
    # Test 4: Empty strings (should be converted to None)
    try:
        params4 = DateRangeQueryParams(
            start_date="",
            end_date=""
        )
        print(f"✓ Empty strings work: {params4.start_date}, {params4.end_date}")
    except Exception as e:
        print(f"✗ Empty strings failed: {e}")
    
    # Test 5: Invalid date format
    try:
        params5 = DateRangeQueryParams(
            start_date="invalid-date",
            end_date="2023-12-31"
        )
        print(f"✗ Invalid date should have failed but didn't: {params5.start_date}")
    except Exception as e:
        print(f"✓ Invalid date format correctly rejected: {e}")
    
    # Test 6: Date range validation
    try:
        params6 = DateRangeQueryParams(
            start_date="2023-12-31",
            end_date="2023-01-01"
        )
        params6.validate_date_range()
        print(f"✗ Invalid date range should have failed but didn't")
    except Exception as e:
        print(f"✓ Invalid date range correctly rejected: {e}")

if __name__ == "__main__":
    test_pydantic_validation()