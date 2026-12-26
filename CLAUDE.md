# MiroFish on this computer

The user runs MiroFish here to simulate how people react to an idea. Explain things in plain language.
Setup is finished. The café/council simulation was only a trial: do not resume it.

## When the user brings a new idea
1. Get the situation, any source documents, and the question to predict. If there is no document, write a short background text from what the user said and show it to them first.
2. Make `my-simulations/<short-name>/` with `question.txt` (end it with "Write in English.") and `sources/`.
3. Start MiroFish (below), then run in the background:
   `backend/.venv/Scripts/python.exe my-simulations/run_simulation.py my-simulations/<short-name> --rounds 24`
   Add `--report` for a report; it uses more of the Gemini allowance. The same command resumes after a failure.
4. Copy finished results to `saved-results/<short-name>/` before any rerun: a rerun overwrites them.
5. Summarise simply. Check the report against what agents really did in `actions.jsonl`: the trial report overclaimed.

## Start MiroFish (two background tasks, from this folder)
- `cd backend && PYTHONUNBUFFERED=1 exec .venv/Scripts/python.exe run.py` (port 5001)
- `cd frontend && exec node node_modules/vite/bin/vite.js --host localhost --strictPort --open false` (http://localhost:3000)

Starting uses no Gemini allowance. Restart the backend after changing `.env`.

## Things to know
- 1 round = 1 story hour, from midnight. Agents wake about 8 am, so use 12-24 rounds. Fewer than 10 shows nothing.
- `total_actions` counts scripted opening posts. Count agent-chosen actions instead; `run_simulation.py` does.
- After its rounds a simulation stays "running" until `/api/simulation/close-env` is called; the script does that.
- Models: `gemini-helium` first, then `LLM_FALLBACK_MODELS` in `.env` in order (`@N` = calls per minute). The code is `backend/llm_fallback.py` and `backend/scripts/llm_throttle.py`. Tested with a fake server only, not yet in a full Gemini simulation.
- The Gemini key was on the free tier on 2026-12-26. Limits are per project and reset at midnight Pacific.
- Use only the user's own key and project; do not use a second Google account or project to get around free limits.
- Never print keys. Mask `.env` by setting name before showing any of it; do not use `tail` or `cat` on it.
- Tests: `cd backend && .venv/Scripts/python.exe -m pytest tests -q`
- My changes are in `main` of my fork (`origin`, public). The original project is `upstream`: never push there. `main` is protected, so change it through a pull request.
- `.env`, simulation folders and `saved-results/` exist only on this computer. Do not discard or publish them.
