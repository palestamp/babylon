#!/usr/bin/env python3
"""
Test script to verify AI populate integration with existing dataclasses.
"""

import os
import sys
import logging
from datetime import datetime

# Add the webapp directory to the path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..')))

from library.populate.populate_ai import AIBookInfoProvider
from library.populate.populate_ai.config import AIConfig
from library.populate.models import BookInfo, PriceList

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def test_dataclass_compatibility():
    """Test that AI provider returns compatible dataclasses."""
    logger.info("Testing dataclass compatibility...")
    
    # Test BookInfo creation
    book_info = BookInfo(
        isbn="9780134685991",
        title="Effective Java",
        author="Joshua Bloch",
        publisher="Addison-Wesley",
        publish_year=2017,
        language_code="en",
        number_of_pages=412
    )
    
    # Test merge functionality
    partial_info = BookInfo(
        isbn="9780134685991",
        description="A comprehensive guide to Java programming",
        goodreads_id="123456"
    )
    
    merged = book_info.merge_fields_if_none(partial_info)
    
    logger.info(f"Original title: {book_info.title}")
    logger.info(f"Merged description: {merged.description}")
    logger.info(f"Merged goodreads_id: {merged.goodreads_id}")
    
    assert merged.title == "Effective Java"
    assert merged.description == "A comprehensive guide to Java programming"
    assert merged.goodreads_id == "123456"
    
    logger.info("✓ Dataclass compatibility test passed")


def test_ai_provider_initialization():
    """Test AI provider initialization with and without API keys."""
    logger.info("Testing AI provider initialization...")
    
    # Test with default config
    config = AIConfig()
    logger.info(f"Has OpenAI key: {config.has_openai_key}")
    logger.info(f"Has Anthropic key: {config.has_anthropic_key}")
    
    if config.has_openai_key or config.has_anthropic_key:
        provider = AIBookInfoProvider(config)
        logger.info("✓ AI provider initialized successfully")
    else:
        logger.warning("⚠ No API keys found - skipping provider initialization")
    
    # Test with custom config
    custom_config = AIConfig(
        openai_model="gpt-4",
        anthropic_model="claude-3-5-sonnet-20241022",
        retry_attempts=2,
        retry_delay=0.5
    )
    
    logger.info(f"Custom config - OpenAI model: {custom_config.openai_model}")
    logger.info(f"Custom config - Anthropic model: {custom_config.anthropic_model}")
    logger.info("✓ Custom config test passed")


def test_mock_response_parsing():
    """Test response parsing with mock data."""
    logger.info("Testing response parsing...")
    
    # Mock response data that would come from AI models
    mock_book_data = {
        "isbn": "9780134685991",
        "title": "Effective Java",
        "description": "A comprehensive guide to Java programming best practices",
        "author": "Joshua Bloch",
        "publisher": "Addison-Wesley Professional",
        "publish_year": 2017,
        "first_publish_year": 2001,
        "language_code": "en",
        "number_of_pages": 412,
        "goodreads_id": "105099",
        "image_link": "https://images.example.com/effective-java.jpg"
    }
    
    # Create BookInfo from mock data
    book_info = BookInfo(**mock_book_data)
    
    logger.info(f"Created BookInfo: {book_info.title} by {book_info.author}")
    logger.info(f"ISBN: {book_info.isbn}, Pages: {book_info.number_of_pages}")
    
    # Test as_dict method
    book_dict = book_info.as_dict()
    assert book_dict['title'] == "Effective Java"
    assert book_dict['author'] == "Joshua Bloch"
    
    logger.info("✓ Response parsing test passed")


def main():
    """Run all integration tests."""
    logger.info("=== AI Populate Integration Tests ===")
    
    try:
        test_dataclass_compatibility()
        test_ai_provider_initialization()
        test_mock_response_parsing()
        
        logger.info("=== All tests passed! ===")
        
    except Exception as e:
        logger.error(f"Test failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()