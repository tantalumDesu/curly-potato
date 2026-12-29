"""pdf2md: convert PDFs to Markdown, with table and footnote handling."""

from importlib.metadata import PackageNotFoundError, version

from .convert import Options, convert_pdf

__all__ = ["Options", "convert_pdf"]

try:
    __version__ = version("pdf2md")
except PackageNotFoundError:  # running from a source tree without installing
    __version__ = "0.2.1"
