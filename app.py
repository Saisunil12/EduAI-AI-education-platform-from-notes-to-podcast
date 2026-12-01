import logging
import os
import sys
from datetime import datetime
from typing import Optional
from uuid import uuid4
from urllib.parse import unquote

# Windows redirected consoles may default to a legacy code page.
# Configure both streams before imports or request handlers emit Unicode.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")

from fastapi import FastAPI, UploadFile, File, Form, HTTPException, BackgroundTasks, Request, Body, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from groq import Groq
from dotenv import load_dotenv
from supabase import create_client, Client

from utils import PDFTextError, extract_text_from_pdf, clean_text, save_podcast_metadata, get_podcast_metadata
from podcast_generator import generate_podcast_script, create_audio

# Load environment variables
load_dotenv()
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY not found in environment variables")

# Require GROQ_MODEL env var and remove fallback to decommissioned model
GROQ_MODEL = os.getenv("GROQ_MODEL")
if not GROQ_MODEL:
    raise ValueError(
        "GROQ_MODEL not set. Please set the GROQ_MODEL env var to a supported model. " +
        "See https://console.groq.com/docs/deprecations for options."
    )

# Initialize Groq client
client = Groq(api_key=GROQ_API_KEY)

# Initialize FastAPI app
app = FastAPI(title="Podcast Generator API")

@app.exception_handler(PDFTextError)
async def pdf_text_error_handler(request: Request, error: PDFTextError):
    return JSONResponse(status_code=422, content={"detail": str(error)})

# Setup CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Setup static files and templates
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Create necessary directories
os.makedirs("uploads", exist_ok=True)
os.makedirs("podcasts", exist_ok=True)
os.makedirs("metadata", exist_ok=True)

# Store tasks in memory (in production, use a proper database)
TASKS = {}

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY")
if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
    raise ValueError("Set SUPABASE_URL and SUPABASE_SERVICE_KEY in the backend .env")
if SUPABASE_SERVICE_KEY.startswith("sb_publishable_"):
    raise ValueError("SUPABASE_SERVICE_KEY must be the backend secret key, not the publishable key")
supabase: Client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)

def download_note_file(file_path: str) -> bytes:
    """Read private note objects, including legacy public-URL records."""
    legacy_prefix = f"{SUPABASE_URL.rstrip('/')}/storage/v1/object/public/pdf_files/"
    if file_path.startswith(legacy_prefix):
        file_path = unquote(file_path[len(legacy_prefix):])
    elif file_path.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Note must be stored in this project's pdf_files bucket")
    return supabase.storage.from_("pdf_files").download(file_path)

class PodcastStatus(BaseModel):
    status: str
    message: str
    progress: Optional[float] = None
    audio_url: Optional[str] = None

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    """Serve the main page"""
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}

@app.post("/create-podcast")
async def create_podcast(
    background_tasks: BackgroundTasks,
    pdf_file: UploadFile = File(...),
    model: Optional[str] = Form(None),
    sync: bool = Form(False)
):
    # Use requested model or default from GROQ_MODEL
    model = model or GROQ_MODEL
    """Create a podcast from a PDF file"""
    if not pdf_file.filename.endswith('.pdf'):
        raise HTTPException(status_code=400, detail="File must be a PDF")
    
    task_id = str(uuid4())
    
    try:
        # Save uploaded file
        file_path = f"uploads/{task_id}_{pdf_file.filename}"
        with open(file_path, "wb") as f:
            content = await pdf_file.read()
            f.write(content)
        
        # Initialize task status
        TASKS[task_id] = {
            "status": "processing",
            "message": "Processing PDF...",
            "progress": 0.1
        }
        
        # Process podcast (sync or async)
        if sync:
            await process_podcast_creation(
                task_id,
                file_path,
                model,
                pdf_file.filename
            )
        else:
            background_tasks.add_task(
                process_podcast_creation,
                task_id,
                file_path,
                model,
                pdf_file.filename
            )
        return {"task_id": task_id}
    except Exception as e:
        logger.error(f"Error in create_podcast: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"An error occurred: {str(e)}")

@app.get("/podcast_status/{task_id}")
async def get_podcast_status(task_id: str):
    task = TASKS.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task

@app.get("/get_podcast/{task_id}")
async def get_podcast(task_id: str):
    metadata = get_podcast_metadata(task_id)
    if not metadata or metadata.get("status") != "completed":
        raise HTTPException(status_code=404, detail="Podcast not found or not completed")
    audio_path = metadata.get("output_path")
    if not audio_path or not os.path.exists(audio_path):
        raise HTTPException(status_code=404, detail="Audio file not found")
    return FileResponse(audio_path, media_type="audio/mpeg", filename=os.path.basename(audio_path))

# Legacy endpoints for backward compatibility
@app.get("/podcast/{task_id}/status")
async def legacy_get_podcast_status(task_id: str):
    return await get_podcast_status(task_id)

@app.get("/podcast/{task_id}")
async def legacy_get_podcast(task_id: str):
    return await get_podcast(task_id)

@app.post("/api/generate_podcast_from_note")
async def generate_podcast_from_note(
    background_tasks: BackgroundTasks,
    payload: dict = Body(...)
):
    note_id = payload.get("note_id")
    podcast_title = payload.get("title", "Podcast")
    user_id = payload.get("user_id")
    if not note_id or not user_id:
        raise HTTPException(status_code=400, detail="note_id and user_id are required")

    # 1. Fetch note record from Supabase
    note_resp = supabase.table("notes").select("file_path,title").eq("id", note_id).single().execute()
    if not note_resp.data:
        raise HTTPException(status_code=404, detail="Note not found")
    file_path = note_resp.data["file_path"]
    note_title = note_resp.data["title"]

    # 2. Download PDF from private Supabase Storage
    pdf_bytes = download_note_file(file_path)

    # 3. Generate podcast audio (reuse your logic)
    task_id = str(uuid4())
    pdf_filename = f"{task_id}.pdf"
    audio_filename = f"{task_id}.mp3"
    pdf_local_path = os.path.join("uploads", pdf_filename)
    audio_local_path = os.path.join("podcasts", audio_filename)
    with open(pdf_local_path, "wb") as f:
        f.write(pdf_bytes)

    # Use your existing process_podcast_creation logic, but synchronously
    TASKS[task_id] = {
        "status": "processing",
        "message": "Processing PDF...",
        "progress": 0.1
    }

    try:
        await process_podcast_creation(
            task_id,
            pdf_local_path,
            GROQ_MODEL,
            pdf_filename
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Podcast generation failed: {str(e)}")

    # 4. Upload audio to Supabase Storage (podcasts bucket)
    if TASKS[task_id]["status"] != "completed":
        raise HTTPException(status_code=500, detail=TASKS[task_id]["message"])
    metadata = get_podcast_metadata(task_id)
    if not metadata or not metadata.get("output_path"):
        raise HTTPException(status_code=500, detail="Podcast generation did not produce an audio file")
    actual_audio_path = metadata.get("output_path", audio_local_path)
    with open(actual_audio_path, "rb") as f:
        audio_data = f.read()
    storage_path = f"{user_id}/{os.path.basename(actual_audio_path)}"
    upload_resp = supabase.storage.from_("podcast_audio").upload(
        storage_path, audio_data, file_options={"content-type": "audio/mpeg"}
    )
    if not upload_resp:
        raise HTTPException(status_code=500, detail="Failed to upload podcast audio to Supabase")
    # Keep audio private; the UI obtains an owner-authorized signed URL.

    # 5. Insert podcast record in Supabase
    podcast_insert = supabase.table("podcasts").insert({
        "user_id": user_id,
        "note_id": note_id,
        "title": podcast_title or note_title,
        "description": f"Podcast generated from note {note_title}",
        "file_path": storage_path,
        "duration": None  # You can update this if you have duration info
    }).execute()
    if not podcast_insert.data:
        raise HTTPException(status_code=500, detail="Failed to insert podcast record")

    # 6. Return podcast info
    return {
        "podcast": podcast_insert.data[0],
        "audio_path": storage_path
    }

@app.post("/api/summarize_note")
async def summarize_note(
    note_id: str = Body(...),
    format: str = Body("bullet"),
    length: str = Body("medium")
):
    # 1. Fetch note record from Supabase
    note_resp = supabase.table("notes").select("file_path,title").eq("id", note_id).single().execute()
    if not note_resp.data:
        raise HTTPException(status_code=404, detail="Note not found")
    file_path = note_resp.data["file_path"]

    # 2. Download PDF from Supabase Storage
    pdf_bytes = download_note_file(file_path)

    # 3. Extract text from PDF
    text_content = extract_text_from_pdf(pdf_bytes)
    text_content = clean_text(text_content)

    # 4. Build prompt for Groq LLM
    prompt = f"Summarize the following content in {format} format and {length} length:\n\n{text_content[:32000]}"

    # 5. Call Groq LLM
    summary_response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": "You are a helpful study note summarizer."},
            {"role": "user", "content": prompt}
        ]
    )
    summary = summary_response.choices[0].message.content.strip()
    return {"summary": summary, "original_text": text_content}

@app.post("/api/chat")
async def chat_with_note(
    note_id: str = Body(...),
    question: str = Body(...),
    history: list = Body(default=[])
):
    # 1. Fetch note record from Supabase
    note_resp = supabase.table("notes").select("file_path,title").eq("id", note_id).single().execute()
    if not note_resp.data:
        raise HTTPException(status_code=404, detail="Note not found")
    file_path = note_resp.data["file_path"]
    note_title = note_resp.data["title"]

    # 2. Download PDF from Supabase Storage
    pdf_bytes = download_note_file(file_path)

    # 3. Extract text from PDF
    text_content = extract_text_from_pdf(pdf_bytes)
    text_content = clean_text(text_content)

    # 4. Build prompt for Groq LLM
    system_prompt = f"You are an expert study assistant. Answer questions about the following note: {note_title}. Use the content to answer as accurately as possible. Cite sources if possible."
    user_prompt = f"Note Content:\n{text_content[:32000]}\n\nQuestion: {question}"
    messages = [
        {"role": "system", "content": system_prompt},
    ]
    # Optionally add history
    for msg in history:
        messages.append({"role": msg.get("role", "user"), "content": msg.get("content", "")})
    messages.append({"role": "user", "content": user_prompt})

    # 5. Call Groq LLM
    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=messages
    )
    answer = response.choices[0].message.content.strip()
    # Page-level source retrieval is not implemented yet.
    sources = []
    return {"answer": answer, "sources": sources}

async def process_podcast_creation(
    task_id: str,
    file_path: str,
    model: str,
    original_filename: str
):
    try:
        # 1. Extract text from PDF
        TASKS[task_id].update({
            "message": "Extracting text from PDF",
            "progress": 0.2
        })
        with open(file_path, "rb") as f:
            text_content = extract_text_from_pdf(f.read())
        text_content = clean_text(text_content)
        
        # 2. Generate podcast script using Groq
        TASKS[task_id].update({
            "message": "Generating podcast script",
            "progress": 0.4
        })
        script = generate_podcast_script(client, text_content, model)
        
        # 3. Generate audio (Edge TTS)
        TASKS[task_id].update({
            "message": "Generating audio",
            "progress": 0.8
        })
        audio_path = None
        try:
            audio_path = await create_audio(script, task_id)
        except Exception as e:
            logger.error(f"create_audio failed: {e}", exc_info=True)
            raise
        else:
            # 4. Save metadata only after speech generation succeeds.
            save_podcast_metadata(
                task_id=task_id,
                metadata={
                    "original_filename": original_filename,
                    "output_path": audio_path,
                    "status": "completed"
                }
            )
            TASKS[task_id].update({
                "status": "completed",
                "message": "Podcast created successfully",
                "progress": 1.0,
                "audio_path": audio_path,
                "audio_url": f"/get_podcast/{task_id}"
            })
        
    except Exception as e:
        logger.error(f"Error processing podcast: {str(e)}")
        TASKS[task_id].update({
            "status": "failed",
            "message": f"Error: {str(e)}",
            "progress": 0
        })
    finally:
        # Clean up uploaded file
        if os.path.exists(file_path):
            os.remove(file_path)

if __name__ == "__main__":
    import uvicorn, os
    # Use PORT env var or default to 8000
    port = int(os.getenv("PORT", 8000))
    host = os.getenv("HOST", "127.0.0.1")
    uvicorn.run(app, host=host, port=port)
