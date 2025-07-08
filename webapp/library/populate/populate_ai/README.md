# AI-Powered Book Information Provider

This module provides an AI-powered alternative to the traditional web scraping approach for book information retrieval. It uses OpenAI and Anthropic models with web search capabilities to gather comprehensive book data and pricing information.

## Features

- **Multi-Provider Support**: Uses both OpenAI and Anthropic models for redundancy
- **Web Search Integration**: Leverages AI models' web search capabilities for real-time data
- **Compatible Interface**: Uses the same `BookInfo` and `PriceList` dataclasses as the original populate system
- **Intelligent Merging**: Combines results from multiple AI providers to fill missing fields
- **Robust Error Handling**: Includes retry logic and graceful fallbacks

## Installation

Install the required dependencies:

```bash
pip install -r requirements-ai.txt
```

## Configuration

Set up your API keys as environment variables:

```bash
export OPENAI_API_KEY="your-openai-api-key"
export ANTHROPIC_API_KEY="your-anthropic-api-key"
```

## Usage

### Basic Usage

```python
from library.populate.populate_ai import AIBookInfoProvider

# Initialize with default configuration
provider = AIBookInfoProvider()

# Get book information by ISBN
book_info = provider.get_book_info(isbn="9780134685991")

# Get book information by Goodreads ID
book_info = provider.get_book_info(goodreads_id="105099")

# Get book information with both identifiers
book_info = provider.get_book_info(isbn="9780134685991", goodreads_id="105099")

# Get current pricing information
price_list = provider.get_book_price_list(isbn="9780134685991")
```

### Custom Configuration

```python
from library.populate.populate_ai import AIBookInfoProvider
from library.populate.populate_ai.config import AIConfig

# Custom configuration
config = AIConfig(
    openai_model="gpt-4",
    anthropic_model="claude-3-5-sonnet-20241022",
    retry_attempts=5,
    retry_delay=2.0,
    openai_temperature=0.0,
    anthropic_temperature=0.0
)

provider = AIBookInfoProvider(config)
```

## API Reference

### AIBookInfoProvider

Main class that orchestrates book information retrieval from AI providers.

#### Methods

- `get_book_info(isbn=None, goodreads_id=None) -> Optional[BookInfo]`
  - Retrieves comprehensive book information
  - Accepts either ISBN or Goodreads ID (or both)
  - Returns merged results from multiple AI providers

- `get_book_price_list(isbn) -> Optional[PriceList]`
  - Retrieves current pricing information
  - Requires ISBN
  - Returns pricing data from multiple distributors

### AIConfig

Configuration class for AI providers.

#### Parameters

- `openai_api_key`: OpenAI API key (or set via `OPENAI_API_KEY` env var)
- `anthropic_api_key`: Anthropic API key (or set via `ANTHROPIC_API_KEY` env var)
- `openai_model`: OpenAI model to use (default: "gpt-4o")
- `anthropic_model`: Anthropic model to use (default: "claude-3-5-sonnet-20241022")
- `retry_attempts`: Number of retry attempts (default: 3)
- `retry_delay`: Delay between retries in seconds (default: 1.0)
- `*_temperature`: Temperature for AI responses (default: 0.1)
- `*_max_tokens`: Maximum tokens for responses (default: 1000)
- `*_timeout`: Request timeout in seconds (default: 30.0)

## Data Models

The module uses the same data models as the original populate system:

### BookInfo

```python
@dataclass
class BookInfo:
    isbn: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    author: Optional[str] = None
    publisher: Optional[str] = None
    publish_year: Optional[int] = None
    first_publish_year: Optional[int] = None
    language_code: Optional[str] = None
    number_of_pages: Optional[int] = None
    goodreads_id: Optional[str] = None
    image_link: Optional[str] = None
```

### PriceList

```python
@dataclass
class PriceList:
    timestamp: datetime
    prices: List[PricePoint]

@dataclass
class PricePoint:
    distributor: str
    book_price: int  # in cents
    shipping_cost: int  # in cents
```

## Testing

Run the integration tests:

```bash
cd webapp
python library/populate/populate_ai/test_integration.py
```

## Error Handling

The module includes comprehensive error handling:

- **API Key Validation**: Checks for required API keys on initialization
- **Retry Logic**: Automatically retries failed requests with exponential backoff
- **Graceful Fallbacks**: Falls back to alternative providers if one fails
- **JSON Parsing**: Robust parsing of AI responses with error recovery
- **Logging**: Detailed logging for debugging and monitoring

## Comparison with Traditional Scraping

| Feature | Traditional Scraping | AI-Powered |
|---------|---------------------|------------|
| Data Sources | Fixed websites | Dynamic web search |
| Reliability | Prone to site changes | Adapts to changes |
| Speed | Fast (direct access) | Moderate (AI processing) |
| Accuracy | Limited to scraped sites | Multiple source verification |
| Maintenance | High (site changes) | Low (AI handles changes) |
| Cost | Free | API usage costs |

## Limitations

- **API Costs**: Requires paid API access to OpenAI and/or Anthropic
- **Response Time**: Slower than direct web scraping
- **Rate Limits**: Subject to API provider rate limits
- **Data Quality**: Dependent on AI model accuracy and web search quality

## Future Enhancements

- **Caching**: Implement response caching to reduce API calls
- **Batch Processing**: Support for bulk book information retrieval
- **Additional Providers**: Integration with other AI providers (Claude, Gemini, etc.)
- **Quality Scoring**: Rate and rank information quality from different sources
- **Fallback Integration**: Seamless fallback to traditional scraping when AI fails