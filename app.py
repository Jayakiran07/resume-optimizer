from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from fastapi.responses import FileResponse
import shutil
import logging
from uuid import uuid4
from pathlib import Path

from models.pdf_converter import pdf_to_markdown, save_markdown_to_file, markdown_to_pdf
from models.llm import generate_optimized_resume

from fastapi.middleware.cors import CORSMiddleware
from starlette.background import BackgroundTask


app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"

UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

MAX_UPLOAD_SIZE = 10 * 1024 * 1024

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@app.post("/upload/")
async def upload_and_download_resume(
    file: UploadFile = File(...), 
    job_description: str = Form(...)
):
    if not job_description.strip():
        raise HTTPException(status_code=422, detail="Job description cannot be empty.")

    filename = file.filename or "resume.pdf"
    if Path(filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=415, detail="Only PDF resumes are supported.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(content) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=413, detail="The uploaded PDF exceeds the 10 MB limit.")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid PDF.")

    request_id = uuid4().hex
    request_dir = UPLOAD_DIR / request_id
    request_dir.mkdir()
    file_location = request_dir / "resume.pdf"
    markdown_file = request_dir / "optimized_resume.md"
    pdf_file = OUTPUT_DIR / f"optimized_resume_{request_id}.pdf"

    try:
        with file_location.open("wb") as buffer:
            buffer.write(content)

        logger.info("Resume uploaded for processing: %s", request_id)

        md_content = pdf_to_markdown(file_location)
        if not md_content.strip():
            raise ValueError("The PDF does not contain extractable text.")

        optimized_markdown = generate_optimized_resume(md_content, job_description)
        if not optimized_markdown.strip():
            raise RuntimeError("Resume optimization returned no content.")

        save_markdown_to_file(optimized_markdown, markdown_file)
        markdown_to_pdf(markdown_file, pdf_file)

        return FileResponse(
            path=str(pdf_file),
            filename="Optimized_Resume.pdf",
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=Optimized_Resume.pdf"},
            background=BackgroundTask(_cleanup_files, request_dir, pdf_file),
        )
    except HTTPException:
        raise
    except Exception as e:
        _cleanup_files(request_dir, pdf_file)
        logger.exception("Resume processing failed: %s", request_id)
        raise HTTPException(status_code=500, detail="File processing failed. Please try again.") from e
    finally:
        await file.close()


def _cleanup_files(request_dir: Path, pdf_file: Path) -> None:
    """Remove request-specific artifacts after the response has been sent."""
    shutil.rmtree(request_dir, ignore_errors=True)
    pdf_file.unlink(missing_ok=True)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
