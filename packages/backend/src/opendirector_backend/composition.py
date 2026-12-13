"""Explicit domain composition shared by the local runtime and repository tests."""
from opendirector_contracts.catalog import builtin_storage_definitions
from .modules.assets.storage import storage_adapters as asset_adapters
from .modules.canvas.storage import storage_adapters as canvas_adapters, subject_dependencies, validate_subject
from .modules.jobs.storage import adapters as job_adapters
from .modules.media.storage import DocumentStorageRegistry, media_edit_adapter
from .modules.projects.records import StorageRegistry, RecordAdapter
from .modules.timeline.storage import document_adapters
from .modules.motion.service import document_adapter as motion_document_adapter


def create_storage_registry(nodes, *, extra_documents=None, extra_definitions=(), extra_adapters=None):
    documents = DocumentStorageRegistry({
        'media_edit': media_edit_adapter(),
        'subject': RecordAdapter(subject_dependencies, validate_subject),
        **document_adapters(),
        'motion': motion_document_adapter(nodes.catalog),
        **(extra_documents or {}),
    })
    return StorageRegistry(nodes.catalog, [*builtin_storage_definitions(), *extra_definitions], {
        **canvas_adapters(nodes), **asset_adapters(), **job_adapters(documents),
        'editorDocuments': documents.records(),
        'documentVersions': documents.records(historical=True),
        **(extra_adapters or {}),
    })
