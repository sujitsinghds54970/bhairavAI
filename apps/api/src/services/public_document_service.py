import asyncio
import tempfile
from pathlib import Path


class PublicDocumentService:
    async def extract_text(self, filename: str, content: bytes) -> str:
        extension = Path(filename).suffix.casefold()
        if extension == ".txt":
            return content.decode("utf-8")
        if extension not in {".pdf", ".docx"}:
            raise ValueError("Only PDF, DOCX, and TXT documents are supported.")
        with tempfile.TemporaryDirectory(prefix="bhairav-public-document-") as directory:
            path = Path(directory) / f"upload{extension}"
            path.write_bytes(content)
            return await asyncio.to_thread(_extract_document_markdown, path)


def _extract_document_markdown(path: Path) -> str:
    from longparser import PipelineOrchestrator, ProcessingConfig

    orchestrator = PipelineOrchestrator(ProcessingConfig())
    result = orchestrator.process_file(path)
    return orchestrator.extractor.to_markdown(result.document)
