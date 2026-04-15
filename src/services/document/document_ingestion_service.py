from typing import Dict, List
import logging

logger = logging.getLogger(__name__)

class DocumentIngestionService:
    """Service for ingesting documents into the database."""
    def __init__(self, dir:str = None):
        self.dir = dir
    
    def ingest_directory(self, recreate:bool = False, dry_run:bool=False) -> Dict:
        """Ingest documents from a directory into the database.
        
        Args:
            recreate: If True, delete existing collection before ingesting
            dry_run: If True, do not actually ingest, just return what would be done
        """
        try:
            logger.info(f"Starting document ingestion from directory: {self.dir}")
            
            if dry_run:
                logger.info("Dry run enabled. No changes will be made.")
                return {"status": "dry_run", "message": f"Would ingest documents from {self.dir}"}
            
            files = self._discover_files(self.dir)
            extracted_text = self._extract_text(files)

            return {
                "status": "success",
                "message": f"Extracted documents from {self.dir}",
                "total_files": len(extracted_text),
                "details": extracted_text,
            }

        except Exception as e:
            logger.error(f"Document ingestion failed: {str(e)}")
            raise
        
    def _discover_files(self, input_dir:str) -> Dict[str, List[str]]:
        """Discover files in the input directory."""

        from pathlib import Path
        path = Path(input_dir)

        if not path.exists() or not path.is_dir():
            raise ValueError(f"Input directory does not exist or is not a directory: {input_dir}")

        pdf_files = list(path.rglob("*.pdf"))  
        doc_files = list(path.rglob("*.docx"))
        ppt_files = list(path.rglob("*.pptx"))

        return {
            "pdf": pdf_files,
            "docx": doc_files,
            "pptx": ppt_files
        }          
    
    def _extract_pdf(self, file_names: List) -> Dict[str, str]:
        """Extract text from a PDF file."""
        try:
            from langchain_community.document_loaders import PyPDFLoader

            result: Dict[str, str] = {}

            for file in file_names:
                logger.info(f"Extracting text from PDF file: {file}")
                loader = PyPDFLoader(str(file))
                pages = loader.lazy_load()
                text = "\n".join(page.page_content for page in pages if page.page_content)
                result[str(file)] = text

            return result
        except ImportError:
            logger.error("PyPDFLoader requires langchain-community and pypdf packages.")
            raise
        except Exception as e:
            logger.error(f"Failed to extract text from PDF files: {str(e)}")
            raise
    
    def _extract_docx(self, file_names: List) -> Dict[str, str]:
        """Extract text from a DOCX file."""
        try:
            from langchain_community.document_loaders import Docx2txtLoader

            result: Dict[str, str] = {}

            for file in file_names:
                logger.info(f"Extracting text from DOCX file: {file}")
                loader = Docx2txtLoader(str(file))
                doc_pages = loader.lazy_load()
                text = "\n".join(page.page_content for page in doc_pages if page.page_content)
                result[str(file)] = text

            return result
        except ImportError:
            logger.error("Docx2txtLoader requires langchain-community and docx2txt packages.")
            raise
        except Exception as e:
            logger.error(f"Failed to extract text from DOCX files: {str(e)}")
            raise
    
    def _extract_pptx(self, file_names: List) -> Dict[str, str]:
        """Extract text from a PPTX file."""

        try:
            from langchain_community.document_loaders import UnstructuredPowerPointLoader
            result: Dict[str, str] = {}
            for file in file_names:
                logger.info(f"Extracting text from PPTX file: {file}")
                loader = UnstructuredPowerPointLoader(str(file))
                doc_pages = loader.lazy_load()
                text = "\n".join(page.page_content for page in doc_pages if page.page_content)
                result[str(file)] = text

            return result
        except ImportError:
            logger.error("UnstructuredPowerPointLoader requires langchain-community and unstructured packages.")
            raise
        except Exception as e:
            logger.error(f"Failed to extract text from PPTX files: {str(e)}")
            raise

    def _extract_text(self, files: Dict[str, List]) -> List[Dict[str, str]]:
        """Extract text from a file based on its type."""

        extracted_documents: List[Dict[str, str]] = []
        

        for file_type, file_names in files.items():
            if not file_names:
                logger.info(f"No {file_type.upper()} files found in directory")
                continue

            if file_type == "pdf":
                extracted = self._extract_pdf(file_names)
            elif file_type == "docx":
                extracted = self._extract_docx(file_names)
            elif file_type == "pptx":
                extracted = self._extract_pptx(file_names)
            else:
                raise ValueError(f"Unsupported file type key: {file_type}")

            for file_name, raw_text in extracted.items():
                extracted_documents.append(
                    {
                        "file_name": file_name,
                        "file_type": file_type,
                        "raw_text": raw_text,
                    }
                )

        return extracted_documents
    
def ingest_manager(dir: str = None) -> DocumentIngestionService:
    """Factory function to create a DocumentIngestionService instance."""
    
    return DocumentIngestionService(dir=dir)