import logging
import os
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from queue import SimpleQueue

from sqlalchemy import or_, select, update

from app.db import DB_POOL_MAX_SIZE, _database_url, advisory_lock, engine, session_scope
from app.infraestructure.embeddings import create_embedding_service
from app.models.document import Document
from app.services.ingestion import claim_document, mark_failed, mark_indexed, staged_collection
from app.services.langchain_indexer import (
    PARSER_VERSION,
    LangChainIndexer,
)
from langsmith import traceable

DEFAULT_COLLECTION = os.getenv("VECTOR_COLLECTION", "digemid")
MAX_INDEX_WORKERS = min(max(1, int(os.getenv("INDEX_WORKERS", "4"))), DB_POOL_MAX_SIZE)
logger = logging.getLogger(__name__)


@traceable(name="rag-index-pending-documents")
def index_pending_documents(collection: str = DEFAULT_COLLECTION) -> int:
    with advisory_lock():
        return _index_pending_documents(collection)


def index_uploaded_documents(collection: str) -> int:
    with session_scope() as session:
        ready = session.scalar(
            select(Document.id).where(
                Document.collection == collection,
                Document.queued_from_ui.is_(True),
                Document.publication != "archived",
                or_(
                    Document.status == "pending",
                    (Document.status == "processing")
                    & (Document.lease_until < datetime.now(timezone.utc)),
                ),
            ).limit(1)
        )
    if ready is None:
        return 0
    with advisory_lock():
        return _index_pending_documents(collection, uploads_only=True)


def _index_pending_documents(collection: str, *, uploads_only: bool = False) -> int:
    from app.infraestructure.supabase_storage import get_storage_client

    database_url = _database_url()

    bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "documents")
    shared_db_engine = engine()
    workers = SimpleQueue()
    # Initialize all clients before claiming any document leases.
    for _ in range(MAX_INDEX_WORKERS):
        storage = get_storage_client()
        indexer = LangChainIndexer(database_url, create_embedding_service(), db_engine=shared_db_engine)
        workers.put((storage, indexer))
    indexed = 0

    def index_document(document: Document) -> int:
        def report_progress(stage: str, done: int, total: int) -> None:
            with session_scope() as session:
                session.execute(
                    update(Document).where(
                        Document.id == document.id, Document.lease_owner == document.lease_owner,
                    ).values(index_stage=stage, chunks_done=done, chunks_total=total)
                )

        storage, indexer = workers.get()
        try:
            logger.info("Indexing pending PDF filename=%s", document.filename)
            contents = storage.storage.from_(bucket).download(document.storage_key)
            raw_text = indexer.index_pdf(
                contents,
                document.filename,
                collection if document.publication == "published" else staged_collection(collection),
                document.doc_hash,
                document.source_url,
                **({"report_progress": report_progress} if document.queued_from_ui else {}),
            )
            with session_scope() as session:
                mark_indexed(
                    session,
                    document.id,
                    document.lease_owner,
                    raw_text,
                    PARSER_VERSION,
                )
        except Exception as error:
            logger.exception("Failed to index PDF filename=%s", document.filename)
            with session_scope() as session:
                mark_failed(session, document.id, document.lease_owner, error)
            if uploads_only:
                return 0
            raise
        finally:
            workers.put((storage, indexer))
        return 1

    with ThreadPoolExecutor(max_workers=MAX_INDEX_WORKERS) as executor:
        futures: set[Future[int]] = set()
        exhausted = False

        while futures or not exhausted:
            while not exhausted and len(futures) < MAX_INDEX_WORKERS:
                with session_scope() as session:
                    document = claim_document(session, collection, uploads_only=uploads_only)
                if document is None:
                    exhausted = True
                    break
                futures.add(executor.submit(index_document, document))

            if not futures:
                continue

            completed, _ = wait(futures, return_when=FIRST_COMPLETED)
            futures.difference_update(completed)
            for future in completed:
                indexed += future.result()
    logger.info("Finished indexing collection=%s documents=%d", collection, indexed)
    return indexed


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        force=True,
    )
    indexed = index_pending_documents()
    print(f"Indexed {indexed} document(s) with LangChain.")


if __name__ == "__main__":
    main()
