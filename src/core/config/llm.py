"""
LLM configuration for OpenAI models with DSPy integration.
"""
import os
from typing import Optional
from openai import OpenAI, AsyncOpenAI
import dspy
from core.models.llm_models import LLM_MODELS, EMBEDDING_MODELS


class LLMConfig:
    """Configuration class for LLM settings and DSPy integration.
    
    Manages language model configuration including model selection, generation
    parameters, and integration with the DSPy framework. Supports multiple OpenAI
    models and configurable sampling parameters.
    
    Attributes:
        MODELS (dict): Supported LLM models with their specifications
        EMBEDDINGS (dict): Supported embedding models with their dimensions
        api_key (Optional[str]): OpenAI API key for authentication
        model (str): Name of the LLM model (default: "gpt-4o-mini")
        embedding_model (str): Name of the embedding model (default: "text-embedding-3-small")
        temperature (float): Sampling temperature for generation (default: 0.7)
        max_tokens (Optional[int]): Maximum tokens in response (default: None)
        timeout (int): Request timeout in seconds (default: 60)
        max_retries (int): Maximum number of retry attempts (default: 3)
        top_p (float): Nucleus sampling parameter (default: 1.0)
        frequency_penalty (float): Frequency penalty for token generation (default: 0.0)
        presence_penalty (float): Presence penalty for token generation (default: 0.0)
    """
    
    # Supported models with dimensions
    MODELS = LLM_MODELS
    EMBEDDINGS = EMBEDDING_MODELS
    REASONING_MODELS = {"gpt-5-mini"}
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "gpt-4o-mini",
        embedding_model: str = "text-embedding-3-small",
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs
    ):
        """Initialize LLM configuration.
        
        Args:
            api_key (Optional[str], optional): OpenAI API key. If None, reads from
                OPENAI_API_KEY environment variable. Defaults to None.
            model (str, optional): LLM model name (e.g., "gpt-4o-mini", "gpt-5-mini").
                Defaults to "gpt-4o-mini".
            embedding_model (str, optional): Embedding model name.
                Defaults to "text-embedding-3-small".
            temperature (float, optional): Sampling temperature (0.0-2.0). Higher values
                make output more random. Defaults to 0.7.
            max_tokens (Optional[int], optional): Maximum tokens in response. If None,
                uses model's default. Defaults to None.
            **kwargs: Additional parameters including:
                - timeout (int): Request timeout in seconds (default: 60)
                - max_retries (int): Maximum retry attempts (default: 3)
                - top_p (float): Nucleus sampling parameter (default: 1.0)
                - frequency_penalty (float): Frequency penalty (default: 0.0)
                - presence_penalty (float): Presence penalty (default: 0.0)
        
        Raises:
            ValueError: If model or embedding_model is not supported.
        """
        self.api_key = api_key or os.getenv("OPENAI_API_KEY") or os.getenv("OPENAI_API_KEY_2")
        self.model = model
        self.embedding_model = embedding_model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = kwargs.get("timeout", 60)
        self.max_retries = kwargs.get("max_retries", 3)
        self.top_p = kwargs.get("top_p", 1.0)
        self.frequency_penalty = kwargs.get("frequency_penalty", 0.0)
        self.presence_penalty = kwargs.get("presence_penalty", 0.0)
        
        self._validate()
    
    def _validate(self):
        """Validate configuration parameters.
        
        Raises:
            ValueError: If model is not in MODELS or embedding_model is not in EMBEDDINGS.
        """
        if self.model not in self.MODELS:
            raise ValueError(f"Unknown model: {self.model}. Available: {self.MODELS}")
        if self.embedding_model not in self.EMBEDDINGS:
            raise ValueError(f"Unknown embedding: {self.embedding_model}")
    
    @classmethod
    def from_env(cls) -> "LLMConfig":
        """Create configuration from environment variables.
        
        Reads configuration from:
        - OPENAI_API_KEY: OpenAI API key (required)
        - LLM_MODEL: Model name (default: "gpt-4o-mini")
        - EMBEDDING_MODEL: Embedding model (default: "text-embedding-3-small")
        - LLM_TEMPERATURE: Sampling temperature (default: 0.7)
        - LLM_MAX_TOKENS: Maximum response tokens (default: None)
        - LLM_TIMEOUT: Request timeout in seconds (default: 60)
        - LLM_MAX_RETRIES: Maximum retry attempts (default: 3)
        
        Returns:
            LLMConfig: Configured instance with values from environment.
        """
        requested_model = os.getenv("LLM_MODEL", "gpt-4o-mini")
        model = requested_model if requested_model in LLM_MODELS else LLM_MODELS[0]

        return cls(
            api_key=os.getenv("OPENAI_API_KEY"),
            model=model,
            embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
            temperature=float(os.getenv("LLM_TEMPERATURE", "0.7")),
            max_tokens=int(os.getenv("LLM_MAX_TOKENS")) if os.getenv("LLM_MAX_TOKENS") else None,
            timeout=int(os.getenv("LLM_TIMEOUT", "60")),
            max_retries=int(os.getenv("LLM_MAX_RETRIES", "3"))
        )
    
    def embedding_dimensions(self) -> int:
        """Get embedding dimensions for the configured embedding model.
        
        Returns:
            int: Vector dimension size for the embedding model.
        """
        return self.EMBEDDINGS[self.embedding_model]
    
    def _create_lm(self) -> dspy.LM:
        """Internal: Create DSPy LM instance.
        
        Returns:
            dspy.LM: Configured DSPy language model instance.
        
        Raises:
            ValueError: If API key is not set.
        """
        if not self.api_key:
            raise ValueError("OPENAI_API_KEY required")
        
        temperature = self.temperature
        max_tokens = self.max_tokens
        if self.model in self.REASONING_MODELS:
            if temperature not in (1.0, None):
                temperature = 1.0
            if max_tokens is not None and max_tokens < 16000:
                max_tokens = 16000

        return dspy.LM(
            model=f"openai/{self.model}",
            api_key=self.api_key,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=self.top_p,
            frequency_penalty=self.frequency_penalty,
            presence_penalty=self.presence_penalty,
            timeout=self.timeout,
            max_retries=self.max_retries
        )
    
    def configure_dspy(self, set_global: bool = False) -> dspy.LM:
        """Configure DSPy LM for use with DSPy modules.
        
        Creates a DSPy-compatible language model instance and optionally sets it
        as the global default for all DSPy operations.
        
        Args:
            set_global (bool, optional): If True, sets this LM as the global default
                for dspy.configure(). Defaults to False.
        
        Returns:
            dspy.LM: Configured DSPy language model instance.
        """
        lm = self._create_lm()
        if set_global:
            dspy.configure(lm=lm)
        return lm


def _get_client(async_client: bool = False, **kwargs):
    """Internal: Create OpenAI client (sync or async).
    
    Args:
        async_client (bool, optional): If True, creates AsyncOpenAI client.
            Otherwise creates sync OpenAI client. Defaults to False.
        **kwargs: Client configuration options including:
            - api_key (str): OpenAI API key
            - timeout (int): Request timeout in seconds (default: 60)
            - max_retries (int): Maximum retry attempts (default: 3)
    
    Returns:
        Union[OpenAI, AsyncOpenAI]: Configured OpenAI client instance.
    """
    client_class = AsyncOpenAI if async_client else OpenAI
    return client_class(
        api_key=kwargs.get("api_key") or os.getenv("OPENAI_API_KEY"),
        timeout=kwargs.get("timeout", 60),
        max_retries=kwargs.get("max_retries", 3)
    )


def get_openai_client(**kwargs) -> OpenAI:
    """Create OpenAI client for synchronous API calls.
    
    Args:
        **kwargs: Client configuration options (api_key, timeout, max_retries).
    
    Returns:
        OpenAI: Configured synchronous OpenAI client instance.
    """
    return _get_client(async_client=False, **kwargs)


def get_async_openai_client(**kwargs) -> AsyncOpenAI:
    """Create async OpenAI client for asynchronous API calls.
    
    Args:
        **kwargs: Client configuration options (api_key, timeout, max_retries).
    
    Returns:
        AsyncOpenAI: Configured asynchronous OpenAI client instance.
    """
    return _get_client(async_client=True, **kwargs)


def get_dspy_lm(model: str = "gpt-4o-mini", set_global: bool = True, **kwargs) -> dspy.LM:
    """Quick DSPy LM setup with minimal configuration.
    
    Convenience function for quickly creating and configuring a DSPy language model.
    Useful for scripts and tests that need a simple LM setup.
    
    Args:
        model (str, optional): Model name (e.g., "gpt-4o-mini", "gpt-5-mini").
            Defaults to "gpt-4o-mini".
        set_global (bool, optional): If True, sets as global DSPy default.
            Defaults to True.
        **kwargs: Additional config parameters passed to LLMConfig:
            - api_key (str): OpenAI API key
            - temperature (float): Sampling temperature
            - max_tokens (int): Maximum response tokens
            - etc.
    
    Returns:
        dspy.LM: Configured DSPy language model instance.
    """
    config = LLMConfig(model=model, **kwargs)
    return config.configure_dspy(set_global=set_global)

