"""Document ingestion configuration and environment loading."""

import os


class DocumentConfig:
	"""Configuration class for document ingestion pipeline.
	
	Manages settings for document chunking, embedding generation, and batch processing
	during the ingestion of documents into the vector database.
	
	Attributes:
		dir (str): Directory path containing documents to ingest (default: "./docs")
		chunk_size (int): Maximum size of each text chunk in characters (default: 500)
		chunk_overlap (int): Number of overlapping characters between chunks (default: 50)
		embedding_model (str): Name of the embedding model to use (default: "text-embedding-3-small")
		batch_size (int): Number of documents to process in each batch (default: 100)
	"""

	def __init__(
		self,
		dir: str = "./docs",
		chunk_size: int = 500,
		chunk_overlap: int = 50,
		embedding_model: str = "text-embedding-3-small",
		batch_size: int = 100,
	):
		"""Initialize document configuration.
		
		Args:
			dir (str, optional): Path to directory containing documents.
				Defaults to "./docs".
			chunk_size (int, optional): Maximum characters per text chunk.
				Larger chunks preserve more context but may exceed model limits.
				Defaults to 500.
			chunk_overlap (int, optional): Overlapping characters between chunks.
				Helps maintain context across chunk boundaries. Defaults to 50.
			embedding_model (str, optional): OpenAI embedding model name.
				Defaults to "text-embedding-3-small".
			batch_size (int, optional): Number of documents to process together.
				Larger batches improve throughput but use more memory. Defaults to 100.
		"""
		self.dir = dir
		self.chunk_size = chunk_size
		self.chunk_overlap = chunk_overlap
		self.embedding_model = embedding_model
		self.batch_size = batch_size

	@classmethod
	def from_env(cls) -> "DocumentConfig":
		"""Create document config from environment variables.
		
		Reads configuration from:
		- DOCUMENTS_DIR: Path to documents directory (default: "./docs")
		- DOC_CHUNK_SIZE: Chunk size in characters (default: 500)
		- DOC_CHUNK_OVERLAP: Overlap size in characters (default: 50)
		- EMBEDDING_MODEL: Embedding model name (default: "text-embedding-3-small")
		- DOC_BATCH_SIZE: Batch size for processing (default: 100)
		
		Returns:
			DocumentConfig: Configured instance with values from environment.
		"""
		return cls(
			dir=os.getenv("DOCUMENTS_DIR", "./docs"),
			chunk_size=int(os.getenv("DOC_CHUNK_SIZE", "500")),
			chunk_overlap=int(os.getenv("DOC_CHUNK_OVERLAP", "50")),
			embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
			batch_size=int(os.getenv("DOC_BATCH_SIZE", "100")),
		)


doc_config_manager = DocumentConfig()

