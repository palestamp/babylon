import logging
from typing import Optional

from .models import BookInfo, PriceList
from .config import AIConfig
from .book_research_service import BookResearchService

logger = logging.getLogger(__name__)


class LangGraphBookInfoProvider:
    """
    LangGraph-based book information provider that replaces the existing AI providers.
    
    This class provides the same interface as the original AIBookInfoProvider
    but uses the new LangGraph-based research workflow.
    """
    
    def __init__(self, config: Optional[AIConfig] = None):
        self.config = config or AIConfig()
        self.service = BookResearchService(self.config)
    
    def get_book_info(self, isbn: Optional[str] = None, 
                     goodreads_id: Optional[str] = None) -> Optional[BookInfo]:
        """
        Get book information using LangGraph research workflow.
        
        Args:
            isbn: Book ISBN
            goodreads_id: Goodreads book ID
            
        Returns:
            BookInfo object or None if research failed
        """
        try:
            result = self.service.research_book_by_identifier(
                isbn=isbn,
                goodreads_id=goodreads_id
            )
            
            if result["success"]:
                return result.get("book_info")
            else:
                logger.error(f"Book info research failed: {result.get('error')}")
                return None
                
        except Exception as e:
            logger.error(f"LangGraph book info provider failed: {e}")
            return None
    
    def get_price_list(self, isbn: str) -> Optional[PriceList]:
        """
        Get current book pricing using LangGraph research workflow.
        
        Args:
            isbn: Book ISBN
            
        Returns:
            PriceList object or None if research failed
        """
        try:
            result = self.service.research_book_by_identifier(isbn=isbn)
            
            if result["success"]:
                return result.get("price_list")
            else:
                logger.error(f"Price list research failed: {result.get('error')}")
                return None
                
        except Exception as e:
            logger.error(f"LangGraph price list provider failed: {e}")
            return None
    
    @property
    def name(self) -> str:
        """Provider name for identification."""
        return "LangGraph"
    
    @property
    def priority(self) -> int:
        """Provider priority (higher number = higher priority)."""
        return 100  # Highest priority to replace existing providers


# Factory function for easy instantiation
def create_langgraph_provider(config: Optional[AIConfig] = None) -> LangGraphBookInfoProvider:
    """Create a LangGraphBookInfoProvider instance."""
    return LangGraphBookInfoProvider(config)