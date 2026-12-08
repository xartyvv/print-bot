from __future__ import annotations

import asyncio
import hashlib
import logging
import shutil
from pathlib import Path
from uuid import uuid4

from pypdf import PdfReader

logger = logging.getLogger(__name__)

SUPPORTED_PRINT_EXTENSIONS = {".pdf", ".doc", ".docx"}
WORD_EXTENSIONS = {".doc", ".docx"}


class FileProcessingError(Exception):
    pass


def is_supported_print_file(filename: str | None) -> bool:
    if not filename:
        return False
    return Path(filename).suffix.lower() in SUPPORTED_PRINT_EXTENSIONS


def compute_file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def count_pdf_pages(pdf_path: Path) -> int:
    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise FileProcessingError("PDF защищён паролем. Снимите пароль и отправьте снова.") from exc
        pages = len(reader.pages)
        if pages <= 0:
            raise FileProcessingError("В PDF-файле не найдено страниц.")
        return pages
    except FileProcessingError:
        raise
    except Exception as exc:
        raise FileProcessingError("Не удалось прочитать PDF-файл. Проверьте, что файл не повреждён.") from exc


async def convert_word_to_pdf(input_path: Path, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise FileProcessingError(
            "Конвертация Word временно недоступна на сервере. Пожалуйста, отправьте файл в формате PDF."
        )

    proc = await asyncio.create_subprocess_exec(
        soffice,
        "--headless",
        "--nologo",
        "--nofirststartwizard",
        "--convert-to",
        "pdf",
        "--outdir",
        str(output_dir),
        str(input_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=60)
    except asyncio.TimeoutError as exc:
        proc.kill()
        raise FileProcessingError("Превышено время конвертации Word в PDF. Попробуйте отправить PDF.") from exc

    if proc.returncode != 0:
        logger.warning("LibreOffice conversion failed with code %s: %s", proc.returncode, stderr.decode(errors="ignore")[:200])
        raise FileProcessingError("Не удалось конвертировать Word в PDF. Попробуйте сохранить файл как PDF вручную.")

    expected_pdf = output_dir / f"{input_path.stem}.pdf"
    if not expected_pdf.exists():
        raise FileProcessingError("Конвертированный PDF-файл не был создан.")
    return expected_pdf


async def prepare_print_pdf(
    downloaded_path: Path,
    original_filename: str,
    files_dir: Path,
    tmp_dir: Path,
) -> tuple[Path, int, str]:
    """
    Validates, converts (if Word), counts pages, computes SHA-256 of the original file,
    and moves the resulting PDF into files_dir.
    Returns (final_pdf_path, pages_count, file_sha256).
    """
    files_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    file_hash = await asyncio.to_thread(compute_file_sha256, downloaded_path)
    ext = Path(original_filename).suffix.lower()

    if ext in WORD_EXTENSIONS:
        work_dir = tmp_dir / f"conv_{uuid4().hex}"
        work_dir.mkdir(parents=True, exist_ok=True)
        try:
            converted_pdf = await convert_word_to_pdf(downloaded_path, work_dir)
            pages = await asyncio.to_thread(count_pdf_pages, converted_pdf)
            final_pdf = files_dir / f"{uuid4().hex}.pdf"
            shutil.move(str(converted_pdf), str(final_pdf))
            return final_pdf, pages, file_hash
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
            safe_delete_file(downloaded_path)
    elif ext == ".pdf":
        pages = await asyncio.to_thread(count_pdf_pages, downloaded_path)
        final_pdf = files_dir / f"{uuid4().hex}.pdf"
        shutil.move(str(downloaded_path), str(final_pdf))
        return final_pdf, pages, file_hash
    else:
        safe_delete_file(downloaded_path)
        raise FileProcessingError("Поддерживаются только файлы PDF, DOC и DOCX.")


def safe_delete_file(path: Path | str | None) -> bool:
    if not path:
        return False
    p = Path(path)
    try:
        if p.exists() and p.is_file():
            p.unlink()
            return True
    except OSError:
        logger.warning("Failed to delete file %s", p.name)
    return False
