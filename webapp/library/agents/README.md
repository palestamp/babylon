# LangGraph Book Research System

A comprehensive LangGraph-based book research system that replaces the previous AI-powered book information providers with a more robust, scalable, and maintainable architecture.

## Overview

The LangGraph Book Research System is a complete replacement for the existing AI-powered book information retrieval system in the Babylon library management application. It provides:

- **Multi-agent workflow** for specialized research tasks
- **Enhanced web search capabilities** with Brave Search integration
- **Comprehensive data validation** and quality checks
- **Retry logic and error handling** for robust operation
- **Django model integration** for seamless database updates
- **Backward compatibility** with existing provider interfaces

## Architecture

### Core Components

1. **BookResearchWorkflow** (`book_researcher.py`)
   - Main LangGraph workflow orchestrator
   - Specialized agent nodes for different research tasks
   - Conditional routing based on data quality and availability

2. **BookResearchService** (`book_research_service.py`)
   - Django integration layer
   - Converts workflow results to Django models
   - Handles database updates and price tracking

3. **LangGraphBookInfoProvider** (`langgraph_provider.py`)
   - Backward compatibility interface
   - Drop-in replacement for existing AI providers
   - Maintains same API surface

### Workflow Nodes

The system uses specialized agent nodes for different research tasks:

- **Book Identifier**: Validates and enriches book identifiers
- **Metadata Researcher**: Focuses on bibliographic data
- **Image Hunter**: Specialized for finding valid book cover images
- **Price Tracker**: Dedicated to current pricing across retailers
- **Review Aggregator**: Collects ratings and reviews
- **Data Synthesizer**: Merges results from parallel agents
- **Quality Validator**: Validates data completeness and accuracy

### State Management

The workflow uses a comprehensive state object that tracks:

```python
class BookResearchState(TypedDict):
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
```

## Usage

### Basic Research

```python
from library.agents.book_research_service import BookResearchService

# Create service instance
service = BookResearchService()

# Research by ISBN
result = service.research_book_by_identifier(isbn="9780345816023")

if result['success']:
    book_info = result['book_info']
    print(f"Found: {book_info.title} by {book_info.author}")
    
    # Check pricing
    price_list = result['price_list']
    if price_list and price_list.prices:
        best_price = min(price_list.prices, key=lambda p: p.book_price + p.shipping_cost)
        total = (best_price.book_price + best_price.shipping_cost) / 100
        print(f"Best price: €{total:.2f} from {best_price.distributor}")
```

### Django Integration

```python
from library.agents.book_research_service import BookResearchService
from library.models import Book

# Research and update existing book
book = Book.objects.get(isbn="9780345816023")
service = BookResearchService()
result = service.research_and_update_book(book)

if result['success']:
    print(f"Updated fields: {', '.join(result['updated_fields'])}")
```

### Provider Interface (Backward Compatibility)

```python
from library.agents.langgraph_provider import LangGraphBookInfoProvider

# Drop-in replacement for existing providers
provider = LangGraphBookInfoProvider()

# Same API as before
book_info = provider.get_book_info(isbn="9780345816023")
price_list = provider.get_price_list(isbn="9780345816023")
```

## Configuration

The system uses the existing `AIConfig` class for configuration:

```python
from library.populate.populate_ai.config import AIConfig

config = AIConfig()

# Required: OpenAI API key
# export OPENAI_API_KEY="your-openai-api-key"

# Optional: Brave Search API key (for enhanced web search)
# export BRAVE_SEARCH_API_KEY="your-brave-search-api-key"

# Optional: Anthropic API key (for future enhancements)
# export ANTHROPIC_API_KEY="your-anthropic-api-key"
```

## Testing

### Management Command

Test the system using the provided management command:

```bash
# Test with ISBN
python manage.py test_langgraph_research --isbn "9780345816023"

# Test with Goodreads ID
python manage.py test_langgraph_research --goodreads-id "5907"

# Test with title and author
python manage.py test_langgraph_research --title "The Hobbit" --author "J.R.R. Tolkien"

# Verbose output
python manage.py test_langgraph_research --isbn "9780345816023" --verbose

# Test specific interfaces
python manage.py test_langgraph_research --isbn "9780345816023" --test-provider
python manage.py test_langgraph_research --isbn "9780345816023" --test-service
```

### Example Script

Run the comprehensive example script:

```bash
cd webapp
python library/agents/example_usage.py
```

## Features

### Enhanced Search Capabilities

- **Multi-source search**: Searches across multiple book databases and retailers
- **Intelligent fallbacks**: Uses alternative search strategies when primary methods fail
- **Image validation**: Ensures book cover images are valid and accessible
- **Price comparison**: Finds best prices across multiple online retailers

### Quality Assurance

- **Data validation**: Validates completeness and accuracy of research results
- **Retry logic**: Automatically retries failed operations with exponential backoff
- **Error handling**: Graceful handling of API failures and network issues
- **Quality scoring**: Assigns quality scores to research results

### Performance Optimizations

- **Parallel processing**: Runs different research tasks in parallel where possible
- **Caching**: Uses LangGraph's built-in state persistence for long-running operations
- **Rate limiting**: Respects API rate limits and implements appropriate delays
- **Resource management**: Efficient use of API calls and memory

## Migration from Previous System

### Automatic Migration

The system automatically replaces the existing `BookInfoProvider` in the populate package:

```python
# Old usage (still works)
from library.populate import BookInfoProvider

# New implementation is automatically used
provider = BookInfoProvider()  # Now uses LangGraphBookInfoProvider
```

### Manual Migration

For explicit control over the migration:

```python
# Old system
from library.populate.populate_ai import AIBookInfoProvider

# New system
from library.agents.langgraph_provider import LangGraphBookInfoProvider

# Use new system explicitly
provider = LangGraphBookInfoProvider()
```

## Troubleshooting

### Common Issues

1. **OpenAI API Key Missing**
   ```
   Error: OpenAI API key is required
   Solution: Set OPENAI_API_KEY environment variable
   ```

2. **Brave Search API Key Missing**
   ```
   Warning: Brave Search API key not available - web search will be disabled
   Solution: Set BRAVE_SEARCH_API_KEY environment variable (optional)
   ```

3. **Research Quality Low**
   ```
   Error: Quality validation failed (score: X), retrying...
   Solution: Check API availability and network connectivity
   ```

### Debugging

Enable verbose logging to debug issues:

```python
import logging
logging.basicConfig(level=logging.DEBUG)

# Run research with debug logging
service = BookResearchService()
result = service.research_book_by_identifier(isbn="9780345816023")
```

## Performance Considerations

### API Usage

- **OpenAI**: Primary LLM for research and data extraction
- **Brave Search**: Web search for finding book information and prices
- **Rate Limits**: Automatically handled with retry logic

### Cost Optimization

- **Intelligent routing**: Skips unnecessary research steps when data is already available
- **Caching**: Uses LangGraph's state persistence to avoid repeated API calls
- **Efficient prompts**: Optimized prompts reduce token usage

## Future Enhancements

### Planned Features

1. **Human-in-the-loop**: Interactive review and correction of research results
2. **Streaming updates**: Real-time progress updates during research
3. **Multi-language support**: Research books in multiple languages
4. **Custom workflows**: User-defined research workflows for specific needs
5. **Analytics dashboard**: Monitoring and analytics for research performance

### Extension Points

The system is designed to be easily extensible:

- **New search providers**: Add support for additional search APIs
- **Custom agents**: Create specialized agents for specific research tasks
- **Custom validators**: Implement domain-specific validation logic
- **Integration hooks**: Add callbacks for custom processing

## Contributing

When contributing to the LangGraph Book Research System:

1. Follow the existing code style and patterns
2. Add comprehensive tests for new features
3. Update documentation for any API changes
4. Ensure backward compatibility when possible
5. Consider performance implications of changes

## License

This code is part of the Babylon library management system and follows the same license terms as the main project.