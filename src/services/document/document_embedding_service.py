from typing import Dict, List
import logging

from utils.service.helpers import EmbeddingServiceFactory

logger = logging.getLogger(__name__)

class DocumentEmbeddingService:
    """Service for generating embeddings for document chunks."""
    
    def __init__(self, embedding_model:str = "text-embedding-3-small"):
        self.embedding_model = embedding_model
    
    def generate_embeddings(self, chunks:List[str]) -> List[List[float]]:
        """Generate embeddings for a list of text chunks."""
        
        if not chunks:
            return []
        
        logger.info(f"Generating embeddings for {len(chunks)} chunks using model {self.embedding_model}...")
        # Use cached embedding model from factory
        embedding_generator = EmbeddingServiceFactory.get_embeddings(
            model=self.embedding_model, provider="openai"
        )
        return embedding_generator.embed_documents(chunks)
    
def embedding_manager(embedding_model:str = "text-embedding-3-small")->DocumentEmbeddingService:
    """Factory function to create a DocumentEmbeddingService instance."""
    
    return DocumentEmbeddingService(embedding_model=embedding_model)