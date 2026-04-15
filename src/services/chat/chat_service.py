"""Chat service for LLM interactions using DSPy."""
import logging
from typing import Optional, List, Dict, Any
import dspy
from core.config.llm import LLMConfig
from utils.service.helpers import get_app_config
from signatures import ThinkingSignature
import threading

logger = logging.getLogger(__name__)


class ChatService:
    """Service for managing LLM chat interactions."""
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        """Create or return the singleton ChatService instance.
        
        Ensures only one chat service exists across the application for
        consistent conversation state and LLM configuration management.
        Uses thread-safe double-checked locking.
        
        Returns:
            ChatService: The singleton chat service instance
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        """Initialize chat service state variables.
        
        Sets up configuration placeholders, LLM instance, thinking module,
        and conversation history storage. Skips if already initialized.
        """
        if self._initialized:
            return
        
        self.config: Optional[LLMConfig] = None
        self.lm: Optional[dspy.LM] = None
        self.thinking_module: Optional[dspy.Module] = None
        self.conversation_history: List[Dict[str, str]] = []
        self._initialized = True
    
    def initialize(self, config: Optional[LLMConfig] = None) -> None:
        """Initialize the chat service with LLM configuration.
        
        Configures DSPy with the provided or environment-loaded LLM settings
        and creates the thinking module for chain-of-thought reasoning.
        
        Args:
            config (Optional[LLMConfig]): LLM configuration object. If None,
                loads from environment variables via global_config_manager.
        
        Raises:
            RuntimeError: If LLM configuration cannot be loaded
        """
        if config is None:
            logger.info("Loading LLM configuration from environment...")
            app_config = get_app_config(include_llm=True)
            config = app_config.llm

        if config is None:
            raise RuntimeError("LLM configuration could not be loaded")
        
        self.config = config
        self.lm = config.configure_dspy(set_global=True)
        self.thinking_module = dspy.ChainOfThought(ThinkingSignature)
        logger.info(f"✓ Chat service initialized with {config.model}")
    
    def get_lm(self) -> dspy.LM:
        """Get the configured DSPy language model instance.
        
        Returns:
            dspy.LM: The active language model
        
        Raises:
            RuntimeError: If chat service is not initialized
        """
        if self.lm is None:
            raise RuntimeError("Chat service not initialized. Call initialize() first.")
        return self.lm
    
    def chat(self, message: str, system_prompt: Optional[str] = None) -> str:
        """Send a chat message and get an LLM response.
        
        Provides stateless single-turn chat functionality with optional system
        prompt. Stores messages in conversation history for context tracking.
        
        Args:
            message (str): User's message/question
            system_prompt (Optional[str]): Optional system instructions to guide
                the LLM's behavior and response style
        
        Returns:
            str: LLM's response text
        
        Raises:
            RuntimeError: If chat service is not initialized
        """
        lm = self.get_lm()
        
        # Build prompt with system instructions if provided
        if system_prompt:
            full_prompt = f"{system_prompt}\n\nUser: {message}\nAssistant:"
        else:
            full_prompt = message
        
        # Get response from LLM
        response = lm(full_prompt)
        
        # Store in conversation history  
        self.conversation_history.append({
            "role": "user",
            "content": message
        })
        self.conversation_history.append({
            "role": "assistant",
            "content": response
        })
        
        return response
    
    def chat_with_context(self, message: str, use_history: bool = True) -> str:
        """Send a chat message with conversation history as context.
        
        Provides multi-turn conversational capability by including recent message
        history in the prompt. Useful for follow-up questions and contextual responses.
        
        Args:
            message (str): User's message/question
            use_history (bool): Whether to include recent conversation history
                (last 3 exchanges / 6 messages). Defaults to True.
        
        Returns:
            str: LLM's response text incorporating conversation context
        
        Raises:
            RuntimeError: If chat service is not initialized
        """
        lm = self.get_lm()
        
        if use_history and self.conversation_history:
            # Build context from history
            context_parts = []
            for msg in self.conversation_history[-6:]:  # Last 3 exchanges
                role = msg["role"].capitalize()
                context_parts.append(f"{role}: {msg['content']}")
            
            context = "\n".join(context_parts)
            full_prompt = f"{context}\n\nUser: {message}\nAssistant:"
        else:
            full_prompt = f"User: {message}\nAssistant:"
        
        response = lm(full_prompt)
        
        # Store in history
        self.conversation_history.append({"role": "user", "content": message})
        self.conversation_history.append({"role": "assistant", "content": response})
        
        return response

    def chat_with_thinking(self, message: str, use_history: bool = True) -> Dict[str, str]:
        """Send a chat message and return both reasoning process and final answer.
        
        Uses DSPy's ChainOfThought to make the LLM's reasoning explicit before
        generating the final response. Useful for transparent decision-making
        and debugging.

        Args:
            message (str): User's message/question
            use_history (bool): Whether to include recent conversation context
                (last 3 exchanges / 6 messages). Defaults to True.

        Returns:
            Dict[str, str]: Dictionary containing:
                - 'thinking': The LLM's reasoning process
                - 'answer': The final response
        
        Raises:
            RuntimeError: If chat service is not initialized
        """
        if self.thinking_module is None:
            raise RuntimeError("Chat service not initialized. Call initialize() first.")

        if use_history and self.conversation_history:
            context_parts = []
            for msg in self.conversation_history[-6:]:
                role = msg["role"].capitalize()
                context_parts.append(f"{role}: {msg['content']}")

            context = "\n".join(context_parts)
            full_prompt = f"{context}\n\nUser: {message}\nAssistant:"
        else:
            full_prompt = f"User: {message}\nAssistant:"

        result = self.thinking_module(question=full_prompt)
        answer = result.answer

        self.conversation_history.append({"role": "user", "content": message})
        self.conversation_history.append({"role": "assistant", "content": answer})

        return {
            "thinking": result.thinking,
            "answer": answer,
        }
    
    def clear_history(self) -> None:
        """Clear the conversation history.
        
        Removes all stored messages from the conversation history, useful
        for starting fresh conversations or managing memory usage.
        """
        self.conversation_history = []
        logger.info("Conversation history cleared")
    
    def get_history(self) -> List[Dict[str, str]]:
        """Get a copy of the conversation history.
        
        Returns:
            List[Dict[str, str]]: List of message dictionaries, each containing
                'role' ('user' or 'assistant') and 'content' (message text)
        """
        return self.conversation_history.copy()
    
    def change_model(self, model: str) -> None:
        """Switch to a different LLM model.
        
        Reconfigures DSPy with the new model while preserving conversation
        history and other settings.
        
        Args:
            model (str): Model identifier (e.g., 'gpt-4o', 'gpt-4o-mini',
                'claude-3-5-sonnet-20241022')
        
        Raises:
            RuntimeError: If chat service is not initialized
        """
        if self.config is None:
            raise RuntimeError("Chat service not initialized")
        
        self.config.model = model
        self.lm = self.config.configure_dspy(set_global=True)
        logger.info(f"✓ Switched to model: {model}")
    
    def change_temperature(self, temperature: float) -> None:
        """Adjust the temperature parameter for response randomness.
        
        Higher values (e.g., 1.0-2.0) produce more creative/random outputs.
        Lower values (e.g., 0.0-0.3) produce more deterministic outputs.
        
        Args:
            temperature (float): Temperature value, typically between 0.0 and 2.0.
                0.0 = most deterministic, 2.0 = most random.
        
        Raises:
            RuntimeError: If chat service is not initialized
        """
        if self.config is None:
            raise RuntimeError("Chat service not initialized")
        
        self.config.temperature = temperature
        self.lm = self.config.configure_dspy(set_global=True)
        logger.info(f"✓ Temperature set to: {temperature}")


def get_chat_service() -> ChatService:
    """Get the singleton chat service instance.
    
    Provides access to the global chat service for LLM interactions.
    The instance must be initialized with initialize() before use.
    
    Returns:
        ChatService: The singleton chat service instance
    """
    return ChatService()

