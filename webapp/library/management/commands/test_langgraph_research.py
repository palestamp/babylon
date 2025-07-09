import json
from django.core.management.base import BaseCommand
from django.conf import settings

from library.agents.book_research_service import BookResearchService
from library.agents.langgraph_provider import LangGraphBookInfoProvider
from library.agents.config import AIConfig


class Command(BaseCommand):
    help = 'Test the LangGraph book research system'

    def add_arguments(self, parser):
        parser.add_argument('--isbn', type=str, help='ISBN to research')
        parser.add_argument('--goodreads-id', type=str, help='Goodreads ID to research')
        parser.add_argument('--title', type=str, help='Book title to research')
        parser.add_argument('--author', type=str, help='Book author to research')
        parser.add_argument('--test-provider', action='store_true', help='Test the provider interface')
        parser.add_argument('--test-service', action='store_true', help='Test the service interface')
        parser.add_argument('--detailed', action='store_true', help='Detailed output')

    def handle(self, *args, **options):
        config = AIConfig()
        
        # Check if required API keys are available
        if not config.has_openai_key:
            self.stdout.write(self.style.ERROR('OpenAI API key not found. Set OPENAI_API_KEY environment variable.'))
            return
        
        if not config.has_brave_search_key:
            self.stdout.write(self.style.WARNING('Brave Search API key not found. Web search will be limited.'))
        
        # Get research parameters
        isbn = options.get('isbn')
        goodreads_id = options.get('goodreads_id')
        title = options.get('title')
        author = options.get('author')
        
        if not any([isbn, goodreads_id, title, author]):
            self.stdout.write(self.style.ERROR('Please provide at least one identifier: --isbn, --goodreads-id, --title, or --author'))
            return
        
        # Test provider interface
        if options.get('test_provider'):
            self.test_provider(config, isbn, goodreads_id, options.get('detailed'))
        
        # Test service interface
        if options.get('test_service'):
            self.test_service(config, isbn, goodreads_id, title, author, options.get('detailed'))
        
        # If no specific test requested, run both
        if not options.get('test_provider') and not options.get('test_service'):
            self.test_provider(config, isbn, goodreads_id, options.get('detailed'))
            self.stdout.write('')
            self.test_service(config, isbn, goodreads_id, title, author, options.get('detailed'))

    def test_provider(self, config, isbn, goodreads_id, detailed):
        """Test the LangGraphBookInfoProvider interface."""
        self.stdout.write(self.style.SUCCESS('Testing LangGraph Provider Interface'))
        self.stdout.write('=' * 50)
        
        provider = LangGraphBookInfoProvider(config)
        
        # Test book info
        self.stdout.write(f'Provider name: {provider.name}')
        self.stdout.write(f'Provider priority: {provider.priority}')
        self.stdout.write('')
        
        if isbn or goodreads_id:
            self.stdout.write('Getting book info...')
            book_info = provider.get_book_info(isbn=isbn, goodreads_id=goodreads_id)
            
            if book_info:
                self.stdout.write(self.style.SUCCESS('Book info retrieved successfully!'))
                if detailed:
                    self.print_book_info(book_info)
                else:
                    self.stdout.write(f'Title: {book_info.title}')
                    self.stdout.write(f'Author: {book_info.author}')
                    self.stdout.write(f'ISBN: {book_info.isbn}')
            else:
                self.stdout.write(self.style.ERROR('Failed to retrieve book info'))
        
        # Test price list
        if isbn:
            self.stdout.write('')
            self.stdout.write('Getting price list...')
            price_list = provider.get_price_list(isbn)
            
            if price_list:
                self.stdout.write(self.style.SUCCESS('Price list retrieved successfully!'))
                if detailed:
                    self.print_price_list(price_list)
                else:
                    self.stdout.write(f'Found {len(price_list.prices)} prices')
            else:
                self.stdout.write(self.style.ERROR('Failed to retrieve price list'))

    def test_service(self, config, isbn, goodreads_id, title, author, detailed):
        """Test the BookResearchService interface."""
        self.stdout.write(self.style.SUCCESS('Testing Book Research Service Interface'))
        self.stdout.write('=' * 50)
        
        service = BookResearchService(config)
        
        self.stdout.write('Running comprehensive book research...')
        result = service.research_book_by_identifier(
            isbn=isbn,
            goodreads_id=goodreads_id,
            title=title,
            author=author
        )
        
        if result['success']:
            self.stdout.write(self.style.SUCCESS('Research completed successfully!'))
            
            # Display book info
            book_info = result.get('book_info')
            if book_info:
                self.stdout.write('')
                self.stdout.write(self.style.SUCCESS('Book Information:'))
                if detailed:
                    self.print_book_info(book_info)
                else:
                    self.stdout.write(f'  Title: {book_info.title}')
                    self.stdout.write(f'  Author: {book_info.author}')
                    self.stdout.write(f'  ISBN: {book_info.isbn}')
                    self.stdout.write(f'  Publisher: {book_info.publisher}')
                    self.stdout.write(f'  Publish Year: {book_info.publish_year}')
            
            # Display price info
            price_list = result.get('price_list')
            if price_list:
                self.stdout.write('')
                self.stdout.write(self.style.SUCCESS('Price Information:'))
                if detailed:
                    self.print_price_list(price_list)
                else:
                    self.stdout.write(f'  Found {len(price_list.prices)} prices')
                    if price_list.prices:
                        best_price = min(price_list.prices, key=lambda p: p.book_price + p.shipping_cost)
                        total_cents = best_price.book_price + best_price.shipping_cost
                        self.stdout.write(f'  Best price: €{total_cents/100:.2f} from {best_price.distributor}')
            
            # Display reviews
            reviews = result.get('reviews', [])
            if reviews:
                self.stdout.write('')
                self.stdout.write(self.style.SUCCESS('Review Information:'))
                if detailed:
                    for review in reviews:
                        self.stdout.write(f'  {review.source}: {review.rating}/5 ({review.review_count} reviews)')
                        if review.summary:
                            self.stdout.write(f'    {review.summary}')
                else:
                    self.stdout.write(f'  Found {len(reviews)} review sources')
                    avg_rating = sum(r.rating for r in reviews if r.rating) / len([r for r in reviews if r.rating])
                    self.stdout.write(f'  Average rating: {avg_rating:.1f}/5')
            
            # Display errors if any
            errors = result.get('errors', [])
            if errors:
                self.stdout.write('')
                self.stdout.write(self.style.WARNING('Research Errors:'))
                for error in errors:
                    self.stdout.write(f'  - {error}')
        else:
            self.stdout.write(self.style.ERROR(f'Research failed: {result.get("error")}'))

    def print_book_info(self, book_info):
        """Print detailed book information."""
        self.stdout.write(f'  ISBN: {book_info.isbn}')
        self.stdout.write(f'  Title: {book_info.title}')
        self.stdout.write(f'  Author: {book_info.author}')
        self.stdout.write(f'  Publisher: {book_info.publisher}')
        self.stdout.write(f'  Publish Year: {book_info.publish_year}')
        self.stdout.write(f'  First Publish Year: {book_info.first_publish_year}')
        self.stdout.write(f'  Language: {book_info.language_code}')
        self.stdout.write(f'  Pages: {book_info.number_of_pages}')
        self.stdout.write(f'  Goodreads ID: {book_info.goodreads_id}')
        self.stdout.write(f'  Image Link: {book_info.image_link}')
        if book_info.description:
            self.stdout.write(f'  Description: {book_info.description[:200]}...')

    def print_price_list(self, price_list):
        """Print detailed price information."""
        self.stdout.write(f'  Timestamp: {price_list.timestamp}')
        self.stdout.write(f'  Prices:')
        for price in price_list.prices:
            total_cents = price.book_price + price.shipping_cost
            self.stdout.write(f'    {price.distributor}: €{price.book_price/100:.2f} + €{price.shipping_cost/100:.2f} shipping = €{total_cents/100:.2f}')