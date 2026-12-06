# Jarvis v3.1 changes

1. College vs personal profiles: "open abdul college profile" -> the school (non-gmail) account,
   "abdul personal" / "abdul gmail" -> the gmail one. Words: college, university, school, work, study /
   personal, private, home, gmail. A profile literally named "Thirumala personal" still wins as typed.
2. Search inside sites: "open youtube and search mrbeast", "open <profile> and open youtube and search X",
   "search mrbeast on youtube", "search mrbeast in that" (uses the site already open in Chrome).
   If YouTube is the ACTIVE tab of a Chrome window, the search runs in that tab; otherwise a new tab opens.
3. Voice: smooth Microsoft neural voices (default: Jenny, female). Needs internet, falls back to the
   Windows voice (Zira) offline. Commands: voices, speak telugu, speak english, my mother tongue is telugu,
   speak in my mother tongue, male voice, female voice, next voice, use voice 2, speak slower/faster,
   voice pitch higher/lower, test voice, reset voice.

Install the new library:  pip install -r requirements.txt   (adds edge-tts)
Talking to Jarvis in Telugu/Hindi (not just hearing it): set JARVIS_WHISPER_MODEL=small and
JARVIS_VOICE_LANGUAGE= (blank) in .env. For better Telugu answers pull a stronger Ollama model, e.g.
ollama pull gemma3:4b and set JARVIS_OLLAMA_MODEL=gemma3:4b.


## v3.2 (from your test conversation)
- "scds" / "college" typed after "azeez matches more than one profile" now finishes that request.
- "azeez profile of scds", "no scds profile of azeez", "abdul college", "personal college profile" all work;
  the college's domain name (scds, saiuniversity) counts as "college".
- "from my X profile send mail to <address> message hi" opens a Gmail draft inside that profile
  (Jarvis cannot press Send for you). "to personal thirumala profile" uses that profile's real email.
- "munna bhai in you tube" searches YouTube.
- The AI planner can no longer invent actions (no more random YouTube search or Gmail): every argument must
  match something you really said. Chat questions skip the planner, so answers come with one AI call, not two.
- Language: "speak me in teluge", "talk in only telugu"... are understood (spelling mistakes allowed).
  Answers are written in English by the AI and translated to natural Telugu (free Google Translate,
  internet needed); code/links stay as they are. Telugu sentences use the Telugu neural voice,
  English words use the English voice.
- Smoother talking: all sentences are prepared in parallel, voice warms up at start, answers are kept to
  2-4 sentences, and in hands-free mode you only say "Jarvis" once, then keep talking for 10 seconds.
- pip install -r requirements.txt  (adds deep-translator)


## v3.3 (from the "stop the video / speak in telugu" test session)
- Chat is now SAVED: data/chat_history.jsonl on your PC. After a restart JARVIS remembers the last chats
  ("I remember our last N chats"). Commands: history (read saved chats), clear (forget AI memory, keep the
  file), clear history (delete the file). Turn off with JARVIS_PERSIST_CHAT=0.
- "stop the youtube video that is playing now" no longer searches YouTube for "stop". Typos like
  "vedio", "puse" are understood. New tool control_video: pause / play / stop / mute / next / previous.
- "pause the video playing in my personal thirumala profile" finds that profile's Chrome window and
  presses YouTube's key there. It only works on the tab that is in front in that window, and YouTube has one
  play/pause key (if it was already paused it plays).
- Telugu mode: the language stays until you say "speak english" (also after restart). Telugu typed in
  English letters ("nenu ninnu premistunnanu") is turned into Telugu script and then English (Google Input
  Tools + Translate, internet needed) before the AI answers; the answer is translated back to Telugu.
- If Telugu answers stay in English you now see WHY once (e.g. "pip install deep-translator" or no internet).
- Tests no longer overwrite your real voice settings: running them used to leave JARVIS speaking Telugu.


## v3.4 (from the "i didnt said to speak in english" session)
- "say i love you in telugu", "how do you say good morning in hindi", "translate X to tamil", "what is thank you
  in telugu" now TRANSLATE (and the Telugu voice reads it). They no longer switch the language.
- A complaint or question ("i didnt said to speak in english", "why did you speak english") never switches the
  language. A request must start with the action: "speak telugu", "can you speak hindi", "ok for now talk in
  only telugu", "speak in telugu until i say english".
- The "I will stay in Telugu until you say 'speak english'" hint is given ONCE, not on every language reply.
- Translation no longer dies when Google says TooManyRequests: it now tries Microsoft Edge's free translator
  first, then Google, then MyMemory, and skips a service that is rate-limited for two minutes.
- Short replies like "ok", "yes", "i didnt say that" go straight to chat (one AI call, no tool guessing).
- Telugu/Hindi/Tamil... text is always read by the matching neural voice, even in English mode.


## v3.5
- "speak telugu" now just answers with the Telugu sentence. The "I will stay in Telugu until you say..." line
  is removed completely.
- Instead the AI itself is taught the rule: every message to the AI carries a standing LANGUAGE RULE ("the user
  chose Telugu and wants you to keep using it until they ask for another language"). It disappears when you say
  "speak english". The choice is saved, so it also survives a restart.


## v4.0 - Iron Man upgrade, PHASE 1 (HUD, reactor, dashboard)
New files: interfaces/reactor_widget.py, waveform_widget.py, system_panel.py, dashboard.py, hud_state.py,
services/net_status.py. Changed: interfaces/desktop_ui.py (now uses the dashboard), services/voice_service.py
(Listener.record reports the real microphone level). Nothing was removed; every old command still works.

- Reactor: rotating rings, radar sweep, orbiting particles, arc-reactor core, ripples that follow audio.
  Seven states with their own look: idle (cyan), listening (green), thinking (orange, fast radar),
  speaking (purple), error (red, shaking), confirm (amber, slow pulse), offline (dim grey).
  The colour fades smoothly from one state to the next.
- Dashboard: top bar (date, live clock, overall system status, operator name), AI STATUS (AI core,
  microphone, voice recognition, AI model, active task, internet), reactor + waveform + conversation,
  SYSTEM (CPU, RAM, disk, battery) + activity log, command bar (SEND, VOICE, HANDS-FREE, SPEAK,
  STOP SPEAKING).
- Waveform: your REAL microphone level while you talk. While JARVIS speaks it shows a speech animation
  (Windows' media player gives us no audio samples; a measured waveform comes with the Phase 3 voice work).
- STOP SPEAKING button and the Esc key cut JARVIS off. Esc leaves fullscreen when he is not talking.
- Internet status is a real check every 10 seconds (no data sent, no key).
- Not in Phase 1 on purpose, because no real data exists yet: weather (Phase 6), GPU/network speed/temperature
  (Phase 2), reminders and notifications (Phase 5). They will appear when they work, not before.
- Tests: tests/test_hud_logic.py, test_ui_smoke.py (runs the UI code against a fake PyQt6),
  test_ui_wiring.py (checks names and button connections). They cannot judge how it looks.


## v4.1 - Priority 1: Telugu (and every other language) is now spoken with the right voice
**The bug.** `Speaker._speak_neural()` chose a voice from the SAVED language (`english`, or the mother tongue),
not from the text. When the AI wrote Telugu while the saved language was still English, the Telugu sentence
went to `en-US-JennyNeural`: Telugu text on screen, English voice (or garbage) in the speakers.
Reproduced on the untouched v4 code before the fix: Telugu, Hindi and Tamil all asked for `en-US-JennyNeural`.

**The fix** (services/voice_prefs.py `plan_segments`, services/voice_service.py `Speaker`):
- Every sentence is classified from its letters: Telugu -> te-IN, Hindi -> hi-IN, Tamil -> ta-IN, Kannada,
  Malayalam, Marathi (if chosen), Bengali, Gujarati, Urdu/Arabic, Japanese; Latin letters -> the selected
  English voice (Spanish/French/German only if chosen and the sentence really is that language).
  The saved language can no longer override the script.
- Mixed text keeps its word order: an English sentence is read by the English voice, a Telugu sentence by the
  Telugu voice; a short English word inside a Telugu sentence ("నేను Chrome తెరిచాను") stays in the Telugu voice.
- If Microsoft's voice fails (no internet, edge-tts not installed, no audio, timeout) the reason is logged and shown in
  the chat as "Voice problem: ...". An installed offline Windows voice of the SAME language is used if one exists
  (checked by language code, not by name); otherwise that text is not read aloud. It is never read in an English voice.
  English text still falls back to the offline Windows voice (Zira).
- VOICE TEST button (bottom bar) shows one small button per supported language. Each says that language's test
  sentence and then reports which voice read it. Command line: `python voice_check.py telugu` or `all`.

**Tests.** tests/test_voice_languages.py (41 tests): Telugu/Hindi/Tamil/English selection, mixed text, missing edge-tts,
no internet, fallback rules, voice-test buttons. They use a recorder in place of Microsoft's service. Live Microsoft
audio can only be checked on your Windows PC with `python voice_check.py all`.


## v5.0 - Stage A: ElevenLabs voice engine (spec section 1)
Backup of the previous version: backups/Jarvis_FULL_v4_1_priority1_BEFORE_elevenlabs.zip.
New: services/elevenlabs_service.py, tests/test_elevenlabs.py, README.md, start_jarvis.bat.
Changed: config/settings.py (ELEVENLABS_*), core/logger.py (secrets are removed from every log line),
services/voice_service.py (Speaker: ElevenLabs first, Microsoft fallback, no overlapping audio, pause between
sentences), services/voice_prefs.py (engine, expressiveness, stability), core/voice_commands.py (new commands),
interfaces/desktop_ui.py (typing a command stops speech; clean shutdown), voice_check.py, .env.example, .gitignore.
No new Python packages (ElevenLabs is called with the standard library).
New voice commands: use elevenlabs / use microsoft voice / use automatic voice engine, make your voice more
expressive / less expressive, make the voice more stable / less stable, check voice engine, test elevenlabs,
clear voice cache. "speak faster/slower" changes the ElevenLabs speed too.


## v5.1 - Stage B: command understanding, voice recognition, conversation context
Backup of the previous version: backups/Jarvis_FULL_v5_0_stageA_elevenlabs.zip
NEW: core/utterance.py, core/browser_intent.py, core/context.py, services/vocabulary.py,
     tests/test_stage_b.py, tests/test_stage_b_voice.py
CHANGED: core/quick_router.py (browser rule first, shared cleaner), core/assistant.py (context, developer mode),
     core/command_router.py (ambiguity options), tools/browser_tools.py (AmbiguousProfile, pick_among, owner account),
     services/voice_service.py (detector, CommandGate, wake words, transcribe confidence/vocabulary),
     interfaces/desktop_ui.py (VoiceWorker: duplicate/echo gate, incomplete speech, confirm uncertain),
     core/voice_commands.py (microphone sensitivity), config/settings.py, services/voice_prefs.py, .env.example,
     tests/test_quick_router.py (one expectation updated: "open chrome and search for python" now runs directly)
New commands: developer mode on/off, show context, make the microphone more/less sensitive, microphone sensitivity 1.5


## v6.1 - Backend: Supabase storage + FastAPI
NEW: services/supabase_service.py (stdlib HTTP, background thread, offline queue, secrets removed before upload),
     api/server.py (GET /health, POST /chat, GET /history, GET /commands, optional X-API-Key),
     database/schema.sql (chat_history, command_log, RLS on), docs/SUPABASE_SETUP.md, start_api.bat,
     tests/test_supabase_service.py, tests/test_api.py, tests/fake_supabase.py (fake Supabase server for the tests)
CHANGED: core/assistant.py (copies each chat and tool command to Supabase; `status` shows Supabase),
     config/settings.py (SUPABASE_*, API_*), core/logger.py (Supabase key hidden in logs), main.py (--api),
     requirements.txt (fastapi, uvicorn, httpx), .env.example, .gitignore, README.md, tests/__init__.py (tests never use real Supabase)
Nothing else changed: voice, HUD and tools are untouched. Without SUPABASE_URL / SUPABASE_KEY JARVIS behaves exactly like V6.
