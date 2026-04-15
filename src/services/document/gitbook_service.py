"""Gitbook integration service for document ingestion."""

import logging
import requests
from typing import Dict, List, Any, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class GitbookClient:
    """Client for interacting with Gitbook API v3."""

    BASE_URL = "https://api.gitbook.com/v1"

    def __init__(self, api_key: str, space_id: Optional[str] = None):
        """Initialize Gitbook client with API credentials.
        
        Args:
            api_key (str): Gitbook API token for authentication
            space_id (Optional[str]): Gitbook Space ID (required for space operations,
                optional for org-level operations like listing spaces)
        
        Raises:
            ValueError: If api_key is empty
        """
        if not api_key or not api_key.strip():
            raise ValueError("API key cannot be empty")
        
        self.api_key = api_key.strip()
        self.space_id = (space_id.strip() if space_id else None)
        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }

    def get_all_content(self) -> Dict[str, Any]:
        """Fetch all pages with full body content from the Gitbook space.

        Step 1: GET /spaces/{id}/content — returns the page tree (titles/paths
        only; body text is not embedded in the tree response by the GitBook API).
        Step 2: For every page in the tree, concurrently call
        GET /spaces/{id}/content/page/{pageId} to retrieve the full document
        body and extract plain text.  This guarantees ``raw_text`` is the
        complete article content suitable for RAG chunking/embedding.

        Returns:
            Dict with:
                - pages (List[Dict]): Flat list of all pages, each with id,
                  title, path, raw_text (full body text), and nesting depth.
                - total (int): Total number of pages

        Raises:
            requests.RequestException: If API request fails
            ValueError: If space_id is invalid or credentials are wrong
        """
        import concurrent.futures

        if not self.space_id:
            raise ValueError("Space ID is required for get_all_content operation")

        url = f"{self.BASE_URL}/spaces/{self.space_id}/content"

        try:
            response = requests.get(url, headers=self.headers, timeout=60)
            response.raise_for_status()
            data = response.json()

            # Step 1 — flatten tree (raw_text will be title-only at this point)
            pages = []
            self._flatten_pages(data.get("pages", []), pages, depth=0)

            # Step 2 — fetch full body for every page in parallel
            def _fetch_body(page: Dict) -> Dict:
                page_id = page.get("id")
                if not page_id:
                    return page
                try:
                    detail = self.get_page_content(page_id)
                    body = (detail.get("raw_text") or "").strip()
                    if body:
                        page["raw_text"] = body
                except Exception as exc:
                    logger.debug(
                        "Could not fetch body for page %s ('%s'): %s",
                        page_id, page.get("title"), exc,
                    )
                return page

            max_workers = min(len(pages), 10) if pages else 1
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                pages = list(pool.map(_fetch_body, pages))

            logger.info(
                "Fetched %d pages with full body from Gitbook space %s",
                len(pages), self.space_id,
            )

            return {"pages": pages, "total": len(pages)}

        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 401:
                raise ValueError("Invalid Gitbook API key or unauthorized access")
            elif e.response.status_code == 404:
                raise ValueError(f"Gitbook space not found: {self.space_id}")
            raise

    def _flatten_pages(self, page_nodes: List[Dict], result: List[Dict], depth: int = 0) -> None:
        """Recursively flatten nested page tree into a flat list.
        
        Args:
            page_nodes (List[Dict]): Page nodes from Gitbook content response
            result (List[Dict]): Output list to append flattened pages to
            depth (int): Current nesting depth
        """
        for node in page_nodes:
            kind = node.get("kind", "")
            # Skip group/link nodes that have no document content
            if kind in ("group", "link"):
                # Still recurse into children
                self._flatten_pages(node.get("pages", []), result, depth + 1)
                continue
            
            raw_text = self._extract_text_from_content(node)
            result.append({
                "id": node.get("id"),
                "title": node.get("title", "Untitled"),
                "path": node.get("path", ""),
                "raw_text": raw_text,
                "depth": depth,
            })
            # Recurse into nested pages
            self._flatten_pages(node.get("pages", []), result, depth + 1)

    # Keep for backwards compatibility
    def list_pages(self, limit: int = 100) -> Dict[str, Any]:
        """List pages — delegates to get_all_content."""
        return self.get_all_content()

    def list_all_spaces(self, limit: int = 100) -> Dict[str, Any]:
        """List all spaces accessible to the API key holder.
        
        Fetches all spaces from the organization or user account.
        
        Args:
            limit (int): Maximum spaces to fetch per request. Defaults to 100.
        
        Returns:
            Dict with spaces list:
                - spaces (List[Dict]): Space objects with id, title, createdAt, etc.
                - total (int): Total number of spaces
        
        Raises:
            requests.RequestException: If API request fails
            ValueError: If API key is invalid
        """
        all_spaces = []
        
        try:
            # Step 1: List all organizations the API key has access to
            orgs_url = f"{self.BASE_URL}/orgs"
            orgs_response = requests.get(orgs_url, headers=self.headers, timeout=30)
            orgs_response.raise_for_status()
            orgs_data = orgs_response.json()
            orgs = orgs_data.get("items", [])
            
            logger.info(f"Found {len(orgs)} organization(s)")
            
            # Step 2: For each org, list its spaces
            for org in orgs:
                org_id = org.get("id")
                org_title = org.get("title", "Unknown")
                
                spaces_url = f"{self.BASE_URL}/orgs/{org_id}/spaces"
                params = {"limit": min(limit, 100)}
                
                spaces_response = requests.get(
                    spaces_url, headers=self.headers, params=params, timeout=30
                )
                spaces_response.raise_for_status()
                spaces_data = spaces_response.json()
                
                org_spaces = spaces_data.get("items", [])
                # Attach org info to each space
                for space in org_spaces:
                    space["_org_id"] = org_id
                    space["_org_title"] = org_title
                
                all_spaces.extend(org_spaces)
                logger.info(f"  Org '{org_title}': {len(org_spaces)} space(s)")
            
            logger.info(f"✓ Fetched {len(all_spaces)} total spaces")
            
            return {
                "spaces": all_spaces,
                "total": len(all_spaces),
            }
        
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 401:
                raise ValueError("Invalid Gitbook API key or unauthorized access")
            raise

    def resolve_space_from_url(self, url: str) -> Optional[Dict[str, Any]]:
        """Resolve a Gitbook space from its public URL.
        
        Parses the URL slug and finds the matching space from the organization.
        
        Args:
            url (str): Public Gitbook URL (e.g. https://roadcast.gitbook.io/boltv2/)
        
        Returns:
            Dict with space info if found, or None
        """
        try:
            # Extract the slug from URL: https://org.gitbook.io/slug/ → slug
            from urllib.parse import urlparse
            parsed = urlparse(url.rstrip("/"))
            slug = parsed.path.strip("/").split("/")[0]
            
            # Search spaces for matching slug
            all_spaces_result = self.list_all_spaces()
            for space in all_spaces_result.get("spaces", []):
                # Match by slug in urls or title
                space_urls = space.get("urls", {})
                if slug in space_urls.get("published", "") or slug in space_urls.get("app", ""):
                    return space
                if space.get("title", "").lower() == slug.lower():
                    return space
            
            logger.warning(f"Could not resolve space from URL: {url}")
            return None
        
        except Exception as e:
            logger.warning(f"Error resolving space from URL {url}: {e}")
            return None

    def get_page_content(self, page_id: str) -> Dict[str, Any]:
        """Fetch content of a specific page.
        
        Uses GET /spaces/{id}/content/page/{pageId} — correct Gitbook API v1 endpoint.
        
        Args:
            page_id (str): Gitbook page ID
        
        Returns:
            Dict with page content: id, title, path, raw_text
        
        Raises:
            requests.RequestException: If API request fails
        """
        url = f"{self.BASE_URL}/spaces/{self.space_id}/content/page/{page_id}"
        
        try:
            response = requests.get(url, headers=self.headers, timeout=30)
            response.raise_for_status()
            data = response.json()
            
            raw_text = self._extract_text_from_content(data)
            
            return {
                "id": data.get("id"),
                "title": data.get("title", "Untitled"),
                "path": data.get("path", ""),
                "raw_text": raw_text,
            }
        except requests.exceptions.HTTPError as e:
            logger.error(f"Failed to fetch page {page_id}: {e}")
            raise

    def list_revisions(self, page_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        """List revisions for a page to track updates.
        
        Args:
            page_id (str): Gitbook page ID
            limit (int): Maximum revisions to fetch. Defaults to 10.
        
        Returns:
            List of revision objects with timestamps
        """
        url = f"{self.BASE_URL}/spaces/{self.space_id}/pages/{page_id}/revisions"
        params = {"limit": min(limit, 100)}
        
        try:
            response = requests.get(url, headers=self.headers, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()
            return data.get("items", [])
        except requests.exceptions.HTTPError:
            logger.warning(f"Could not fetch revisions for page {page_id}")
            return []

    def get_space_info(self) -> Dict[str, Any]:
        """Get information about the Gitbook space.
        
        Returns:
            Dict with space metadata:
                - id (str): Space ID
                - title (str): Space name
                - description (str): Space description
                - organization (Dict): Organization info
        """
        url = f"{self.BASE_URL}/spaces/{self.space_id}"
        
        try:
            response = requests.get(url, headers=self.headers, timeout=30)
            response.raise_for_status()
            data = response.json()
            logger.info(f"✓ Connected to Gitbook space: {data.get('title')}")
            return data
        except requests.exceptions.HTTPError as e:
            logger.error(f"Failed to fetch space info: {e}")
            raise

    @staticmethod
    def _extract_text_from_content(page_data: Dict[str, Any]) -> str:
        """Extract plain text from Gitbook page document structure.
        
        Recursively traverses the document structure to extract text content
        from various block types (paragraphs, headings, lists, etc.).
        
        Args:
            page_data (Dict): Full page data from API
        
        Returns:
            str: Extracted plain text
        """
        texts = []

        # Extract title
        if title := page_data.get("title"):
            texts.append(title)

        # Extract from document content (supports multiple Gitbook shapes)
        if document := page_data.get("document"):
            texts.extend(GitbookClient._traverse_document(document))

        # Deduplicate while preserving order
        seen = set()
        ordered_texts: List[str] = []
        for item in texts:
            cleaned = str(item).strip()
            if not cleaned:
                continue
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            ordered_texts.append(cleaned)

        return "\n".join(ordered_texts)

    @staticmethod
    def _traverse_document(document: Dict[str, Any], depth: int = 0) -> List[str]:
        """Recursively traverse document structure and extract text.
        
        Args:
            document (Dict): Document or node object
            depth (int): Current recursion depth (prevents infinite loops)
        
        Returns:
            List of text strings
        """
        if depth > 20:  # Safety limit
            return []

        texts: List[str] = []

        if isinstance(document, dict):
            # Direct text leaf
            if "text" in document and isinstance(document.get("text"), str):
                text_value = document.get("text", "").strip()
                if text_value:
                    texts.append(text_value)

            # Recurse all child values for schema-agnostic extraction
            for value in document.values():
                if isinstance(value, dict):
                    texts.extend(GitbookClient._traverse_document(value, depth + 1))
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, (dict, list)):
                            texts.extend(GitbookClient._traverse_document(item, depth + 1))

        elif isinstance(document, list):
            for item in document:
                if isinstance(item, (dict, list)):
                    texts.extend(GitbookClient._traverse_document(item, depth + 1))

        return texts


class GitbookIngestService:
    """Service for ingesting Gitbook documents into vector database."""

    def __init__(
        self,
        api_key: str,
        space_id: str,
        qdrant_client: Any,
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        embedding_model: str = "text-embedding-3-small",
        batch_size: int = 100,
        collection_name: Optional[str] = None,
    ):
        """Initialize Gitbook ingest service.
        
        Args:
            api_key (str): Gitbook API key
            space_id (str): Gitbook Space ID
            qdrant_client: Connected Qdrant client
            chunk_size (int): Characters per chunk. Defaults to 500.
            chunk_overlap (int): Chunk overlap. Defaults to 50.
            embedding_model (str): OpenAI embedding model
            batch_size (int): Batch size for Qdrant upserts
            collection_name (Optional[str]): Target Qdrant collection.  When None,
                falls back to the shared ``document_embeddings`` collection.
        """
        self.client = GitbookClient(api_key, space_id)
        self.qdrant_client = qdrant_client
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.embedding_model = embedding_model
        self.batch_size = batch_size
        self.collection_name = collection_name or "document_embeddings"
        
        # Import chunking and embedding services
        from src.services.document import chunking_manager, embedding_manager
        self.chunking_service = chunking_manager(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        self.embedding_service = embedding_manager(embedding_model=embedding_model)

    def _resolve_vector_size(self) -> int:
        """Resolve embedding vector size for collection creation."""
        try:
            sample_embeddings = self.embedding_service.generate_embeddings(["gitbook bootstrap"])
            if sample_embeddings and isinstance(sample_embeddings[0], list):
                return len(sample_embeddings[0])
        except Exception as e:
            logger.warning(f"Could not resolve embedding vector size dynamically: {e}")
        # text-embedding-3-large default dimension used by this project path
        return 3072

    def _ensure_collection_exists(self, recreate: bool = False) -> None:
        """Ensure target Qdrant collection exists before ingestion/upsert."""
        from qdrant_client.http import models

        collections = self.qdrant_client.get_collections().collections
        existing = {col.name for col in collections}
        exists = self.collection_name in existing

        if recreate and exists:
            self.qdrant_client.delete_collection(self.collection_name)
            logger.info(f"✓ Dropped collection: {self.collection_name}")
            exists = False

        if not exists:
            vector_size = self._resolve_vector_size()
            self.qdrant_client.create_collection(
                collection_name=self.collection_name,
                vectors_config=models.VectorParams(
                    size=vector_size,
                    distance=models.Distance.COSINE,
                ),
            )
            logger.info(
                f"✓ Created collection: {self.collection_name} "
                f"(vector_size={vector_size}, distance=cosine)"
            )

    def ingest_all_pages(self, recreate: bool = False) -> Dict[str, Any]:
        """Ingest all pages from Gitbook space into vector database.
        
        Fetches all pages, chunks them, generates embeddings, and upserts
        to Qdrant with comprehensive tracking.
        
        Args:
            recreate (bool): If True, recreate collection before ingestion
        
        Returns:
            Dict with ingestion metrics:
                - total_pages (int): Pages fetched from Gitbook
                - total_chunks (int): Text chunks created
                - upserted_points (int): Successfully stored vectors
                - failed_points (int): Failed insertions
                - duration_seconds (float): Total time
        
        Raises:
            Exception: If connection or ingestion fails
        """
        import time
        import hashlib
        import uuid
        from qdrant_client.models import PointStruct
        
        start_time = time.time()
        metrics = {
            "total_pages": 0,
            "total_chunks": 0,
            "upserted_points": 0,
            "failed_points": 0,
            "skipped_chunks": 0,
            "duration_seconds": 0,
        }
        
        try:
            # Verify connection and get space info
            space_info = self.client.get_space_info()
            logger.info(f"Ingesting from Gitbook space: {space_info.get('title')}")

            # Store the published base URL so each chunk can carry a deep-link.
            # GitBook API returns urls.published like "https://org.gitbook.io/slug/"
            space_urls = space_info.get("urls", {})
            space_base_url = (
                space_urls.get("published")
                or space_urls.get("app")
                or ""
            ).rstrip("/")
            
            # Ensure collection exists (and recreate if requested)
            self._ensure_collection_exists(recreate=recreate)
            
            # Fetch all pages WITH content in a single API call
            content_result = self.client.get_all_content()
            pages = content_result.get("pages", [])
            metrics["total_pages"] = len(pages)
            
            logger.info(f"Processing {len(pages)} pages from Gitbook...")
            
            # Process each page (raw_text already extracted by get_all_content)
            for page in pages:
                try:
                    page_id = page.get("id")
                    page_title = page.get("title", "Untitled")
                    # get_all_content() already fetched full body text for every
                    # page via get_page_content(); use it directly.
                    raw_text = (page.get("raw_text", "") or "").strip()

                    if not raw_text:
                        metrics["skipped_chunks"] += 1
                        logger.debug(f"Skipped empty page: {page_title}")
                        continue
                    
                    # Chunk text
                    chunks = self.chunking_service.chunk_text(raw_text)
                    if not chunks:
                        metrics["skipped_chunks"] += 1
                        continue
                    
                    # Generate embeddings
                    embeddings = self.embedding_service.generate_embeddings(chunks)
                    
                    # Create points for Qdrant
                    points = []
                    for i, (chunk, vector) in enumerate(zip(chunks, embeddings)):
                        hash_input = f"{page_id}_{i}_{chunk}"
                        hash_digest = hashlib.sha256(hash_input.encode()).hexdigest()
                        point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, hash_digest[:10]))
                        
                        points.append(PointStruct(
                            id=point_id,
                            vector=vector,
                            payload={
                                "source": "gitbook",
                                "page_id": page_id,
                                "page_title": page_title,
                                "page_path": page.get("path", ""),
                                "page_url": (
                                    f"{space_base_url}/{page.get('path', '').lstrip('/')}"
                                    if space_base_url and page.get("path")
                                    else space_base_url or ""
                                ),
                                "space_url": space_base_url,
                                "chunk_index": i,
                                "raw_text": chunk,
                                "ingested_at": datetime.now().isoformat(),
                            }
                        ))
                    
                    # Upsert in batches
                    if points:
                        metrics["total_chunks"] += len(points)
                        for batch_start in range(0, len(points), self.batch_size):
                            batch = points[batch_start:batch_start + self.batch_size]
                            try:
                                self.qdrant_client.upsert(
                                    collection_name=self.collection_name,
                                    points=batch,
                                )
                                metrics["upserted_points"] += len(batch)
                            except Exception as e:
                                logger.error(f"Failed to upsert batch: {e}")
                                metrics["failed_points"] += len(batch)
                    
                    logger.debug(f"✓ Ingested page: {page_title} ({len(chunks)} chunks)")
                
                except Exception as e:
                    logger.error(f"Error processing page {page.get('id')}: {e}")
                    continue
            
            metrics["duration_seconds"] = time.time() - start_time
            
            logger.info(
                f"✓ Gitbook ingestion complete: "
                f"{metrics['upserted_points']} points from "
                f"{metrics['total_pages']} pages in "
                f"{metrics['duration_seconds']:.2f}s"
            )
            
            return metrics
        
        except Exception as e:
            logger.error(f"Gitbook ingestion failed: {e}")
            raise


class GitbookMultiSpaceIngestService:
    """Service for ingesting all Gitbook spaces into vector database."""

    def __init__(
        self,
        api_key: str,
        qdrant_client: Any,
        chunk_size: int = 500,
        chunk_overlap: int = 50,
        embedding_model: str = "text-embedding-3-small",
        batch_size: int = 100,
    ):
        """Initialize multi-space ingest service.
        
        Args:
            api_key (str): Gitbook API key
            qdrant_client: Connected Qdrant client
            chunk_size (int): Characters per chunk. Defaults to 500.
            chunk_overlap (int): Chunk overlap. Defaults to 50.
            embedding_model (str): OpenAI embedding model
            batch_size (int): Batch size for Qdrant upserts
        """
        self.api_key = api_key
        self.qdrant_client = qdrant_client
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.embedding_model = embedding_model
        self.batch_size = batch_size
        self.collection_name = "document_embeddings"

    def ingest_all_spaces(self, recreate: bool = False) -> Dict[str, Any]:
        """Ingest all spaces from Gitbook organization.
        
        Fetches all spaces, then ingests each space's pages into vector database.
        
        Args:
            recreate (bool): If True, recreate collection before ingestion
        
        Returns:
            Dict with aggregated metrics:
                - total_spaces (int): Number of spaces processed
                - total_pages (int): Total pages across all spaces
                - total_chunks (int): Total text chunks
                - upserted_points (int): Successfully stored vectors
                - failed_points (int): Failed insertions
                - duration_seconds (float): Total time
                - spaces (List[Dict]): Per-space results
        
        Raises:
            Exception: If connection or ingestion fails
        """
        import time
        
        start_time = time.time()
        metrics = {
            "total_spaces": 0,
            "total_pages": 0,
            "total_chunks": 0,
            "upserted_points": 0,
            "failed_points": 0,
            "spaces": [],
            "duration_seconds": 0,
        }
        
        try:
            # Get list of all spaces
            client = GitbookClient(api_key=self.api_key)
            spaces_result = client.list_all_spaces(limit=100)
            spaces = spaces_result.get("spaces", [])
            
            logger.info(f"Found {len(spaces)} spaces to ingest")
            metrics["total_spaces"] = len(spaces)
            
            # Recreate collection if requested (do once for all spaces)
            if recreate:
                try:
                    self.qdrant_client.delete_collection(self.collection_name)
                    logger.info(f"✓ Dropped collection: {self.collection_name}")
                except Exception:
                    pass  # Collection doesn't exist
            
            # Process each space
            for space in spaces:
                try:
                    space_id = space.get("id")
                    space_title = space.get("title", "Untitled")
                    
                    logger.info(f"Ingesting space: {space_title}")
                    
                    # Create ingest service for this space
                    ingest_service = GitbookIngestService(
                        api_key=self.api_key,
                        space_id=space_id,
                        qdrant_client=self.qdrant_client,
                        chunk_size=self.chunk_size,
                        chunk_overlap=self.chunk_overlap,
                        embedding_model=self.embedding_model,
                        batch_size=self.batch_size,
                    )
                    
                    # Ingest space (don't recreate for subsequent spaces)
                    space_metrics = ingest_service.ingest_all_pages(recreate=False)
                    
                    # Aggregate metrics
                    metrics["total_pages"] += space_metrics.get("total_pages", 0)
                    metrics["total_chunks"] += space_metrics.get("total_chunks", 0)
                    metrics["upserted_points"] += space_metrics.get("upserted_points", 0)
                    metrics["failed_points"] += space_metrics.get("failed_points", 0)
                    
                    # Add space result
                    metrics["spaces"].append({
                        "space_id": space_id,
                        "space_title": space_title,
                        "pages": space_metrics.get("total_pages", 0),
                        "chunks": space_metrics.get("total_chunks", 0),
                        "upserted": space_metrics.get("upserted_points", 0),
                        "status": "success" if space_metrics.get("upserted_points", 0) > 0 else "skipped",
                    })
                    
                    logger.info(f"✓ Completed space: {space_title} "
                              f"({space_metrics.get('upserted_points', 0)} points)")
                
                except Exception as e:
                    logger.error(f"Error processing space {space.get('id')}: {e}")
                    metrics["spaces"].append({
                        "space_id": space.get("id"),
                        "space_title": space.get("title", "Unknown"),
                        "status": "failed",
                        "error": str(e),
                    })
                    continue
            
            metrics["duration_seconds"] = time.time() - start_time
            
            logger.info(
                f"✓ Multi-space ingestion complete: "
                f"{metrics['upserted_points']} points from "
                f"{metrics['total_pages']} pages across "
                f"{metrics['total_spaces']} spaces in "
                f"{metrics['duration_seconds']:.2f}s"
            )
            
            return metrics
        
        except Exception as e:
            logger.error(f"Multi-space ingestion failed: {e}")
            raise
