"""
Backward compatibility module for the populate functionality.

This module provides aliases for the new LangGraph-based book research system
to maintain backward compatibility with existing code.
"""

# Import the new LangGraph provider as the default
from .agents.langgraph_provider import LangGraphBookInfoProvider

# Provide backward compatibility aliases
BookInfoProvider = LangGraphBookInfoProvider

# Also provide the old AI provider name for compatibility
AIBookInfoProvider = LangGraphBookInfoProvider

__all__ = ['BookInfoProvider', 'AIBookInfoProvider', 'LangGraphBookInfoProvider']