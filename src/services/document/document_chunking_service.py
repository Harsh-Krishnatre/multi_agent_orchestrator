from typing import List
import logging

logger = logging.getLogger(__name__)

class DocumentChunkingService:
    """Service for chunking documents into smaller pieces."""
    
    def __init__(self, chunk_size:int = 500, chunk_overlap:int = 50):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
    
    def chunk_text(self, text:str) -> List[str]:
        """Chunk text using token-aware splitting with character fallback."""

        from langchain_text_splitters import RecursiveCharacterTextSplitter, TokenTextSplitter

        if not text:
            return []
        
        try:
            token_splitter = TokenTextSplitter(
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
            )
            return token_splitter.split_text(text)
        except Exception:
            logger.warning("TokenTextSplitter unavailable, falling back to RecursiveCharacterTextSplitter")
            text_splitter = RecursiveCharacterTextSplitter(
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
                separators=["\n\n", "\n", " ", ""],
            )
            return text_splitter.split_text(text)
    
def chunking_manager(chunk_size:int = 500, chunk_overlap:int = 50)->DocumentChunkingService:
    """Factory function to create a DocumentChunkingService instance."""
    
    return DocumentChunkingService(chunk_size=chunk_size, chunk_overlap=chunk_overlap)