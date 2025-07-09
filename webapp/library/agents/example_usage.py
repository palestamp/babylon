#!/usr/bin/env python3
"""
Example usage of the LangGraph book research system.

This script demonstrates how to use the various components of the
LangGraph-based book research system.
"""

import os
import sys
from datetime import datetime, timezone


from .book_research_service import BookResearchService
from .langgraph_provider import LangGraphBookInfoProvider


def example_basic_research():
    """Example of basic book research using identifiers."""
    print("=== Basic Book Research Example ===")

    # Create a service instance
    service = BookResearchService()

    # Research a book by ISBN
    isbn = "9780393089059"  # Odyssey
    print(f"Researching book with ISBN: {isbn}")

    result = service.research_book_by_identifier(isbn=isbn)

    if result["success"]:
        book_info = result["book_info"]
        print(f"✓ Found: {book_info.title} by {book_info.author}")
        print(f"  Publisher: {book_info.publisher}")
        print(f"  Year: {book_info.publish_year}")
        print(f"  Pages: {book_info.number_of_pages}")

        # Check price information
        price_list = result["price_list"]
        print(price_list)
        if price_list and price_list.prices:
            best_price = min(
                price_list.prices, key=lambda p: p.book_price + p.shipping_cost
            )
            total = (best_price.book_price + best_price.shipping_cost) / 100
            print(f"  Best price: €{total:.2f} from {best_price.distributor}")
    else:
        print(f"✗ Research failed: {result['error']}")


def example_goodreads_research():
    """Example of research using Goodreads ID."""
    print("\n=== Goodreads Research Example ===")

    service = BookResearchService()

    # Research using Goodreads ID
    goodreads_id = "5907"  # The Hobbit on Goodreads
    print(f"Researching book with Goodreads ID: {goodreads_id}")

    result = service.research_book_by_identifier(goodreads_id=goodreads_id)

    if result["success"]:
        book_info = result["book_info"]
        print(f"✓ Found: {book_info.title} by {book_info.author}")

        # Check reviews
        reviews = result["reviews"]
        if reviews:
            avg_rating = sum(r.rating for r in reviews if r.rating) / len(
                [r for r in reviews if r.rating]
            )
            print(f"  Average rating: {avg_rating:.1f}/5")
            for review in reviews:
                if review.rating:
                    print(
                        f"    {review.source}: {review.rating}/5 ({review.review_count} reviews)"
                    )
    else:
        print(f"✗ Research failed: {result['error']}")


def example_provider_interface():
    """Example of using the provider interface for backward compatibility."""
    print("\n=== Provider Interface Example ===")

    # Create provider instance
    provider = LangGraphBookInfoProvider()

    print(f"Provider: {provider.name} (priority: {provider.priority})")

    # Get book info
    isbn = "9780345816023"
    book_info = provider.get_book_info(isbn=isbn)

    if book_info:
        print(f"✓ Book info: {book_info.title}")
        print(f"  Has image: {'Yes' if book_info.image_link else 'No'}")
        print(
            f"  Description length: {len(book_info.description) if book_info.description else 0} chars"
        )

    # Get price list
    price_list = provider.get_price_list(isbn)
    if price_list:
        print(f"✓ Found {len(price_list.prices)} prices")


def main():
    """Main example runner."""
    print("LangGraph Book Research System - Example Usage")
    print("=" * 60)

    # Run examples
    try:
        example_basic_research()
        # example_goodreads_research()
        # example_provider_interface()

        print("\n" + "=" * 60)
        print("✓ All examples completed successfully!")

    except Exception as e:
        print(f"\n❌ Example failed: {e}")
        import traceback

        traceback.print_exc()


if __name__ == "__main__":
    main()
