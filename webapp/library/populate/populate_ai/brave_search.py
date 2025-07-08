import os
import requests
import logging
import json
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)


class BraveSearchMCP:
    """Brave Search client that exposes search functionality as MCP tools for OpenAI function calling."""

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.environ.get("BRAVE_SEARCH_API_KEY")
        if not self.api_key:
            raise ValueError(
                "Brave Search API key is required. Set BRAVE_SEARCH_API_KEY environment variable."
            )

        self.base_url = "https://api.search.brave.com/res/v1/web/search"
        self.headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": self.api_key,
        }

    def get_tools(self) -> List[Dict[str, Any]]:
        """
        Get OpenAI function calling tool definitions for search capabilities.

        Returns:
            List of tool definitions for OpenAI function calling
        """
        return [
            {
                "type": "function",
                "function": {
                    "name": "search_web",
                    "description": "Search the web for information using Brave Search API",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {
                                "type": "string",
                                "description": "The search query string",
                            },
                            "count": {
                                "type": "integer",
                                "description": "Maximum number of results to return (default: 10, max: 20)",
                                "default": 10,
                            },
                        },
                        "required": ["query"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_book_info",
                    "description": "Search for book information using ISBN or Goodreads ID",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "isbn": {
                                "type": "string",
                                "description": "Book ISBN number",
                            },
                            "goodreads_id": {
                                "type": "string",
                                "description": "Goodreads book ID",
                            },
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_book_images",
                    "description": "Search for direct downloadable book cover images",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "isbn": {
                                "type": "string",
                                "description": "Book ISBN number",
                            },
                            "title": {"type": "string", "description": "Book title"},
                            "author": {"type": "string", "description": "Book author"},
                        },
                        "required": [],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_book_prices",
                    "description": "Search for book prices across online retailers",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "isbn": {
                                "type": "string",
                                "description": "Book ISBN number",
                            },
                            "title": {"type": "string", "description": "Book title"},
                            "author": {"type": "string", "description": "Book author"},
                        },
                        "required": [],
                    },
                },
            },
        ]

    def execute_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        """
        Execute a search tool function.

        Args:
            tool_name: Name of the tool to execute
            arguments: Arguments for the tool

        Returns:
            JSON string with search results
        """
        try:
            if tool_name == "search_web":
                return self._search_web(**arguments)
            elif tool_name == "search_book_info":
                return self._search_book_info(**arguments)
            elif tool_name == "search_book_images":
                return self._search_book_images(**arguments)
            elif tool_name == "search_book_prices":
                return self._search_book_prices(**arguments)
            else:
                return json.dumps({"error": f"Unknown tool: {tool_name}"})
        except Exception as e:
            logger.error(f"Error executing tool {tool_name}: {e}")
            return json.dumps({"error": str(e)})

    def _search_web(self, query: str, count: int = 10, **kwargs) -> str:
        """
        Perform web search using Brave Search API.

        Args:
            query: Search query string
            count: Maximum number of results to return

        Returns:
            JSON string with search results
        """
        try:
            params = {
                "q": query,
                "count": min(count, 20),  # Brave API has a maximum of 20 results
                "search_lang": "en",
                "country": "NL",
                "safesearch": "moderate",
                "text_decorations": False,
                "spellcheck": True,
            }

            response = requests.get(
                self.base_url, headers=self.headers, params=params, timeout=10
            )

            if response.status_code != 200:
                logger.error(
                    f"Brave Search API error: {response.status_code} - {response.text}"
                )
                return json.dumps(
                    {"error": f"Search API error: {response.status_code}"}
                )

            data = response.json()
            results = []

            # Extract web results
            web_results = data.get("web", {}).get("results", [])
            for result in web_results:
                search_result = {
                    "title": result.get("title", ""),
                    "url": result.get("url", ""),
                    "description": result.get("description", ""),
                    "snippet": result.get("description", ""),
                }
                results.append(search_result)

            logger.info(
                f"Brave Search returned {len(results)} results for query: {query}"
            )
            return json.dumps(
                {"results": results, "query": query, "count": len(results)}
            )

        except requests.exceptions.RequestException as e:
            logger.error(f"Network error during Brave Search: {e}")
            return json.dumps({"error": f"Network error: {str(e)}"})
        except Exception as e:
            logger.error(f"Unexpected error during Brave Search: {e}")
            return json.dumps({"error": f"Unexpected error: {str(e)}"})

    def _search_book_info(
        self, isbn: Optional[str] = None, goodreads_id: Optional[str] = None, **kwargs
    ) -> str:
        """
        Search for book information using ISBN or Goodreads ID.

        Args:
            isbn: Book ISBN
            goodreads_id: Goodreads book ID

        Returns:
            JSON string with book information search results
        """
        if not isbn and not goodreads_id:
            return json.dumps({"error": "Either ISBN or Goodreads ID must be provided"})

        if goodreads_id:
            # Direct Goodreads URL search
            query = f"site:goodreads.com/book/show/{goodreads_id}"
            return self._search_web(query, count=5)
        elif isbn:
            # Search for book by ISBN across multiple book sites
            query = f"ISBN {isbn} book information site:goodreads.com OR site:amazon.nl OR site:bookdepository.com"
            return self._search_web(query, count=10)

        return json.dumps({"error": "No valid search parameters provided"})

    def _search_book_images(
        self,
        isbn: Optional[str] = None,
        title: Optional[str] = None,
        author: Optional[str] = None,
        **kwargs,
    ) -> str:
        """
        Search for direct downloadable book cover images.

        Args:
            isbn: Book ISBN
            title: Book title
            author: Book author

        Returns:
            JSON string with image search results
        """
        if not isbn and not (title and author):
            return json.dumps(
                {"error": "Either ISBN or both title and author must be provided"}
            )

        if isbn:
            # Search for direct image URLs with specific file extensions
            query = f"ISBN {isbn} book cover image filetype:jpg OR filetype:jpeg OR filetype:png OR filetype:gif site:openlibrary.org OR site:bookdepository.com OR site:amazon.nl"
        else:
            query = f'"{title}" "{author}" book cover image filetype:jpg OR filetype:jpeg OR filetype:png OR filetype:gif'

        return self._search_web(query, count=10)

    def _search_book_prices(
        self,
        isbn: Optional[str] = None,
        title: Optional[str] = None,
        author: Optional[str] = None,
        **kwargs,
    ) -> str:
        """
        Search for book prices across online retailers.

        Args:
            isbn: Book ISBN
            title: Book title
            author: Book author

        Returns:
            JSON string with price search results
        """
        if not isbn and not (title and author):
            return json.dumps(
                {"error": "Either ISBN or both title and author must be provided"}
            )

        if isbn:
            query = f"ISBN {isbn} book price buy online site:amazon.nl OR site:bookdepository.com OR site:bookfinder.com OR site:abebooks.com"
        else:
            query = f'"{title}" "{author}" book price buy online site:amazon.nl OR site:bookdepository.com OR site:bookfinder.com'

        return self._search_web(query, count=15)
