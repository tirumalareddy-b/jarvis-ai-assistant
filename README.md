# JARVIS - personal desktop assistant (Windows)

Python + PyQt6 HUD, local AI through Ollama, voice in/out, Chrome/app/system control, English + Telugu and more.

## Install (Windows 10/11, Python 3.11)
1. Install Ollama (ollama.com), then `ollama pull llama3.2:3b` and keep Ollama running.
2. Extract this folder, e.g. `D:\Jarvis`, then **double-click `start_jarvis.bat`**.
   (First run creates `.venv`, installs `requirements.txt` and copies `.env.example` to `.env`.)
3. Open `.env` in Notepad and set at least `USER_NAME`. Never share `.env`: it will hold your secret keys.

Manual way: `python -m venv .venv`, `.\.venv\Scripts\Activate.ps1`, `pip install -r requirements.txt`, `python main.py`.
Tests: `python -m unittest discover -s tests -t . -v` (never touch your real Supabase)

## ElevenLabs voice (Janaki) - needs your own ElevenLabs account
ElevenLabs is a paid cloud service (free credits exist; a Professional Voice Clone needs a plan that includes it).
1. elevenlabs.io > your profile > **API Keys** > create a key, and paste it as `ELEVENLABS_API_KEY=` in `.env`.
2. elevenlabs.io > **Voices** > open *Janaki - Soft, Natural & Romantic* > copy its **Voice ID**, and paste it as
   `ELEVENLABS_VOICE_ID=` (one voice for all languages) or `ELEVENLABS_VOICE_ID_TELUGU=` / `_ENGLISH=` for separate voices.
   The voice ID is not inside the MP3 sample you made; it is only shown in your account.
3. Restart JARVIS, then run `python voice_check.py elevenlabs`: it checks the key and voice and says one English and one
   Telugu sentence (about 100 characters of quota). Or type: `test elevenlabs` / `check voice engine`.

If ElevenLabs fails (wrong key, no credits, no internet) JARVIS tells you the real reason once in the chat and speaks
with the free Microsoft voice instead. Models: Telugu uses `eleven_v3`, English/Hindi/Tamil use `eleven_multilingual_v2`;
change them in `.env` if ElevenLabs' language list says otherwise for your voice.
Voice commands: `use elevenlabs`, `use microsoft voice`, `speak faster`, `make your voice more expressive`,
`make the voice more stable`, `speak telugu`, `speak english`, `clear voice cache`.

## Talking to JARVIS (Stage B)
- Say it naturally: "Hey Jarvis, open YouTube in my college profile". Wake words and "please" are ignored.
- Follow-ups work: "Open YouTube." then "In my personal profile." then "Actually, use my college profile."
  Also: "do that again", "open it in another profile", "actually open GitHub", "search for cats instead".
- If several profiles fit (three college accounts) JARVIS asks which one; answer "the second one", "jayadeep", "personal".
  "my college profile" means YOUR college account when `JARVIS_CHROME_ACCOUNT` (your gmail) and `USER_NAME` (your name) are set in `.env`.
- Hands-free needs "Jarvis" first; JARVIS ignores duplicates, his own voice, background chatter and half-finished sentences.
  If it is unsure what it heard it says "I heard ... say yes". Noisy room? "make the microphone less sensitive".
- Debugging: type `developer mode on` to see what was heard, how it was understood, which tool and arguments ran.

## Backend: Supabase + REST API (V6.1)
```
 HUD / console  -->  Assistant  --> Ollama (local llama3.2:3b)
                         |
                         +--> data/chat_history.jsonl   (local copy, always)
                         +--> Supabase  chat_history, command_log   (cloud copy, background thread)

 Swagger / Postman / any app --> FastAPI (api/server.py) --> Ollama + Supabase
```
- **Supabase** stores every chat message (`chat_history`) and every tool command (`command_log`). Schema: `database/schema.sql`.
  Row Level Security is on, so only JARVIS (with the secret key in `.env`) can read or write. Offline? Rows wait in
  `data/supabase_pending.jsonl` and are sent later; JARVIS never freezes or fails because of the cloud.
- **REST API:** `python main.py --api` (or `start_api.bat`), then open http://127.0.0.1:8000/docs.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Ollama and Supabase status |
| POST | `/chat` | `{"message": "..."}` -> AI reply, saved to Supabase |
| GET | `/history?limit=20` | saved chat messages, newest first |
| GET | `/commands?limit=20` | tool commands that were run |

`/chat` talks to the AI only. It cannot control the PC, so risky tools (shutdown, closing apps) stay in the desktop app
behind a permission prompt. The API listens on 127.0.0.1 only; set `JARVIS_API_KEY` to also require an `X-API-Key` header.

Setup guide with screenshots checklist: **`docs/SUPABASE_SETUP.md`**.

## What is finished and what is not
See `STAGES.md` ("V5 upgrade" section) for the honest list, and `CHANGES.md` for every change.

## Known limitations
- ElevenLabs audio, the microphone, Chrome windows and the HUD look can only be verified on your PC. The automatic tests
  use stand-ins for the cloud services.
- While JARVIS speaks you can interrupt with a typed command, the STOP SPEAKING button or Esc. Interrupting by voice
  is not built yet (the microphone is paused while he talks, so he does not hear himself).
- The local model `llama3.2:3b` is small. `ollama pull qwen2.5:7b` gives smarter answers if your 6 GB GPU copes.
- Spotify, screen understanding, calendar, email reading, reminders and the extra HUD panels are not built yet.
