import typing as t
import logging
from ..models import BookInfo, PriceList

from .openai_client import OpenAIBookClient
from .config import AIConfig

logger = logging.getLogger(__name__)


class AIBookInfoProvider:
    """AI-powered book information provider using OpenAI and Anthropic models with web search."""

    def __init__(self, config: t.Optional[AIConfig] = None) -> None:
        self.config = config or AIConfig()

        if not self.config.has_openai_key:
            raise ValueError(
                "At least one API key required: set OPENAI_API_KEY environment variable"
            )

        self.openai_client = OpenAIBookClient(self.config)

    def get_book_info(
        self, isbn: t.Optional[str] = None, goodreads_id: t.Optional[str] = None
    ) -> t.Optional[BookInfo]:
        """
        Get comprehensive book information using AI models with web search.

        Args:
            isbn: Optional book ISBN
            goodreads_id: Optional Goodreads ID

        Returns:
            BookInfo object with merged data from AI sources
        """
        if not isbn and not goodreads_id:
            return None

        infos = []

        try:
            if openai_info := self.openai_client.get_book_info(isbn, goodreads_id):
                infos.append(openai_info)
                logger.info(
                    f"OpenAI provided book info for ISBN: {isbn}, Goodreads ID: {goodreads_id}"
                )
        except Exception as e:
            logger.warning(
                f"OpenAI client failed for ISBN {isbn}, Goodreads ID {goodreads_id}: {e}"
            )

        # Merge results, prioritizing OpenAI then Anthropic
        if not infos:
            return None

        result = infos[0]
        for info in infos[1:]:
            result = result.merge_fields_if_none(info)

        return result

    def get_book_price_list(
        self, isbn: t.Optional[str] = None
    ) -> t.Optional[PriceList]:
        """
        Get current book pricing information using AI models with web search.

        Args:
            isbn: Optional book ISBN

        Returns:
            PriceList object with current pricing data
        """
        if not isbn:
            return None

        # Try OpenAI first for price information

        try:
            if price_list := self.openai_client.get_price_list(isbn):
                logger.info(f"OpenAI provided price list for ISBN: {isbn}")
                return price_list
        except Exception as e:
            logger.warning(f"OpenAI price client failed for ISBN {isbn}: {e}")

        return None
