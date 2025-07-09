import json
import logging
from typing import Annotated, Dict, List, Optional, Any, Union
from datetime import datetime, timezone

from typing_extensions import TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langchain.chat_models import init_chat_model
from langchain_core.messages import BaseMessage, AIMessage
from langgraph.checkpoint.memory import InMemorySaver

from .models import BookInfo, PriceList, PricePoint, Review
from .config import AIConfig
from .brave_search import BraveSearchMCP
from .image_validator import ImageURLValidator

logger = logging.getLogger(__name__)


class BookResearchState(TypedDict):
    """Enhanced state for book research workflow."""

    # Input identifiers
    isbn: Optional[str]
    goodreads_id: Optional[str]
    title: Optional[str]
    author: Optional[str]

    # Research progress flags
    metadata_complete: bool
    image_complete: bool
    pricing_complete: bool
    reviews_complete: bool

    # Research results
    book_info: Optional[Dict[str, Any]]
    price_list: Optional[Dict[str, Any]]
    reviews: Optional[List[Dict[str, Any]]]

    # Workflow control
    retry_count: int
    error_messages: List[str]
    search_results: Dict[str, Any]
    validation_complete: bool

    # LangGraph messages
    messages: Annotated[List, add_messages]


class BookResearchWorkflow:
    """Complete LangGraph-based book research system."""

    def __init__(self, config: Optional[AIConfig] = None):
        self.config = config or AIConfig()
        self.llm = init_chat_model("openai:gpt-4o")

        # Initialize search client
        self.search_client = None
        if self.config.has_brave_search_key:
            try:
                self.search_client = BraveSearchMCP(self.config.brave_search_api_key)
            except Exception as e:
                logger.warning(f"Failed to initialize Brave Search: {e}")

        # Initialize image validator
        self.image_validator = ImageURLValidator()

        # Build the workflow graph
        self.graph = self._build_graph()

    def _build_graph(self):
        """Build the complete research workflow graph."""
        graph_builder = StateGraph(BookResearchState)

        # Add nodes

        graph_builder.add_node("metadata_researcher", self._metadata_researcher_node)
        graph_builder.add_node("image_hunter", self._image_hunter_node)
        graph_builder.add_node("price_tracker", self._price_tracker_node)
        graph_builder.add_node("data_synthesizer", self._data_synthesizer_node)
        graph_builder.add_node("quality_validator", self._quality_validator_node)

        # Add edges
        graph_builder.add_edge(START, "metadata_researcher")

        graph_builder.add_conditional_edges(
            "metadata_researcher",
            self._route_after_metadata,
            {
                "image": "image_hunter",
                "pricing": "price_tracker",
                "synthesis": "data_synthesizer",
            },
        )

        graph_builder.add_conditional_edges(
            "image_hunter",
            self._route_after_image,
            {
                "pricing": "price_tracker",
                "synthesis": "data_synthesizer",
            },
        )

        graph_builder.add_conditional_edges(
            "price_tracker",
            self._route_after_pricing,
            {"synthesis": "data_synthesizer"},
        )

        graph_builder.add_edge("data_synthesizer", "quality_validator")
        graph_builder.add_conditional_edges(
            "quality_validator",
            self._route_after_validation,
            {"retry": "metadata_researcher", "end": END},
        )

        # Compile with checkpointer for persistence
        memory = InMemorySaver()
        return graph_builder.compile(checkpointer=memory)

    def _metadata_researcher_node(self, state: BookResearchState) -> BookResearchState:
        """Research comprehensive book metadata."""
        logger.info("Processing metadata researcher node")

        if not self.search_client:
            state["error_messages"].append("Search client not available")
            return state

        # Prepare search tools
        tools = self.search_client.get_tools()
        llm_with_tools = self.llm.bind_tools(tools)

        # Build metadata research prompt
        prompt = self._build_metadata_prompt(state)

        print(prompt)
        try:
            messages = [
                {
                    "role": "system",
                    "content": "You are a book metadata researcher. Use available search tools to find comprehensive book information. Focus on accuracy and completeness.",
                },
                {"role": "user", "content": prompt},
            ]

            response = llm_with_tools.invoke(messages)
            
            # Handle tool calls
            if hasattr(response, "tool_calls") and response.tool_calls:
                messages.append(response.model_dump())

                for tool_call in response.tool_calls:
                    try:
                        tool_result = self.search_client.execute_tool(
                            tool_call["name"], tool_call["args"]
                        )
                        messages.append(
                            {
                                "tool_call_id": tool_call["id"],
                                "role": "tool",
                                "name": tool_call["name"],
                                "content": tool_result,
                            }
                        )
                    except Exception as e:
                        logger.warning(f"Tool execution failed: {e}")
                        messages.append(
                            {
                                "tool_call_id": tool_call["id"],
                                "role": "tool",
                                "name": tool_call["name"],
                                "content": json.dumps({"error": str(e)}),
                            }
                        )

                # Get final response
                final_response = self.llm.invoke(messages)
                content = final_response.content
            else:
                content = response.content

            print(content)
            # Parse and store metadata
            if content:
                try:
                    # Extract JSON from response
                    content_str = str(content)
                    json_start = content_str.find("{")
                    json_end = content_str.rfind("}") + 1
                    if json_start != -1 and json_end != 0:
                        json_str = content_str[json_start:json_end]
                        metadata = json.loads(json_str)
                        state["book_info"] = metadata
                        state["metadata_complete"] = True

                        # Update state with any new identifiers found
                        if not state.get("title") and metadata.get("title"):
                            state["title"] = metadata["title"]
                        if not state.get("author") and metadata.get("author"):
                            state["author"] = metadata["author"]

                except json.JSONDecodeError as e:
                    logger.error(f"Failed to parse metadata JSON: {e}")
                    state["error_messages"].append(f"Metadata parsing failed: {e}")

        except Exception as e:
            logger.error(f"Metadata research failed: {e}")
            state["error_messages"].append(f"Metadata research failed: {e}")

        return state

    def _image_hunter_node(self, state: BookResearchState) -> BookResearchState:
        """Hunt for valid book cover images."""
        logger.info("Processing image hunter node")

        if not self.search_client:
            state["error_messages"].append(
                "Search client not available for image hunting"
            )
            return state

        # Build image search parameters
        search_params = {}
        if state.get("isbn"):
            search_params["isbn"] = state["isbn"]
        if state.get("title"):
            search_params["title"] = state["title"]
        if state.get("author"):
            search_params["author"] = state["author"]

        if not search_params:
            state["error_messages"].append("Insufficient data for image search")
            return state

        try:
            # Search for images
            search_result = self.search_client.execute_tool(
                "search_book_images", search_params
            )

            search_data = json.loads(search_result)
            state["search_results"]["image_search"] = search_data

            # Use image validator to find the best image
            if "results" in search_data:
                for result in search_data["results"]:
                    # Extract potential image URLs from search results
                    potential_urls = []

                    # Check if result URL is direct image
                    if any(
                        result.get("url", "").endswith(ext)
                        for ext in [".jpg", ".jpeg", ".png", ".gif"]
                    ):
                        potential_urls.append(result["url"])

                    # Look for image URLs in description/snippet
                    description = (
                        result.get("description", "") + " " + result.get("snippet", "")
                    )
                    import re

                    image_urls = re.findall(
                        r"https?://[^\s]+\.(?:jpg|jpeg|png|gif)", description
                    )
                    potential_urls.extend(image_urls)

                    # Validate URLs
                    for url in potential_urls:
                        valid_url = self.image_validator.find_valid_image_url(
                            url,
                            isbn=state.get("isbn"),
                            title=state.get("title"),
                            author=state.get("author"),
                        )
                        if valid_url:
                            # Update book_info with valid image
                            if not state.get("book_info"):
                                state["book_info"] = {}
                            state["book_info"]["image_link"] = valid_url
                            state["image_complete"] = True
                            break

                    if state.get("image_complete"):
                        break

        except Exception as e:
            logger.error(f"Image hunting failed: {e}")
            state["error_messages"].append(f"Image hunting failed: {e}")

        return state

    def _price_tracker_node(self, state: BookResearchState) -> BookResearchState:
        """Track current book pricing."""
        logger.info("Processing price tracker node")

        if not self.search_client:
            state["error_messages"].append(
                "Search client not available for price tracking"
            )
            return state

        # Build price search parameters
        search_params = {}
        if state.get("isbn"):
            search_params["isbn"] = state["isbn"]
        if state.get("title"):
            search_params["title"] = state["title"]
        if state.get("author"):
            search_params["author"] = state["author"]

        if not search_params:
            state["error_messages"].append("Insufficient data for price search")
            return state

        try:
            # Search for prices
            search_result = self.search_client.execute_tool(
                "search_book_prices", search_params
            )

            search_data = json.loads(search_result)
            state["search_results"]["price_search"] = search_data

            # Use LLM to extract pricing information
            if "results" in search_data:
                price_prompt = self._build_price_extraction_prompt(
                    search_data["results"]
                )

                try:
                    response = self.llm.invoke(
                        [
                            {
                                "role": "system",
                                "content": "You are a price extraction specialist. Extract book pricing information from search results and return in JSON format.",
                            },
                            {"role": "user", "content": price_prompt},
                        ]
                    )

                    if response.content:
                        content_str = str(response.content)
                        json_start = content_str.find("{")
                        json_end = content_str.rfind("}") + 1
                        if json_start != -1 and json_end != 0:
                            json_str = content_str[json_start:json_end]
                            price_data = json.loads(json_str)

                            state["price_list"] = {
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                                "prices": price_data.get("prices", []),
                            }
                            state["pricing_complete"] = True

                except Exception as e:
                    logger.error(f"Price extraction failed: {e}")
                    state["error_messages"].append(f"Price extraction failed: {e}")

        except Exception as e:
            logger.error(f"Price tracking failed: {e}")
            state["error_messages"].append(f"Price tracking failed: {e}")

        return state

    def _review_aggregator_node(self, state: BookResearchState) -> BookResearchState:
        """Aggregate book reviews and ratings."""
        logger.info("Processing review aggregator node")

        if not self.search_client:
            state["error_messages"].append(
                "Search client not available for review aggregation"
            )
            return state

        # Build review search query
        search_query = ""
        if state.get("title") and state.get("author"):
            search_query = f'"{state["title"]}" "{state["author"]}" book review rating site:goodreads.com OR site:amazon.com'
        elif state.get("isbn"):
            search_query = f'ISBN {state["isbn"]} book review rating'
        else:
            state["error_messages"].append("Insufficient data for review search")
            return state

        try:
            # Search for reviews
            search_result = self.search_client.execute_tool(
                "search_web", {"query": search_query, "count": 10}
            )

            search_data = json.loads(search_result)
            state["search_results"]["review_search"] = search_data

            # Use LLM to extract review information
            if "results" in search_data:
                review_prompt = self._build_review_extraction_prompt(
                    search_data["results"]
                )

                try:
                    response = self.llm.invoke(
                        [
                            {
                                "role": "system",
                                "content": "You are a review aggregation specialist. Extract book ratings and review summaries from search results.",
                            },
                            {"role": "user", "content": review_prompt},
                        ]
                    )

                    if response.content:
                        content_str = str(response.content)
                        json_start = content_str.find("{")
                        json_end = content_str.rfind("}") + 1
                        if json_start != -1 and json_end != 0:
                            json_str = content_str[json_start:json_end]
                            review_data = json.loads(json_str)

                            state["reviews"] = review_data.get("reviews", [])
                            state["reviews_complete"] = True

                except Exception as e:
                    logger.error(f"Review extraction failed: {e}")
                    state["error_messages"].append(f"Review extraction failed: {e}")

        except Exception as e:
            logger.error(f"Review aggregation failed: {e}")
            state["error_messages"].append(f"Review aggregation failed: {e}")

        return state

    def _data_synthesizer_node(self, state: BookResearchState) -> BookResearchState:
        """Synthesize all research results into final book information."""
        logger.info("Processing data synthesizer node")

        # Ensure we have basic book info structure
        if not state.get("book_info"):
            state["book_info"] = {}

        # Add any missing basic information
        if state.get("isbn") and not state["book_info"].get("isbn"):
            state["book_info"]["isbn"] = state["isbn"]
        if state.get("goodreads_id") and not state["book_info"].get("goodreads_id"):
            state["book_info"]["goodreads_id"] = state["goodreads_id"]
        if state.get("title") and not state["book_info"].get("title"):
            state["book_info"]["title"] = state["title"]
        if state.get("author") and not state["book_info"].get("author"):
            state["book_info"]["author"] = state["author"]

        # Synthesize additional information if available
        reviews = state.get("reviews")
        if reviews and state.get("book_info"):
            # Add average rating to book info
            ratings = [do_float(r.get("rating", 0)) for r in reviews if r.get("rating")]
            if ratings:
                state["book_info"]["average_rating"] = sum(ratings) / len(ratings)
                state["book_info"]["review_count"] = len(reviews)

        return state

    def _quality_validator_node(self, state: BookResearchState) -> BookResearchState:
        """Validate the quality and completeness of research results."""
        logger.info("Processing quality validator node")

        validation_score = 0
        required_fields = ["title", "author", "isbn"]
        optional_fields = ["description", "publisher", "publish_year", "image_link"]

        # Check required fields
        book_info = state.get("book_info") or {}
        for field in required_fields:
            if book_info.get(field):
                validation_score += 2

        # Check optional fields
        for field in optional_fields:
            if book_info.get(field):
                validation_score += 1

        # Check completion flags
        if state.get("metadata_complete"):
            validation_score += 1
        if state.get("image_complete"):
            validation_score += 1
        if state.get("pricing_complete"):
            validation_score += 1
        if state.get("reviews_complete"):
            validation_score += 1

        # Determine if quality is acceptable
        min_score = 6  # Minimum acceptable quality score
        if validation_score < min_score and state.get("retry_count", 0) < 2:
            state["retry_count"] = state.get("retry_count", 0) + 1
            state["error_messages"].append(
                f"Quality validation failed (score: {validation_score}), retrying..."
            )
            return state

        # Mark as complete
        state["validation_complete"] = True
        logger.info(f"Quality validation complete with score: {validation_score}")

        return state

    def _route_after_metadata(self, state: BookResearchState) -> str:
        """Route after metadata research."""
        if not state.get("image_complete"):
            return "image"
        elif not state.get("pricing_complete"):
            return "pricing"
        else:
            return "synthesis"

    def _route_after_image(self, state: BookResearchState) -> str:
        """Route after image hunting."""
        if not state.get("pricing_complete"):
            return "pricing"
        else:
            return "synthesis"

    def _route_after_pricing(self, state: BookResearchState) -> str:
        return "synthesis"

    def _route_after_validation(self, state: BookResearchState) -> str:
        """Route after quality validation."""
        if not state.get("validation_complete") and state.get("retry_count", 0) < 2:
            return "retry"
        return "end"

    def _build_metadata_prompt(self, state: BookResearchState) -> str:
        """Build prompt for metadata research."""
        identifiers = []
        if state.get("isbn"):
            identifiers.append(f"ISBN: {state['isbn']}")
        if state.get("goodreads_id"):
            identifiers.append(f"Goodreads ID: {state['goodreads_id']}")
        if state.get("title"):
            identifiers.append(f"Title: {state['title']}")
        if state.get("author"):
            identifiers.append(f"Author: {state['author']}")

        return f"""
Research comprehensive book information for a book with the following identifiers:
{', '.join(identifiers)}

Use the available search tools to find accurate information from multiple sources.

Return the information in this exact JSON format:
{{
    "isbn": "string or null",
    "title": "string or null",
    "description": "string or null",
    "author": "string or null",
    "publisher": "string or null",
    "publish_year": "integer or null",
    "first_publish_year": "integer or null",
    "language_code": "string or null",
    "number_of_pages": "integer or null",
    "goodreads_id": "string or null",
    "image_link": "string or null"
}}

Focus on accuracy and completeness. Use multiple search queries if needed.
"""

    def _build_price_extraction_prompt(self, search_results: List[Dict]) -> str:
        """Build prompt for price extraction."""
        results_text = "\n".join(
            [
                f"Source: {result.get('title', 'Unknown')}\nURL: {result.get('url', '')}\nContent: {result.get('description', '')}\n"
                for result in search_results[:10]
            ]
        )

        return f"""
Extract current book pricing information from these search results:

{results_text}

Return pricing information in this exact JSON format:
{{
    "prices": [
        {{
            "distributor": "string (e.g., Amazon, Barnes & Noble, etc.)",
            "book_price": "integer in cents (e.g., 1999 for �19.99)",
            "shipping_cost": "integer in cents (e.g., 299 for �2.99, 0 for free)"
        }}
    ]
}}

Focus on new book prices from legitimate retailers. Convert all prices to cents.
"""

    def _build_review_extraction_prompt(self, search_results: List[Dict]) -> str:
        """Build prompt for review extraction."""
        results_text = "\n".join(
            [
                f"Source: {result.get('title', 'Unknown')}\nURL: {result.get('url', '')}\nContent: {result.get('description', '')}\n"
                for result in search_results[:10]
            ]
        )

        return f"""
Extract book review and rating information from these search results:

{results_text}

Return review information in this exact JSON format:
{{
    "reviews": [
        {{
            "source": "string (e.g., Goodreads, Amazon, etc.)",
            "rating": "float (e.g., 4.5)",
            "review_count": "integer",
            "summary": "string (brief summary of reviews)"
        }}
    ]
}}

Focus on aggregate ratings and review summaries from reputable sources.
"""

    def research_book(
        self,
        isbn: Optional[str] = None,
        goodreads_id: Optional[str] = None,
        title: Optional[str] = None,
        author: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Main entry point for book research.

        Args:
            isbn: Book ISBN
            goodreads_id: Goodreads book ID
            title: Book title
            author: Book author

        Returns:
            Dictionary containing research results
        """
        initial_state: BookResearchState = {
            "isbn": isbn,
            "goodreads_id": goodreads_id,
            "title": title,
            "author": author,
            "metadata_complete": False,
            "image_complete": False,
            "pricing_complete": False,
            "reviews_complete": False,
            "book_info": None,
            "price_list": None,
            "reviews": None,
            "retry_count": 0,
            "error_messages": [],
            "search_results": {},
            "validation_complete": False,
            "messages": [],
        }

        config = {
            "configurable": {"thread_id": f"book_research_{isbn or goodreads_id}"}
        }

        try:
            # Run the workflow
            final_state = self.graph.invoke(initial_state, config=config)

            return {
                "success": True,
                "book_info": final_state.get("book_info"),
                "price_list": final_state.get("price_list"),
                "reviews": final_state.get("reviews"),
                "errors": final_state.get("error_messages", []),
                "search_results": final_state.get("search_results", {}),
            }

        except Exception as e:
            logger.error(f"Book research workflow failed: {e}")
            raise e
            return {
                "success": False,
                "error": str(e),
                "book_info": None,
                "price_list": None,
                "reviews": None,
            }


def create_book_researcher(config: Optional[AIConfig] = None) -> BookResearchWorkflow:
    """Factory function to create a book research workflow."""
    return BookResearchWorkflow(config)


def do_float(v: Any):
    if v is None:
        return None
    return float(v)
