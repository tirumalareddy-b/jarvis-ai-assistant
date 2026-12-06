# JARVIS progress
- [x] Stage 1: Project setup and foundation (tested)
- [~] Stage 2: Ollama brain  (code delivered, waiting for your test)
- [~] Stage 3: Task planner + permission layer (code delivered, waiting for your test)
- [~] Stage 5 (part): apps, system stats, screenshots, files, Downloads organizer
- [~] Stage 6 (part): open websites, Google and YouTube search
- [~] Stage 4: Voice (offline Whisper listening + Windows voice speaking, wake word "Jarvis"; waiting for your test)
- [ ] Stage 6: news, weather, currency, price tracking, media control
- [~] Stage 5: volume, brightness, media keys, any-app launcher, restart/sleep (code delivered, waiting for your test)
- [ ] Stage 5: clipboard manager, Wi-Fi/Bluetooth toggles
- [ ] Stage 7: WhatsApp
- [~] Stage 8: Gmail sending + drafts + contacts (reading/summarising inbox still to do)
- [ ] Stage 9: Reminders, routines, trackers
- [ ] Stage 10: Memory
- [ ] Stage 11: Programming, document, study assistant
- [~] Stage 12: PyQt6 HUD interface (v4.0 Phase 1: reactor + dashboard delivered, waiting for your test)
- [ ] Stage 13: Security, testing, packaging
- [ ] Stage 14: Proactive suggestions

# Iron Man upgrade plan (see CHANGES.md)
- [~] Phase 1: HUD, reactor animation, dashboard (delivered, needs your visual check)
- [ ] Phase 2: real-time system monitoring (GPU, network speed, processes, uptime, temperature)
- [ ] Phase 3: voice (interrupt while speaking, measured waveform, follow-up questions)
- [ ] Phase 4: memory (categories, search, edit, delete, summaries)
- [ ] Phase 5: reminders, alarms, routines, tasks
- [ ] Phase 6: weather, news, Gmail reading, WhatsApp
- [ ] Phase 7: developer and study mode
- [ ] Phase 8: security review, packaging


# V5 upgrade (ElevenLabs / "ULTIMATE" specification) - honest status
Legend: [x] implemented AND tested here, [~] partly done, [ ] not started. Live cloud audio can only be checked on your PC.
- [~] 1  Voice engine: ElevenLabs main voice + Microsoft fallback, separate English/Telugu voice IDs, per-language models,
         speed/stability/expressiveness, live switching without restart, audio cache, retry + clear errors, key never logged.
         DONE in Stage A (tests/test_elevenlabs.py). NOT yet done: voice-activated interruption while JARVIS talks (typed
         commands, STOP button and Esc already interrupt), sentence-level streaming, Tamil/other voices need your voice IDs.
- [ ] 2  Advanced speech recognition (noise handling, Telugu recognition, wake-word modes, privacy switch, mic indicator)
- [ ] 3  Conversation manager (follow-ups, corrections, "actually use my college profile")
- [ ] 4  Three-layer memory (short/long/task) with inspect / delete / disable
- [~] 5  Chrome automation (profiles, search, tab control exist; remember last profile, tab switching, history missing)
- [ ] 6  Spotify (needs your Spotify developer app + login)
- [~] 7  Desktop control (apps, volume, brightness, screenshots, restart/sleep exist; window management, lock missing)
- [~] 8  System monitor (CPU/RAM/disk/battery/internet on the HUD; uptime, active app, Wi-Fi status missing)
- [ ] 9  Screen understanding (needs a vision model; llama3.2:3b cannot see images)
- [ ] 10 Productivity (tasks, reminders, notes, calendar, email reading)
- [ ] 11 Plan-show-execute-verify engine
- [~] 12 HUD (dashboard + reactor exist; settings/personal-assistant/application panels, tray missing)
- [ ] 13 Personality layer
- [~] 14 Multilingual (Telugu/Hindi/Tamil... speaking, translating exist; mixed-language commands partly)
- [ ] 15 Self-diagnostics ("run system diagnostics")
- [~] 16 Security (confirmation layer, safe folders, secret redaction in logs exist; emergency stop, activity-log viewer missing)
- [~] 17 Architecture (kept as is; no duplicate modules added)
- [ ] 18-19 Performance review and full end-to-end test pass (comes after the features)


# Stages B-F (second upgrade request) - honest status
- [x] B1 Chrome parsing: application / website / search words / profile are separate (core/browser_intent.py); wake words and
      filler removed first (core/utterance.py); Chrome profile chooser never shown (always --profile-directory); profile matching
      and ambiguity questions unchanged. "my college/personal profile" with no name means YOUR account (JARVIS_CHROME_ACCOUNT / USER_NAME).
- [x] B2 Voice recognition: adaptive noise floor + 90 ms onset (clicks/coughs ignored), mic sensitivity (live command + .env),
      duplicate / hallucination / own-voice-echo rejection, half-finished sentences wait for the rest, repeated wake words,
      Whisper is told your profile + app names, low-confidence speech is read back ("I heard ... say yes") before running.
- [x] B3 Context: pending questions, corrections ("actually use my college profile"), "it / there / the same website / again",
      application, website and profile kept separate, clarification instead of guessing (core/context.py).
- [ ] C  Audio-reactive reactor from real playback levels, hands-free auto-resume, mic mute control, wake indicator, voice personality
- [ ] D  GPU/temperature/network speed/latency/top processes, Spotify controller, screen understanding, task manager
- [ ] E  Expanded HUD dashboard and panels
- [~] F  Developer mode ("developer mode on") shows heard text, cleaned text, intent, tool, arguments, result. Remaining tests come with C-E.


# JARVIS V6 (master prompt) - honest status. [x] implemented AND tested here (mocked where Windows/real accounts are needed)
Audit result: Stage 12 HUD zip is an OLDER subset of v5.1 (4 files, 740 lines); v5.1 already contains everything in it,
so v5.1 is the only codebase and nothing from Stage 12 needed merging. Baseline: 325 tests passing.
- [x] Stage 3 ZIP: tools/archive_tools.py (zip_path, extract_zip, list_archive; zip-slip, symlink, zip-bomb, password,
      corrupt-archive protection; never overwrites; progress callback). tests/test_stage3_computer.py
- [x] Stage 3 files: rename_path, move_path, copy_path, delete_path (recoverable trash), file_info, find_duplicates
- [x] Stage 3 VS Code: tools/vscode_tools.py (create_project python/website/portfolio/c/cpp/java/sql, find_project,
      open_in_vscode). Real VS Code launch is untested on a real PC (Popen is mocked).
- [ ] Not yet wired into quick_router voice phrases (the AI planner sees the new tools automatically)
- [ ] Stage 3: window management (minimize/maximize/switch), lock, process list/kill
- [ ] Stage 4 voice (hands-free loop, barge-in, echo rejection), Stage 5 alias manager, Stage 6 Gmail/Classroom,
      Stage 7 reminders/memory, Stage 8 HUD panels, Sections 23-28 (documents, data studio, image studio, providers)
