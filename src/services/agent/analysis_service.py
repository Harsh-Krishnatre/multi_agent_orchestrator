"""Low-level analysis stage service."""

from typing import Any, Dict

import dspy

from signatures import AnalysisSignature

from utils.security.validation import keyword_fallback
from utils.types.converters import safe_list, safe_str


class AnalysisService:
    """Run Step 1 analysis with a DSPy signature."""

    _instances: Dict[str, "AnalysisService"] = {}

    def __init__(self, system_prompt: str):
        """Initialize the analysis service with a system prompt.
        
        Sets up DSPy ChainOfThought module for analysis stage processing.
        Skips initialization if already done (singleton pattern).
        
        Args:
            system_prompt (str): System instructions to guide the analysis behavior
        """
        if getattr(self, "_initialized", False):
            return
        self.system_prompt = system_prompt
        # Predict is faster than ChainOfThought: no reasoning preamble, same output fields.
        # Analysis is a structured extraction task, not multi-step reasoning.
        self.module = dspy.Predict(AnalysisSignature)
        self._initialized = True

    def __new__(cls, system_prompt: str):
        """Create or return existing AnalysisService instance for the system prompt.
        
        Implements singleton pattern per system prompt to reuse DSPy modules
        and avoid redundant initialization.
        
        Args:
            system_prompt (str): System instructions for analysis
        
        Returns:
            AnalysisService: Singleton instance for the given system prompt
        """
        key = system_prompt or ""
        if key not in cls._instances:
            cls._instances[key] = super().__new__(cls)
        return cls._instances[key]

    def run(self, user_query: str) -> Dict[str, Any]:
        """Analyze user query to extract intent, keywords, entities, and sub-tasks.
        
        Uses DSPy ChainOfThought with AnalysisSignature to understand the query
        structure. Falls back to simple keyword extraction on failure.
        
        Args:
            user_query (str): The user's question or request
        
        Returns:
            Dict[str, Any]: Analysis result containing:
                - 'intent' (str): Query intent classification
                - 'keywords' (List[str]): Extracted keywords
                - 'named_entities' (List[str]): Identified entities
                - 'sub_tasks' (List[str]): Decomposed sub-tasks
        """
        try:
            result = self.module(user_query=user_query, system_prompt=self.system_prompt)
            return {
                "intent": safe_str(getattr(result, "intent", "unknown")),
                "keywords": safe_list(getattr(result, "keywords", [])),
                "named_entities": safe_list(getattr(result, "named_entities", [])),
                "sub_tasks": safe_list(getattr(result, "sub_tasks", [])),
            }
        except Exception:
            return {
                "intent": "general_query",
                "keywords": keyword_fallback(user_query),
                "named_entities": [],
                "sub_tasks": [user_query.strip()] if user_query.strip() else [],
            }
