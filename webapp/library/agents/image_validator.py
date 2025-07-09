import requests
import logging
from typing import Optional
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


class ImageURLValidator:
    """Validator for checking if image URLs are accessible and downloadable."""
    
    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
    
    def validate_image_url(self, url: Optional[str]) -> bool:
        """
        Validate if an image URL is accessible and downloadable.
        
        Args:
            url: Image URL to validate
            
        Returns:
            True if URL is valid and accessible, False otherwise
        """
        if not url:
            return False
        
        try:
            # Parse URL to check basic structure
            parsed = urlparse(url)
            if not parsed.scheme or not parsed.netloc:
                logger.warning(f"Invalid URL structure: {url}")
                return False
            
            # Check if URL ends with common image extensions
            path_lower = parsed.path.lower()
            if not any(path_lower.endswith(ext) for ext in ['.jpg', '.jpeg', '.png', '.gif', '.webp']):
                logger.warning(f"URL doesn't end with image extension: {url}")
                return False
            
            # Make HEAD request to check accessibility without downloading content
            response = requests.head(
                url,
                headers=self.headers,
                timeout=self.timeout,
                allow_redirects=True
            )
            
            # Check status code
            if response.status_code != 200:
                logger.warning(f"Image URL returned status {response.status_code}: {url}")
                return False
            
            # Check content type
            content_type = response.headers.get('content-type', '').lower()
            if not content_type.startswith('image/'):
                logger.warning(f"URL doesn't serve image content (content-type: {content_type}): {url}")
                return False
            
            logger.info(f"Image URL validated successfully: {url}")
            return True
            
        except requests.exceptions.RequestException as e:
            logger.warning(f"Network error validating image URL {url}: {e}")
            return False
        except Exception as e:
            logger.warning(f"Unexpected error validating image URL {url}: {e}")
            return False
    
    def get_fallback_image_urls(self, isbn: Optional[str] = None, title: Optional[str] = None, author: Optional[str] = None) -> list[str]:
        """
        Get list of fallback image URLs to try if primary URL fails.
        
        Args:
            isbn: Book ISBN
            title: Book title  
            author: Book author
            
        Returns:
            List of fallback image URLs
        """
        fallback_urls = []
        
        if isbn:
            # Remove hyphens from ISBN for some services
            clean_isbn = isbn.replace('-', '').replace(' ', '')
            
            # OpenLibrary covers (most reliable)
            fallback_urls.extend([
                f"https://covers.openlibrary.org/b/isbn/{clean_isbn}-L.jpg",
                f"https://covers.openlibrary.org/b/isbn/{clean_isbn}-M.jpg",
                f"https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg",
                f"https://covers.openlibrary.org/b/isbn/{isbn}-M.jpg"
            ])
            
            # Google Books API
            fallback_urls.append(f"https://books.google.com/books/content/images/frontcover/isbn:{clean_isbn}?fife=w200-h300")
            
            # WorldCat covers
            fallback_urls.append(f"https://www.worldcat.org/title/-/oclc/-/coverart?format=jpg&size=large&isbn={clean_isbn}")
            
        return fallback_urls
    
    def find_valid_image_url(self, primary_url: Optional[str], isbn: Optional[str] = None, title: Optional[str] = None, author: Optional[str] = None) -> Optional[str]:
        """
        Find a valid image URL, trying primary first then fallbacks.
        
        Args:
            primary_url: Primary image URL to try first
            isbn: Book ISBN for fallback generation
            title: Book title for fallback generation
            author: Book author for fallback generation
            
        Returns:
            First valid image URL found, or None if none work
        """
        # Try primary URL first
        if self.validate_image_url(primary_url):
            return primary_url
        
        # Try fallback URLs
        fallback_urls = self.get_fallback_image_urls(isbn, title, author)
        for url in fallback_urls:
            if self.validate_image_url(url):
                logger.info(f"Using fallback image URL: {url}")
                return url
        
        logger.warning(f"No valid image URL found for ISBN: {isbn}, title: {title}, author: {author}")
        return None