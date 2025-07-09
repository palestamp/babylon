import logging
from typing import Optional, Dict, Any, TYPE_CHECKING
from datetime import datetime, timezone

from .models import BookInfo, PriceList, PricePoint, Review
from .config import AIConfig
from .book_researcher import BookResearchWorkflow


logger = logging.getLogger(__name__)


class BookResearchService:
    """Service layer for integrating LangGraph book research with Django models."""

    def __init__(self, config: Optional[AIConfig] = None):
        self.config = config or AIConfig()
        self.workflow = BookResearchWorkflow(self.config)

    def research_book_by_identifier(
        self,
        isbn: Optional[str] = None,
        goodreads_id: Optional[str] = None,
        title: Optional[str] = None,
        author: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Research book information by identifier without updating a Django model.

        Args:
            isbn: Book ISBN
            goodreads_id: Goodreads book ID
            title: Book title
            author: Book author

        Returns:
            Dictionary containing research results
        """

        result = self.workflow.research_book(
            isbn=isbn, goodreads_id=goodreads_id, title=title, author=author
        )

        if result["success"]:
            # Convert to structured objects for easier use
            book_info = None
            if result.get("book_info"):
                book_info = self._dict_to_book_info(result["book_info"])

            price_list = None
            if result.get("price_list"):
                price_list = self._dict_to_price_list(result["price_list"])

            reviews = []
            if result.get("reviews"):
                reviews = [self._dict_to_review(r) for r in result["reviews"]]

            return {
                "success": True,
                "book_info": book_info,
                "price_list": price_list,
                "reviews": reviews,
                "errors": result.get("errors", []),
            }
        else:
            return result

    def _dict_to_book_info(self, data: Dict[str, Any]) -> BookInfo:
        """Convert dictionary to BookInfo object."""
        return BookInfo(
            isbn=data.get("isbn"),
            title=data.get("title"),
            description=data.get("description"),
            author=data.get("author"),
            publisher=data.get("publisher"),
            publish_year=data.get("publish_year"),
            first_publish_year=data.get("first_publish_year"),
            language_code=data.get("language_code"),
            number_of_pages=do_int(data.get("number_of_pages", 0)),
            goodreads_id=data.get("goodreads_id"),
            image_link=data.get("image_link"),
        )

    def _dict_to_price_list(self, data: Dict[str, Any]) -> PriceList:
        """Convert dictionary to PriceList object."""
        from datetime import datetime, timezone

        timestamp_str = data.get("timestamp")
        if timestamp_str:
            if isinstance(timestamp_str, str):
                timestamp = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
            else:
                timestamp = timestamp_str
        else:
            timestamp = datetime.now(timezone.utc)

        prices = []
        for price_data in data.get("prices", []):
            prices.append(
                PricePoint(
                    distributor=price_data.get("distributor", "Unknown"),
                    book_price=do_int(price_data.get("book_price", 0)),
                    shipping_cost=do_int(price_data.get("shipping_cost", 0)),
                )
            )

        return PriceList(timestamp=timestamp, prices=prices)

    def _dict_to_review(self, data: Dict[str, Any]) -> Review:
        """Convert dictionary to Review object."""
        return Review(
            source=data.get("source", "Unknown"),
            rating=do_float(data.get("rating", 0)),
            review_count=do_int(data.get("review_count", 1)),
            summary=data.get("summary"),
        )


# Factory function for easy instantiation
def create_book_research_service(
    config: Optional[AIConfig] = None,
) -> BookResearchService:
    """Create a BookResearchService instance."""
    return BookResearchService(config)


def do_float(v: Any):
    if v is None:
        return None
    return float(v)


def do_int(v: Any):
    if v is None:
        return None
    return int(v)
