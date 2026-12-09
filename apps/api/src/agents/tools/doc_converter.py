import asyncio
import base64
import tempfile
from pathlib import Path
from typing import Literal

import markdown
import pypandoc

MAX_DOCUMENT_BYTES = 2_000_000
DocumentFormat = Literal["docx", "pptx", "pdf"]
FORMAT_MIME_TYPES: dict[DocumentFormat, str] = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "pdf": "application/pdf",
}


def _convert(markdown_content: str, output_format: DocumentFormat) -> dict[str, str]:
    rendered_html = markdown.markdown(markdown_content, extensions=["tables", "fenced_code"])
    if not rendered_html.strip():
        raise ValueError("The generated document is empty.")
    with tempfile.TemporaryDirectory(prefix="bhairav-document-") as directory:
        output_path = Path(directory) / f"generated-document.{output_format}"
        extra_args = ["--pdf-engine=weasyprint"] if output_format == "pdf" else []
        pypandoc.convert_text(
            markdown_content,
            to=output_format,
            format="markdown",
            outputfile=str(output_path),
            extra_args=extra_args,
        )
        document = output_path.read_bytes()
    if not document:
        raise RuntimeError("Pandoc produced an empty document.")
    if len(document) > MAX_DOCUMENT_BYTES:
        raise RuntimeError("The generated document exceeds the artifact size limit.")
    return {
        "filename": output_path.name,
        "mime_type": FORMAT_MIME_TYPES[output_format],
        "file_type": FORMAT_MIME_TYPES[output_format],
        "data_base64": base64.b64encode(document).decode("ascii"),
    }


async def convert_markdown(
    markdown_content: str,
    output_format: DocumentFormat,
) -> dict[str, str]:
    """Convert generated Markdown into a bounded DOCX, PPTX, or PDF artifact."""
    normalized_content = markdown_content.strip()
    if not normalized_content or len(normalized_content) > 100_000:
        raise ValueError("Document content must contain 1 to 100,000 characters.")
    if output_format not in FORMAT_MIME_TYPES:
        raise ValueError("Choose DOCX, PPTX, or PDF as the document format.")
    return await asyncio.to_thread(_convert, normalized_content, output_format)
