import json
import logging
import time
import typing as t
from datetime import datetime, timezone

import openai
from openai import OpenAI

from ..models import BookInfo, PriceList, PricePoint, to_language_code
from .config import AIConfig
from .brave_search import BraveSearchMCP
from .image_validator import ImageURLValidator

logger = logging.getLogger(__name__)


class OpenAIBookClient:
    """OpenAI client for retrieving book information using web search."""

    def __init__(self, config: AIConfig):
        self.config = config
        if not config.has_openai_key:
            raise ValueError("OpenAI API key is required")
        self.client = OpenAI(api_key=config.openai_api_key)
        
        # Initialize web search MCP client if API key is available
        self.search_client = None
        if config.has_brave_search_key:
            try:
                self.search_client = BraveSearchMCP(config.brave_search_api_key)
            except Exception as e:
                logger.warning(f"Failed to initialize Brave Search MCP client: {e}")
        else:
            logger.warning("Brave Search API key not available - web search will be disabled")
        
        # Initialize image URL validator
        self.image_validator = ImageURLValidator()

    def get_book_info(
        self, isbn: t.Optional[str] = None, goodreads_id: t.Optional[str] = None
    ) -> t.Optional[BookInfo]:
        """Get book information using OpenAI with web search."""
        if not isbn and not goodreads_id:
            return None

        # Prepare tools for OpenAI function calling
        tools = None
        if self.search_client:
            tools = self.search_client.get_tools()

        prompt = self._build_book_info_prompt(isbn, goodreads_id)

        print(prompt)

        for attempt in range(self.config.retry_attempts):
            try:
                # Create base request parameters
                request_params = {
                    "model": self.config.openai_model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a book information assistant. Your primary task is to find comprehensive book information including a direct, downloadable book cover image URL. Use the available search tools to find accurate, up-to-date information from multiple sources. Always prioritize finding a valid image_link that points directly to a downloadable image file.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": self.config.openai_temperature,
                    "max_tokens": self.config.openai_max_tokens,
                    "timeout": self.config.openai_timeout,
                }
                
                # Add tools if available
                if tools:
                    request_params["tools"] = tools
                    request_params["tool_choice"] = "auto"

                response = self.client.chat.completions.create(**request_params)

                # Handle tool calls if present
                if response.choices[0].message.tool_calls:
                    messages = [
                        {
                            "role": "system",
                            "content": "You are a book information assistant. Your primary task is to find comprehensive book information including a direct, downloadable book cover image URL. Use the available search tools to find accurate, up-to-date information from multiple sources. Always prioritize finding a valid image_link that points directly to a downloadable image file.",
                        },
                        {"role": "user", "content": prompt},
                        response.choices[0].message
                    ]
                    
                    # Execute tool calls
                    for tool_call in response.choices[0].message.tool_calls:
                        if self.search_client:
                            try:
                                tool_result = self.search_client.execute_tool(
                                    tool_call.function.name,
                                    json.loads(tool_call.function.arguments)
                                )
                                messages.append({
                                    "tool_call_id": tool_call.id,
                                    "role": "tool",
                                    "name": tool_call.function.name,
                                    "content": tool_result
                                })
                            except Exception as e:
                                logger.warning(f"Tool execution failed: {e}")
                                messages.append({
                                    "tool_call_id": tool_call.id,
                                    "role": "tool",
                                    "name": tool_call.function.name,
                                    "content": json.dumps({"error": str(e)})
                                })
                    
                    # Get final response after tool calls
                    final_response = self.client.chat.completions.create(
                        model=self.config.openai_model,
                        messages=messages,
                        temperature=self.config.openai_temperature,
                        max_tokens=self.config.openai_max_tokens,
                        timeout=self.config.openai_timeout,
                    )
                    
                    content = final_response.choices[0].message.content
                else:
                    content = response.choices[0].message.content
                
                if not content:
                    return None
                print(content)
                return self._parse_book_info_response(content, isbn, goodreads_id)

            except Exception as e:
                logger.warning(f"OpenAI request failed (attempt {attempt + 1}): {e}")
                if attempt < self.config.retry_attempts - 1:
                    time.sleep(self.config.retry_delay)

        return None

    def get_price_list(self, isbn: str) -> t.Optional[PriceList]:
        """Get current book pricing using OpenAI with web search."""
        if not isbn:
            return None

        # Prepare tools for OpenAI function calling
        tools = None
        if self.search_client:
            tools = self.search_client.get_tools()

        prompt = self._build_price_prompt(isbn)

        for attempt in range(self.config.retry_attempts):
            try:
                # Create base request parameters
                request_params = {
                    "model": self.config.openai_model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a book pricing assistant. Use the available search tools to find current book prices and return them in the exact JSON format requested.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": self.config.openai_temperature,
                    "max_tokens": self.config.openai_max_tokens,
                    "timeout": self.config.openai_timeout,
                }
                
                # Add tools if available
                if tools:
                    request_params["tools"] = tools
                    request_params["tool_choice"] = "auto"

                response = self.client.chat.completions.create(**request_params)

                # Handle tool calls if present
                if response.choices[0].message.tool_calls:
                    messages = [
                        {
                            "role": "system",
                            "content": "You are a book pricing assistant. Use the available search tools to find current book prices and return them in the exact JSON format requested.",
                        },
                        {"role": "user", "content": prompt},
                        response.choices[0].message
                    ]
                    
                    # Execute tool calls
                    for tool_call in response.choices[0].message.tool_calls:
                        if self.search_client:
                            try:
                                tool_result = self.search_client.execute_tool(
                                    tool_call.function.name,
                                    json.loads(tool_call.function.arguments)
                                )
                                messages.append({
                                    "tool_call_id": tool_call.id,
                                    "role": "tool",
                                    "name": tool_call.function.name,
                                    "content": tool_result
                                })
                            except Exception as e:
                                logger.warning(f"Tool execution failed: {e}")
                                messages.append({
                                    "tool_call_id": tool_call.id,
                                    "role": "tool",
                                    "name": tool_call.function.name,
                                    "content": json.dumps({"error": str(e)})
                                })
                    
                    # Get final response after tool calls
                    final_response = self.client.chat.completions.create(
                        model=self.config.openai_model,
                        messages=messages,
                        temperature=self.config.openai_temperature,
                        max_tokens=self.config.openai_max_tokens,
                        timeout=self.config.openai_timeout,
                    )
                    
                    content = final_response.choices[0].message.content
                else:
                    content = response.choices[0].message.content
                
                if not content:
                    return None

                return self._parse_price_response(content)

            except Exception as e:
                logger.warning(
                    f"OpenAI price request failed (attempt {attempt + 1}): {e}"
                )
                if attempt < self.config.retry_attempts - 1:
                    time.sleep(self.config.retry_delay)

        return None

    def _build_book_info_prompt(
        self, isbn: t.Optional[str], goodreads_id: t.Optional[str]
    ) -> str:
        """Build prompt for book information retrieval."""
        # Build specific search instructions based on available identifiers
        if goodreads_id:
            search_instruction = f"""
CRITICAL INSTRUCTION: You MUST access this EXACT URL: https://www.goodreads.com/book/show/{goodreads_id}
DO NOT use any other method. GO DIRECTLY to this URL: https://www.goodreads.com/book/show/{goodreads_id}

Extract information from this specific book page ONLY. This is Goodreads book ID {goodreads_id}.
{f"Verify the ISBN matches: {isbn}" if isbn else ""}

WARNING: Using any other search method or URL will result in the WRONG book. You must use the exact URL provided above."""

        elif isbn:
            search_instruction = f"Search for the book with ISBN: {isbn}"
        else:
            search_instruction = "Search for the book"

        return f"""
{search_instruction}

Use the available search tools to find comprehensive book information from multiple sources. 

CRITICAL: For the image_link field, you MUST find a direct, downloadable image URL that:
1. Ends with .jpg, .jpeg, .png, or .gif
2. Is publicly accessible without authentication
3. Can be directly downloaded by a web browser
4. Use the search_book_images tool specifically to find suitable image URLs
5. Avoid URLs from sites that require login or have access restrictions
6. Prefer URLs from open libraries, official publisher sites, or public book databases

Examples of GOOD image URLs:
- https://covers.openlibrary.org/b/isbn/9780123456789-L.jpg
- https://images-na.ssl-images-amazon.com/images/I/51abc123456789.jpg
- https://bookdepository.com/book-covers/123456789.jpg

Examples of BAD image URLs (DO NOT USE):
- URLs that redirect to login pages
- URLs that return 403 Forbidden errors
- URLs that require user authentication
- Thumbnail or preview URLs from restricted sites

Please return the information in this exact JSON format:
{{
    "isbn": "string or null",
    "title": "string or null", 
    "description": "string or null",
    "author": "string or null",
    "publisher": "string or null",
    "publish_year": "integer or null",
    "first_publish_year": "integer or null",
    "language_code": "string or null (use 'en' for English, 'ru' for Russian, etc.)",
    "number_of_pages": "integer or null",
    "goodreads_id": "string or null",
    "image_link": "string or null (MUST be direct downloadable image URL)"
}}

No additional text.
"""

    def _build_price_prompt(self, isbn: str) -> str:
        """Build prompt for price information retrieval."""
        return f"""
Find current pricing information for the book with ISBN: {isbn}.

Use the available search tools to find prices from multiple online book retailers and distributors that sell books. Shipping will always be to the Netherlands. Return the information in this exact JSON format:
{{
    "prices": [
        {{
            "distributor": "string (e.g., Amazon, Barnes & Noble, etc.)",
            "book_price": "integer in cents (e.g., 1999 for €19.99)",
            "shipping_cost": "integer in cents (e.g., 299 for €2.99, 0 for free)"
        }}
    ]
}}

Include at least 3-5 different distributors if available. Convert all prices to cents (multiply by 100).
Focus on new book prices, not used copies. Return only the JSON, no additional text.
"""

    def _parse_book_info_response(
        self, content: str, isbn: t.Optional[str], goodreads_id: t.Optional[str]
    ) -> t.Optional[BookInfo]:
        """Parse OpenAI response into BookInfo object."""
        try:
            # Extract JSON from response
            json_start = content.find("{")
            json_end = content.rfind("}") + 1
            if json_start == -1 or json_end == 0:
                return None

            json_str = content[json_start:json_end]
            data = json.loads(json_str)

            print(data)
            
            # Validate and fix image URL
            primary_image_url = data.get("image_link")
            valid_image_url = self.image_validator.find_valid_image_url(
                primary_image_url,
                isbn=data.get("isbn") or isbn,
                title=data.get("title"),
                author=data.get("author")
            )
            
            return BookInfo(
                isbn=data.get("isbn") or isbn,
                title=data.get("title"),
                description=data.get("description"),
                author=data.get("author"),
                publisher=data.get("publisher"),
                publish_year=data.get("publish_year"),
                first_publish_year=data.get("first_publish_year"),
                language_code=to_language_code(data.get("language_code")),
                number_of_pages=data.get("number_of_pages"),
                goodreads_id=data.get("goodreads_id") or goodreads_id,
                image_link=valid_image_url,
            )

        except Exception as e:
            logger.error(f"Failed to parse OpenAI book info response: {e}")
            return None

    def _parse_price_response(self, content: str) -> t.Optional[PriceList]:
        """Parse OpenAI price response into PriceList object."""
        try:
            # Extract JSON from response
            json_start = content.find("{")
            json_end = content.rfind("}") + 1
            if json_start == -1 or json_end == 0:
                return None

            json_str = content[json_start:json_end]
            print(json_str)
            data = json.loads(json_str)

            price_points = []
            for price_data in data.get("prices", []):
                try:
                    book_price = (
                        int(price_data["book_price"]) if price_data["book_price"] else 0
                    )
                    shipping_cost = (
                        int(price_data["shipping_cost"])
                        if price_data["shipping_cost"]
                        else 0
                    )

                    price_points.append(
                        PricePoint(
                            distributor=price_data["distributor"],
                            book_price=book_price,
                            shipping_cost=shipping_cost,
                        )
                    )
                except (ValueError, TypeError, KeyError) as e:
                    logger.warning(
                        f"Invalid price data in response: {price_data}, error: {e}"
                    )
                    continue

            return PriceList(timestamp=datetime.now(timezone.utc), prices=price_points)

        except Exception as e:
            logger.error(f"Failed to parse OpenAI price response: {e}")
            return None
