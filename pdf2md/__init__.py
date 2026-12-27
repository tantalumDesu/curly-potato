"""pdf2md: convert PDFs to Markdown, with table and footnote handling."""

from .convert import Options, convert_pdf

__all__ = ["Options", "convert_pdf"]
__version__ = "0.1.0"
