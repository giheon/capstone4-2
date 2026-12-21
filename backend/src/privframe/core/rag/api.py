"""RAG interface: original evidence, searchable/readable scope and stable evidence IDs.

Empty search results differ from RetrievalError. A reading page with citable=False
may inform case history but must not enter the analyst's citation ledger.
"""
from privframe.core.rag.casetext import squeeze as squeeze
from privframe.core.rag.chunking import parse_evidence_id as parse_evidence_id
from privframe.core.rag.knowledge import KIND_LABEL as KIND_LABEL
from privframe.core.rag.knowledge import Seed as Seed
from privframe.core.rag.knowledge import distribution as distribution
from privframe.core.rag.knowledge import evidence_id as evidence_id
from privframe.core.rag.knowledge import format_hits as format_hits
from privframe.core.rag.knowledge import format_page as format_page
from privframe.core.rag.knowledge import load_seed as load_seed
from privframe.core.rag.knowledge import make_evidence as make_evidence
from privframe.core.rag.retrieval import OFF as OFF
from privframe.core.rag.retrieval import Evidence as Evidence
from privframe.core.rag.retrieval import RetrievalError as RetrievalError
from privframe.core.rag.retrieval import get_document as get_document
