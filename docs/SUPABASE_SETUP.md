# Supabase + API setup, step by step (about 20 minutes)

Menu names in the Supabase dashboard change now and then. If a button is not exactly where this says, look for the
same word in the left sidebar.

## Part A. Create the Supabase project
1. Go to **supabase.com**, click **Start your project**, sign in with GitHub.
2. Click **New project** and fill in:
   - **Name:** `jarvis-ai`
   - **Database password:** click *Generate*, then save it in a notes app (you rarely need it, but you cannot see it again).
   - **Region:** the one closest to you (for India, *Mumbai / ap-south-1* if listed).
   - **Plan:** Free.
3. Click **Create new project** and wait 1 to 2 minutes until the dashboard opens.

## Part B. Create the two tables
4. Left sidebar: **SQL Editor** > **New query**.
5. In VS Code open `database/schema.sql`, select everything (Ctrl+A), copy (Ctrl+C).
6. Paste into the SQL Editor and click **Run**. You should see *Success. No rows returned*.
7. Left sidebar: **Table Editor**. You should now see **chat_history** and **command_log** (both empty).
   If they are missing, press F5 on the page.

## Part C. Get the URL and the secret key
8. Click the gear **Project Settings** (bottom of the left sidebar) > **API Keys**.
9. **Secret key:** in the *Secret keys* section copy the key named `default` (starts with `sb_secret_`).
   Click the eye / copy icon to reveal it. If your dashboard only shows the older *Legacy API Keys* tab, copy
   the **service_role** key from there instead. JARVIS accepts both.
   Do NOT use the *publishable* (or *anon*) key: the tables are locked, so it would be refused.
10. **Project URL:** it looks like `https://abcdefghijkl.supabase.co`. It is shown under Project Settings >
    **Data API** (or the green **Connect** button at the top).
11. Open `.env` in VS Code (not `.env.example`) and fill in:
    ```
    SUPABASE_URL=https://abcdefghijkl.supabase.co
    SUPABASE_KEY=sb_secret_xxxxxxxxxxxxxxxxxxxx
    ```
    No quotes and no spaces. Save the file.
    The secret key is a password. `.env` is in `.gitignore`: never paste the key in chat, README or a screenshot.

## Part D. Install and test the desktop app
12. In the VS Code terminal (with `(.venv)` active):
    ```
    pip install -r requirements.txt
    python main.py
    ```
13. In JARVIS type `status`. The last line should say **Supabase: connected, chats are backed up**.
14. Chat a little: `what is a stack in programming?` then `open notepad` (this creates a command_log row).
15. Back in Supabase: **Table Editor** > **chat_history** (press refresh). Your messages are there, with
    `role` = user / assistant. **command_log** shows the `open_app` command.

If JARVIS is offline or Supabase is wrong, JARVIS still works. Rows wait in `data/supabase_pending.jsonl` and are
sent automatically later.

## Part E. Test the API (this is your "API testing screenshot")
16. Make sure Ollama is running, then in the terminal:
    ```
    python main.py --api
    ```
    (or double-click `start_api.bat`). Leave this window open.
17. Open **http://127.0.0.1:8000/docs** in your browser. This is Swagger UI, a built-in API tester.
18. Test each endpoint: click it, **Try it out**, **Execute**.
    | Endpoint | What to enter | Good result |
    |---|---|---|
    | `GET /health` | nothing | `"status": "ok"`, supabase `"reachable": true` |
    | `POST /chat` | `{"message": "Explain quicksort in two sentences."}` | code 200 with a `reply` |
    | `GET /history` | `limit` = 10 | `"source": "supabase"` with your messages |
    | `GET /commands` | `limit` = 10 | the tool commands that were saved |
19. **Take the screenshot:** `POST /chat` expanded, showing the request body and the **200** response.
    A second screenshot of `GET /history` is a nice extra.

Postman works too: `POST http://127.0.0.1:8000/chat`, Body > raw > JSON.
PowerShell alternative:
```
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/chat -ContentType "application/json" -Body '{"message":"hello"}'
```

## Part F. Screenshot of the database schema (Supabase)
20. Left sidebar: **Database** > **Schema Visualizer** (some versions: *Database > Tables* then the diagram view).
    Choose schema **public**. You should see the boxes `chat_history` and `command_log` with their columns.
    Screenshot that. Also screenshot **Table Editor** with a few rows as proof the data is real.

## Part G. Push to GitHub safely
```
git init
git add .
git status
```
Read the `git status` list: **`.env`, `.venv`, `logs` and `data/chat_history.jsonl` must NOT appear.**
Then:
```
git commit -m "Jarvis V6.1 - Supabase backend and FastAPI"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/jarvis-ai-assistant.git
git push -u origin main
```
If you ever pushed `.env` by mistake: delete the key in Supabase (Project Settings > API Keys) and create a new one.

## Troubleshooting
| Message | Fix |
|---|---|
| `Supabase rejected the key (HTTP 401)` | You pasted the publishable/anon key, or a typo. Copy the **secret** key again. |
| `Supabase table not found` | Run `database/schema.sql` (Part B). Wait a few seconds and retry. |
| `Cannot reach Supabase` | Check the internet and that `SUPABASE_URL` starts with `https://` and has no trailing spaces. |
| `status` shows no Supabase line | `SUPABASE_URL` or `SUPABASE_KEY` is empty, or `JARVIS_SUPABASE=0`. Restart JARVIS after editing `.env`. |
| `/chat` returns 503 | Ollama is not running: start the Ollama app, then `ollama pull llama3.2:3b`. |
| Port 8000 already in use | Set `JARVIS_API_PORT=8001` in `.env`. |

## Good to know
- Saying `clear history` / `delete history` in JARVIS deletes only the local file. Rows already in Supabase stay;
  delete them in Table Editor (select rows > Delete) if you want them gone.
- Chat text is copied to your own Supabase project. Words that look like API keys are removed first, but do not
  dictate passwords to JARVIS.
