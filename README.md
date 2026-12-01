# EduAI - Interactive Learning Platform

EduAI combines a React/TypeScript frontend, a FastAPI backend, Groq AI, and Supabase authentication, database records, and private storage.

## Features

- Upload PDF notes, ask questions, and generate summaries.
- Read scanned PDFs using local OCR and inspect the extracted text.
- Generate Host/Guest podcasts using Edge TTS with a gTTS fallback.
- Store notes and audio in private buckets with owner-based policies.
- Play and download saved podcasts through expiring signed URLs.

The picker also accepts TXT and DOCX, but backend extraction currently supports PDFs. Use PDFs for AI and podcasts. OCR can misread names, numbers, tables, or unsupported scripts; verify important details against the source.

## Prerequisites

- Python 3.11 (tested with 3.11.9).
- Node.js and npm (tested with Node.js 22).
- A Supabase project and Groq API key.
- Internet access for Supabase, Groq, and speech services.
- FFmpeg on PATH. Check with `ffmpeg -version`. The backend also recognizes `ffmpeg_temp/ffmpeg-master-latest-win64-gpl/bin/ffmpeg.exe`.

OCR models are included in the Python OCR package; no separate Tesseract installation is needed.

## Setup on Windows / PowerShell

### 1. Clone and install

```powershell
git clone https://github.com/SpMonish84/EduAI.git
cd EduAI
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
cd ui
npm ci
cd ..
```

On macOS/Linux, use `venv/bin/python` instead of `.\venv\Scripts\python.exe`.

### 2. Configure environment files

For a new checkout, copy the templates. Do not overwrite existing configured files.

```powershell
Copy-Item .env.example .env
Copy-Item ui/.env.example ui/.env.local
```

Backend `.env`:

```dotenv
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-120b
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=sb_publishable_your_public_key
SUPABASE_SERVICE_KEY=sb_secret_your_backend_key
HOST=127.0.0.1
PORT=8000
```

Frontend `ui/.env.local`:

```dotenv
VITE_SUPABASE_URL=https://your-project.supabase.co
VITE_SUPABASE_ANON_KEY=sb_publishable_your_public_key
```

Put each setting on its own line and use the same Supabase project in both files. Keep the secret key exclusively in the backend. Legacy anon/service-role keys are also supported. Never put a secret key in a variable beginning with `VITE_`: these values are included in browser code.

The Groq model must be available to your account. Restart the servers after changing environment variables.

### 3. Set up Supabase tables and private storage

In your project's SQL Editor, run the complete files in order:

1. [Notes setup](ui/supabase/migrations/202612010001_notes_uploads.sql): creates `public.notes`, the private `pdf_files` bucket, and owner-based database/storage policies.
2. [Podcast setup](ui/supabase/migrations/202612010002_podcasts.sql): creates `public.podcasts`, the private `podcast_audio` bucket, and owner-based database/storage policies.

Wait for **Success. No rows returned.** Both migrations are required for the full app. They create missing resources and recreate their named policies; they do not repair unrelated existing schemas or authentication triggers.

The optional Supabase CLI config contains a placeholder project ID. Set it for your own CLI workflow; the running app reads its project URL from environment files.

### 4. Configure email confirmation

In Supabase Auth, use `http://127.0.0.1:8080` as the local Site URL and allow `http://127.0.0.1:8080/**` as a redirect URL. Configure localhost separately if you use that origin too.

The Confirm signup email template should use:

```html
<a href="{{ .ConfirmationURL }}">Confirm your email</a>
```

After signup, follow the link in the latest confirmation email before logging in. The app can resend confirmation emails.

### 5. Start both servers

From the project root, start the backend:

```powershell
.\venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

In a second terminal:

```powershell
cd ui
npm run dev
```

Open **http://127.0.0.1:8080**. Keep both terminals running. After closing them or restarting your computer, run both commands again. Do not use an old network IP address. Vite uses port 8080 and proxies `/api` to port 8000; it fails if 8080 is occupied instead of silently selecting another port.

- Backend health: http://127.0.0.1:8000/health
- API documentation: http://127.0.0.1:8000/docs

Alternatively, `.\venv\Scripts\python.exe app.py` reads `HOST` and `PORT` from `.env`. Keep the backend port aligned with the Vite proxy.

## Using the app

1. Sign up, confirm your email, and log in.
2. Upload a PDF from the dashboard.
3. Select it in Ask AI or Summarize. Scanned PDFs take longer on the first request while OCR reads the pages. The Original Text tab displays the actual extracted text.
4. Select the note in Podcast and generate audio. Longer scripts can take several minutes. Previously saved podcasts load when their note is selected again.

The backend handles Unicode output on Windows and stores metadata as UTF-8. Speech failures are reported as failures instead of producing silent fallback audio.

## Verification

```powershell
.\venv\Scripts\python.exe -m pip check
Invoke-RestMethod http://127.0.0.1:8000/health
cd ui
npm run build
```

`test_api.py` is a legacy manual example with a separate port, model, and PDF filename; update these before using it. Optional PDF fixture scripts `create_test_pdf.py` and `quick_pdf.py` require `pip install reportlab`.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Site cannot be reached | Start both servers and open `http://127.0.0.1:8080`. |
| Blank frontend | Put both `VITE_SUPABASE_*` settings on separate lines and restart Vite. |
| Invalid API key | Install updated requirements and check publishable/secret key placement. |
| Email not confirmed or verification type missing | Check `ConfirmationURL` in the email template, resend, and use the newest link. |
| Database error saving new user | Check Supabase Auth/Postgres logs for the underlying trigger, constraint, or permission error. |
| Bucket or table missing | Run both migrations in the project configured in the environment files. |
| Row-level security error | Confirm login and that the migration's owner policies were applied. |
| Unreadable PDF | Install OCR dependencies and try a clearer scan or searchable PDF. |
| Speech failure | Check backend logs and connectivity to speech services, then retry. |

## Credentials and deployment

Real environment files, credential files, virtual environments, dependencies, logs, uploads, generated audio/metadata, and temporary document inspections are excluded by `.gitignore`. Only placeholder environment templates belong in Git. Ignore rules do not remove previously committed files or erase history; rotate any secret previously exposed.

This app is intended for local development. The backend uses a privileged Supabase key and does not yet validate user access tokens or enforce note ownership on AI endpoints. Keep it bound to loopback. Add backend authentication/authorization before deploying or exposing it to other machines. Vite's development proxy is not a production deployment configuration.

## Developed by

- Mohit R - R22EK044
- SP Monish - R22EK049
- Sai Sunil G - R22EA052
- Sai Akhil V - R22EA051
