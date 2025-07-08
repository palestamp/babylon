import os
import typing as t
from dataclasses import dataclass


@dataclass
class AIConfig:
    """Configuration for AI-powered book information providers."""
    
    # OpenAI Configuration
    openai_api_key: t.Optional[str] = None
    openai_model: str = "gpt-4o"
    openai_temperature: float = 0.1
    openai_max_tokens: int = 1000
    openai_timeout: float = 30.0
    
    # Anthropic Configuration
    anthropic_api_key: t.Optional[str] = None
    anthropic_model: str = "claude-3-5-sonnet-20241022"
    anthropic_temperature: float = 0.1
    anthropic_max_tokens: int = 1000
    anthropic_timeout: float = 30.0
    
    # Brave Search Configuration
    brave_search_api_key: t.Optional[str] = None
    brave_search_timeout: float = 10.0
    
    # General Configuration
    retry_attempts: int = 3
    retry_delay: float = 1.0
    
    def __post_init__(self):
        """Load API keys from environment variables if not provided."""
        if not self.openai_api_key:
            self.openai_api_key = os.getenv("OPENAI_API_KEY")
            
        if not self.anthropic_api_key:
            self.anthropic_api_key = os.getenv("ANTHROPIC_API_KEY")
            
        if not self.brave_search_api_key:
            self.brave_search_api_key = os.getenv("BRAVE_SEARCH_API_KEY")
    
    @property
    def has_openai_key(self) -> bool:
        """Check if OpenAI API key is available."""
        return bool(self.openai_api_key)
    
    @property
    def has_anthropic_key(self) -> bool:
        """Check if Anthropic API key is available."""
        return bool(self.anthropic_api_key)
    
    @property
    def has_brave_search_key(self) -> bool:
        """Check if Brave Search API key is available."""
        return bool(self.brave_search_api_key)