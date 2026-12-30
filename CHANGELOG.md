# Changelog

All notable changes to Zenkai are documented here.

## [Unreleased]

### Added
- **Delete your account.** Settings has a new Delete account card, and `/delete-account` works without being signed in, for someone who can't open the app any more. It asks for the password, then removes the account and everything stored for it, disconnects Oura and stops a plan being written or a rest alert waiting. Exercises you added stay in the shared list; backups keep their copies until they are overwritten. The admin account can't be deleted, because it is made from `.env`.
- **The coach asks before a plan sends your training to Google.** The chat already did; generating a plan didn't. It asks once per person, including people who already use the coach, and Settings under "Coach and Google" withdraws it for plans and the chat.
- **A notification when your rest is over, with the phone locked.** iPhones pause the countdown when the screen locks, so the end of a rest was easy to miss. Turn it on in Settings under Rest alerts (or from a session's ⋯ menu), on each device you want it. It follows −30, +30 and Skip, stays quiet when Zenkai is on screen, and tapping it opens the session. On an iPhone Zenkai has to be on the Home Screen, and it needs a connection.
- **Zenkai backs itself up every day.** The app now makes a checked copy of the database whenever the newest one is over a day old (it used to need a cron job). It keeps 7, in `backups/` next to the database. Admins see the last backup in Settings, with **Back up now** and **Download latest**; a backup older than 3 days or a failed one shows in red. `MIRROR_DIR` still adds a second copy on a USB drive. `BACKUP_EVERY_HOURS=0` turns the schedule off.
- **Sets are saved without signal.** Logging a set no longer waits for the server: it is kept on the phone first and shows at once, with an outlined tick and "On phone" until it is uploaded. It uploads by itself when the signal returns, in order and never twice, from whichever page is open; sets still waiting can be fixed or removed. A session closed and reopened in a dead spot opens with its sets and can log more. A session whose sets are all still on the phone is no longer lost when Sessions clears away empty ones. Starting or finishing a session, cardio and adding a new exercise still need signal.
- **Weight suggestions between plans.** When your last two sessions of a plan exercise both hit the top of its rep range for all the planned sets, at the target weight or more (none rated Max, no pain in a set note), the Plan page lists it under "Ready to progress": `Bench Press 60 kg → 62.5 kg` with **Apply** (raises the target in the plan and its routine) and **Not yet** (hides it for two weeks). In a session the same step is an orange "Ready for 62.5 kg" chip that fills in the weight. Bodyweight moves step up a rep a set and timed holds 10 seconds. The plan's own rule decides, in code; no model call.
- **A plan says whether you bounced back.** When recovery cuts a set from accessory work, the plan's header says so and why. The next plan compares with it: still lighter (with your readiness then and now), or back to full volume because your 7-day readiness is up from 64 to 78, or whatever made the last plan lighter has cleared. The Plan page shows the same line under "Next plan", and the coach sees it too. A "too easy" rating that cancels the cut is spelled out instead of the page claiming a set was dropped.
- **A weekly recap on Home.** Monday to Wednesday, Home sums up last week (Monday to Sunday): sessions (against your goal, if you set one), kilograms lifted and the change on the week before, records you set, and your average Oura readiness. Tap it for Analytics.
- **The Plan page shows what the coach sees from your Oura ring.** Under "Your training profile": today's readiness, your 7-day average, and your HRV and resting heart rate against your 30-day normal. When you're run down, it says your next plan drops a set from accessory work, and why. The reasons come from the same rule that trims the plan, so the page and the plan always agree.
- **The coach and Analytics use your Oura recovery.** The coach now sees today's readiness, your 7-day readiness and sleep, and how your HRV and resting heart rate compare with your own 30-day normal. A run-down week (readiness under 70, or HRV 15% or more below normal) trims a set from accessory work. Analytics has a new Recovery chart: 12 weeks of weekly averages for readiness, sleep, HRV or resting heart rate.
- **Oura Ring.** Connect your ring in Settings and Zenkai pulls Oura's daily sleep, readiness and activity (the last 90 days on first connect, then in the background). Your Daily log's empty sleep and steps fill themselves (what you type wins), Home shows today's readiness, sleep score and HRV, and a session shows your readiness before the first set. Setup needs an Oura API application; see the README's "Oura Ring" section.
- **Swipe the coach chat sheet down to close it.** On a phone, the chat sheet has a grab handle: drag it down past a quarter of the way, or flick it, and the sheet closes; a shorter drag springs back. Only the handle starts the gesture, so scrolling the conversation never closes it. Close and Escape still work.
- **Supersets.** Tap Superset under the next set and pick a second exercise. After each set the other one comes up with its last weight filled in, and the rest starts once both have had their set (the longer of the two, if your plan sets one). A line under the buttons says what comes next. Warm-ups stay on their own exercise, and one that has all its planned sets isn't brought up again. It works without signal. The phone remembers the pair for the routine or template you started from, and when you repeat a session; tap Superset again to end it.
- **Warm-up sets.** Tap Warm-up under the next set and it is saved as a warm-up: it stays in the session, marked W, and doesn't count toward volume, set counts, records, est. 1RM, weight suggestions or what the coach sees (a pain note on one still counts). Before your first working set it also fills in steps up to the weight in the field, such as 40 × 8, 60 × 5 and 80 × 3 before 100 kg, then returns to your working set by itself. Rest after a warm-up is a minute at most. A logged set can be switched either way by tapping it, also in a finished session. The CSV export has a new last column, `warmup`.

### Design
- **No more sideways scrolling inside cards.** On a phone the activity heatmap shows the last 26 weeks (a wide screen still shows the year), Recently used on Exercises is a grid instead of a strip, and the records, body metrics and exercise history tables fit their card down to a 360px phone. On desktop, Home's volume and muscle-split charts sit side by side instead of filling half an empty card.
- **A consistency pass across the app.** From a full design audit at phone and desktop width:
  - The activity heatmap on Home opens on this week on a phone (it used to open a year back and look empty) and fills the card on desktop.
  - Tables fit a phone: the records table and an exercise's session history drop their secondary columns instead of cutting a number in half at the card's edge.
  - A finished session works like a live one: tap a set to fix it or delete it, instead of a pencil and an × on every set. Reps use the number face, and the volume stays on one line.
  - Sessions has one way back into a live session (the card's orange "Resume session"), not two buttons.
  - The session list says "+2 more" only when exercises are actually hidden; it used to count sets, so a three-exercise session said "+more" after listing all three.
  - Amber marks only the newest record in the records table, not every row; a record's age is ink, not "saved" green.
  - Chart dates read "Sep 13" in the number face, not "09-13"; the Daily log subtitle reads "Sunday, Oct 11".
  - Sentence case for every title and button ("Body metrics", "Start session"); the desktop nav uses the tab bar's order.
  - One toggle style everywhere: Analytics sort, the exercise chart, Plan's mode, Body metrics tabs and the Daily log's Low/Medium/High now use the same grey-track toggle as Settings.
  - The session list rows lose their repeat and trash icons; a finished session's page has "Repeat this session" next to its delete. Starting another session while one is open asks with an orange button, not a red one.
  - The Plan page no longer shows the AI model's id, and when the coach is off it says so plainly; only the admin sees the setup step.
  - Unlocking many achievements at once shows two toasts and "+N more", above the tab bar on a phone, instead of a column that filled the screen.

- **Charts no longer use blue, which is reserved for buttons and links.** Single-series charts (dashboard weekly volume, Analytics volume and trend lines, the exercise volume trend) use a new `--data` violet `#9085e9`. Exercise colours on the workout page were re-picked and pass colour-blind separation checks for neighbouring bars. On the dashboard, muscle bars now keep each muscle's colour (they were coloured by rank, so a muscle changed colour when its rank did, and second place was PR gold); the dashboard and the workout page's muscle map share one muscle palette: Chest is magenta, and Triceps and Forearms moved off green (Biceps, Triceps and Forearms were three near-identical greens, and Triceps' teal looked like the cyan used for things that are running). Strength levels on Analytics use one violet scale, brightest at Advanced, with Elite still gold. Plain numbers that were blue (session duration, finish-screen volume, plan sliders) are now text-coloured; the running session's side bar and a challenge's "today" counter are cyan, the colour for things that are running.

### Fixed
- **A finished session lists each exercise once.** Going back to an exercise after another one used to split its sets into several groups.
- **A failed nightly check opens a GitHub issue.** With `E2E_NOTIFY=github` (the cron line sets it), a failed run opens an issue labelled `nightly-checks` naming the failed checks and their failing lines, or comments on the one already open, and the next clean run closes it.
- **The login page no longer reloads itself on a first visit.** On a new phone, or after clearing the site's data, the offline worker reloaded every open page as it installed, a moment after the login page opened, and a sign-in already sent was cancelled. It now reloads open pages only when a new version replaces an old one (so a phone stuck on an old page still heals itself).
- **The browser checks run every night.** `scripts/e2e/run_all.sh` runs all of them, each against its own throwaway server on port 8766 (never the real database), logs one line (`PASS 8/8`, or which failed and which only passed on a retry) to `logs/e2e-nightly.log`, and keeps each check's output for 14 runs. The checks take their server address from `E2E_BASE`, and `serve.sh` its port and temp folder from `E2E_PORT` and `E2E_TMP`.
- **A browser check for script errors.** `scripts/e2e/js_errors.test.mjs` opens every page at phone and desktop width, on an empty account and with data (including an unsaved coach draft when it can reach the test database), presses each in-page toggle and fails on any uncaught or console error. It catches the unsaved-draft bug on the Plan page (below); no other page throws today.
- **The Plan page works while an unsaved plan is waiting.** Showing the draft drew its icons before the icon script had loaded; the error stopped the rest of the page's script, so the Mesocycle planner had no settings, the unit toggle didn't redraw it and a generation still running wasn't picked back up.
- **The exercise picker opens partway, without the keyboard.** It focused the search box on open, so on an iPhone the keyboard came up at once and the sheet filled the screen. It now opens with the list showing; tap the search box to type.
- **"RPE" is now "How hard was it?"** with Easy, Medium, Hard and Max, and it and the set note are always shown instead of behind a "RPE and set notes" tap. Logged sets read "Hard effort". Older RPE values show as the nearest word and are kept as they are.
- **The muscle diagram no longer looks shifted sideways.** The body outline was wider on its right than its left while the muscles were drawn symmetrically; the outline is now mirrored about the centre.
- **Weight and reps look like fields you can type in,** with a white box and outline at a smaller size, instead of borderless oversized numbers.
- **The coach no longer makes Push-up your main lift.** The plan picks each day's heavy main and secondary lifts from what you train most, so a bodyweight lift you log a lot (Push-up) took the 5 × 3-5 bench slot. Bodyweight lifts you never add load to now rank behind loaded lifts in those slots; one you do load (weighted dips or pull-ups) keeps its place, and with bodyweight-only gear it is still picked.
- **Bodyweight exercises no longer show your bodyweight as a record.** "Pull-up 80 kg, est. 1RM 101 kg" was your bodyweight. A bodyweight record is now the best set (added load, then hold, then reps), shown as "BW × 12" or "BW +10 kg × 5" on Home, Analytics, Exercises and the exercise page, which charts reps instead of weight and drops the kg goal. Logging a set at a heavier bodyweight with fewer reps no longer celebrates a record.
- **The app no longer zooms when you start typing (iPhone).** One long session note made the home page lay out wider than the screen (1,336 px on a 390 px phone): its line didn't wrap, and a `1fr` grid column can't shrink below its content. iOS zoomed the page out to fit, then back in on every tap into a field. Grid columns now use `minmax(0, 1fr)` (dashboard, journal, plan, shared `.grid-2`/`.grid-3`), and `html, body { overflow-x: clip }` stops anything else from widening a page. New `scripts/e2e/no_overflow.test.mjs` checks every main page at phone width with long text.
- **The coach plans from your latest training.** Plan generation read a training profile cached for up to 30 minutes, so a workout finished just before pressing Generate was ignored. Generation now always builds a fresh profile (about 2 ms today, ~170 ms even at 20,000 sets, nothing next to the model call), and finishing or deleting a workout refreshes the Plan page's profile too.
- **A coach request that fails while you're on another page is reported.** Coming back to the Plan page used to show only the empty state; it now says "Your last plan request failed: …" once. A failure the page already showed you live isn't repeated.
- **No server error on an HTMX request to a page without a partial.** `render()` answers HTMX requests with `{page}_partial.html`, which Achievements, Analytics, Cardio, Export and Plan don't have, so an `hx-get` or `hx-boost` to them would have failed with a 500. It now falls back to the full page. Nothing sent such a request yet; this closes the trap before something does.
- **A logged 0 in the Daily Log stays 0.** Steps, water, sleep and weight treated 0 as "nothing": a rest day's 0 steps loaded as a blank field, and pressing Save turned the stored 0 into empty. Both today's form and a past date picked from the calendar now show 0.
- **Leaving the Plan page no longer loses a coach request (#28).** The generation kept running on the server, but its job id lived only in the page, so coming back showed the empty state until the draft appeared. The Plan page now knows your queued or running job and picks it back up on load, with the same progress messages and the plan appearing when it's done.
- **Early-morning workouts count for the right day.** Workout times are stored in local time, but 32 queries converted them to local time again, so on a US Central Pi a workout started between midnight and 05:00 counted for the previous day on the dashboard (week volume, sessions, heatmap, streaks), analytics, achievements, PR dates, challenge auto-ticks and the coach's training profile. Separately, 15 queries compared against the UTC date, so after 7pm Central their 14/28/84/90-day windows were a day off. Every time expression now uses local time, and a test fails the build if `'localtime'` is applied to a stored time or `'now'` is used without it. (No existing workout started before 05:00, so no past data moves.)
- **The Analytics page and the coach agree on which lifts are stalled.** The query was copied into both and had drifted: the coach left out bodyweight exercises (their weight is your bodyweight, so a flat "1RM" means nothing) and Analytics listed them. Both now call one `stalled_lifts()` in `app/utils/pr_utils.py`.

### Removed
- Four templates nothing rendered any more (`prs.html`, `stats.html`, `planner.html`, `coach.html`; 1,662 lines). Their URLs still redirect to `/analytics` and `/plan`.
- `charts.generate_sparkline` (no callers), six unused imports, three f-strings without placeholders, an unused variable in the workout page.

### Changed
- **The session screen, reworked.** One exercise at a time, with less on screen:
  - A strip of chips across the top shows this session's exercises with their set counts. A routine's exercises show up front as "0/3", so jumping back to an earlier exercise, or on through a routine, is one tap. "Next: <exercise>" appears after a set when there's a plan.
  - Search and the routine and muscle filters moved into a "Choose exercise" sheet. A name with no match offers to log it as a new exercise.
  - Delete session, the kg/lbs switch and Save as routine moved into a ⋯ menu, so the trash can no longer sits next to Finish. The header shows the elapsed time, set count and volume.
  - Tap a logged set to fix its numbers or delete it. Tapping a number field selects it, so typing replaces it. A new exercise starts blank instead of reusing the last exercise's weight. Comma decimals ("62,5") work.
  - The rest timer is pinned above the tab bar, so it no longer pushes the sets down, and it uses the coach routine's rest time when there is one.
  - Session notes, cardio and the muscle map are collapsed rows under the exercise.
  - Removed: the duplicate "This session" list, the segmented progress bar, the always-visible filter dropdowns, the footer, and the "New record" celebration on the first-ever set of an exercise.
- The Epley 1RM estimate has one definition, `pr_utils.epley()`, registered on the database connection as the SQL function `e1rm(weight, reps)`. The nine queries that wrote it out now call it.
- `GET /templates` loads every template's exercises in one query instead of one per template.

### Accessibility
- **The delete-confirm sheet is a proper dialog.** Every "Remove this set?" / "Delete …?" prompt (including HTMX `hx-confirm`) is now announced as a modal alert dialog labelled by its question, starts focus on Cancel, keeps Tab inside, makes the page behind inert, closes on Escape, and returns focus to the button that opened it. It also no longer leaves an Escape listener behind each time it's cancelled.
- **Zero WCAG 2.1 AA violations on the 12 main pages, down from 76** (axe-core; `scripts/e2e/a11y.mjs` re-runs the check). Muted text `#5a6a82` → `#72849e` (3.6:1 → 5.2:1; DESIGN.md had claimed 5.4:1), and blue buttons, the selected RPE chip and the Plan mode toggle use near-black text (white on that blue was 2.8:1). Pinch-zoom is no longer blocked (TODO-CC-6), including on the sign-in, forgot-password, reset and invite pages, which carry their own copy of the styles; every field was already 16px, which is what stops iOS focus zoom.
- **Screen readers.** Every icon-only button names its action ("Delete set", "Edit set", "Decrease weight", "Stop rest timer"), inputs are tied to their labels, RPE chips report `aria-pressed`, PR badges read "Personal record", errors are announced, and a logged set is announced ("Set logged: Bench Press, 60 kg × 5. Personal record!") along with every undo toast, through one persistent live region (`window.announce`).
- **Touch targets** on the logging screen meet DESIGN.md: Finish 56px (was 32), set edit/delete 44×44 (was 24; icons unchanged), the header delete and kg toggle 44px.

### Changed
- **Gold now means a PR or an achievement, and nothing else** (DESIGN.md's rule). RPE 8 is peach. Estimated 1RM and "top set" text are plain text. The goal bar is neutral until it's met. The exercise colour palette and the Abs muscle colour no longer use gold. The dashboard challenge card is cyan (it's running) and best streak is green. Challenge partial/grace days and the plan's "peak" and draft notices are orange ("at risk", not "earned").

### Operations
- **Backups get a second copy off the SD card.** `scripts/backup.py` takes `MIRROR_DIR` (a folder on a USB drive) and copies each backup there too, keeping `MIRROR_KEEP` (default 30). An unplugged drive fails loudly instead of quietly creating the folder on the SD card; the local backup is still made. Every copy, local and mirrored, now passes `PRAGMA integrity_check` (it was only opened before), and the log line includes row counts.
- **Restore drill: `scripts/restore_check.py`.** Opens the newest backup in each folder with the key, checks it, prints users/workouts/sets counts, and fails when a backup is damaged, unreadable or older than `MAX_AGE_DAYS` (default 3). README has the restore steps.
- **Auto-deploy only deploys `main`, and only after the tests pass.** With a feature branch checked out, `auto-deploy-user.sh` used to restart the live app on that branch's HEAD (three times so far, per the log); now it skips. A commit that changes server code runs `pytest -x` first; on failure the app stays on its current code, the log says `ALERT: tests failed`, and that commit isn't re-tested every 2 minutes.
- **A migration that failed for a passing reason is retried.** A failure such as "database is locked" was recorded and then treated as applied forever, silently skipping a schema change. Now only "already there" errors (duplicate column, already exists, no such column on a drop) count as applied; anything else is retried at the next start and its row is updated when it succeeds.

### Security
- **Password-reset and invite links no longer trust the Host header.** Set `PUBLIC_URL` (for example `https://your-host.example:8443`) and every reset email and invite link uses it; before, anyone who could reach the server could request a reset whose emailed link pointed at their own site, carrying a valid token. Without `PUBLIC_URL` the old behaviour remains, so set it.
- **Passwords longer than 72 bytes no longer crash.** bcrypt 5 rejects them, which turned login into a 500 (and only for real usernames, so it revealed which accounts exist) and broke sign-up, reset and the Settings password change. Login now just fails; the other forms say the password is too long.
- **One user can no longer see another user's templates or routines.** `/workouts/{id}?tpl=` and `?routine=` loaded any template or routine by id; they are now limited to your own (plus the built-in routines).
- **CSV import rejects impossible values.** `inf`, `nan`, negative values, weights over 1000 kg and reps over 999 now return 422 naming the row. An imported `inf` weight used to break every later set logged for that exercise.
- **Undo is single-use under concurrency.** Two simultaneous undos of the same delete restored it twice; the token is now consumed in the same transaction as the restore, and a failed restore keeps it.
- **Dependencies upgraded** for published vulnerabilities: FastAPI 0.115.0 -> 0.120.4 (starlette 0.38.6 -> 0.49.3, multipart denial of service CVE-2024-47874 and later fixes), python-multipart 0.0.12 -> 0.0.32 (CVE-2024-53981), Jinja2 3.1.4 -> 3.1.6 (sandbox escapes). The 404/500 pages now call `TemplateResponse` with the current signature.

### Fixed
- **A failed save no longer erases other people's saves.** Every request shares one database connection. A write made while another request's transaction was open (a CSV import, logging a set, accepting an invite, creating a routine) ran inside that transaction; when it rolled back, the unrelated write was lost even though its request had already answered 200. Measured against a real server: 20 journal saves made during an import that failed on its last row all answered OK, and 0 of 20 survived; now 20 of 20 do. Every write now waits for an open transaction to finish (reads still run at once). The four hand-rolled `BEGIN IMMEDIATE` blocks (set logging, CSV import, invite accept, routine create) now use the shared `write_tx`, and a test fails the build if a new one appears.
- **Logging survives a dropped connection.** Losing signal mid-workout used to leave **Log Set** disabled until a reload (the set was lost and the steppers reset). Now Log Set, Log Cardio, Finish, deleting a set, cardio entry or workout, and starting a session all say "No connection: ..." and stay usable, so tapping again retries with the same values. Session notes show "Not saved" instead of a false "Saved", and retry when the phone comes back online.
- **Offline pages work.** The service worker never kept a copy of any page, so with the Pi unreachable you got Safari's error page. Pages you have opened are now saved on the device and open offline; other pages show a "You're offline" screen with Try again. Showing the login page clears the saved pages, so the next person to sign in on that device never sees them.
- **Rest timer keeps time while the phone is locked.** It counted down by subtracting one per tick, and iOS pauses those ticks, so it froze; it now reads the wall clock and catches up on unlock. The end beep is unlocked during the Log Set tap, which iOS requires for sound.
- **Cancelling a swipe-to-delete no longer hides the set.** The row snaps back while you confirm and only leaves once the delete succeeds.
- **Number keypads on iPhone.** Weight, reps, cardio and set-edit fields open the numeric keypad (`inputmode`) instead of the full keyboard.
- `scripts/e2e/` holds the browser checks for all of the above (`serve.sh` starts a throwaway server; `offline.test.mjs` drives Chromium through Playwright).

### Added
- **Per-exercise menu, swap picker, starter questions and feedback chip.** Every exercise in a plan has a **⋯** menu: **Swap exercise** (drafts) unfolds up to six ranked alternatives under the row and replaces the exercise in one tap, keeping sets and reps, with an Undo toast and no AI request; **Why this exercise?** (drafts and saved plans) asks the coach. An empty conversation offers starter questions, and when you tell the coach how the plan felt it offers to save that as the plan's feedback (showing the value it would replace).
- **Coach chat on the Plan page.** Once a plan is on screen the left column switches to a **Coach** tab (next to Generate) with the conversation: your messages and the coach's replies, a change summary under every edit, **Undo** for the last three edits, your coach notes (open the list to forget one), and a "Remember: ...? Yes / No" prompt when the coach suggests a note. On a phone a message bar sits above the tab bar and opens the chat as a bottom sheet; after an edit made with the sheet closed, an "Edited Day 2 · Undo" toast appears. Saved plans get a **Coach** button: their conversation opens read-only with "Regenerate from this chat", which pre-fills the generator with what you asked for. A first-use card explains what is sent to Google (including that on the free tier human reviewers may read it) and must be acknowledged once per person. Edits made in another tab show "This plan changed in another tab · Reload" without losing what you typed; at the daily cap the composer says the coach is resting. While a plan is generating the Coach tab is unavailable. Everything the coach writes is shown as text, never as markup.
- **Swap an exercise** (backend; the picker UI follows). `GET /coach/plans/{id}/swap?day=&idx=` offers up to six ranked alternatives for one exercise of a draft: same primary muscle, not already on that day, similar movements first (a squat offers other squats before a leg curl), exercises not used on another day before ones that are, your preferred equipment, then conventional staples. Anything that loads an area you flagged, said in the chat, or keep as a note (knee, shoulder, lower back, elbow, hip) is left out. `POST /coach/plans/{id}/swap {base_rev, day, idx, exercise_id}` replaces it in place keeping sets and reps (the old note describes the old lift, so it is cleared), pushes an undo entry, bumps the revision and writes no chat message. Drafts only, compare-and-set like every other edit, and no AI request is spent, so it works at the daily cap and with the chat switched off.
- **Coach chat backend** (the Plan-page panel follows). `GET/POST /coach/plans/{id}/chat`, `POST /coach/plans/{id}/undo`, `GET/POST/DELETE /coach/notes`, `POST /coach/chat/ack`, admin `GET /coach/usage`. A turn is one Gemini request (two at most) built from your fresh training profile, your notes and the conversation; the model returns only the days it changed and the **server** applies them (fixed day count, names checked against your library) and reports the diff, never the model's own account. Edits apply to drafts only, are undoable (last 3), and commit in one compare-and-set transaction, so a second tab or a save in progress can never be overwritten; a failed turn saves nothing. The coach can propose a short note to remember; it is saved only when you confirm (up to 20). Saved plans answer questions but are never edited. New tables `coach_messages`, `coach_notes`, `coach_usage` and columns `coach_plans.rev/updated_at/undo_json`, `user_settings.coach_chat_ack_at` (with an automated migration test).
- **Daily request cap.** `COACH_AI_MAX_PER_DAY` (default 300 until you set it to ~80% of your real limit, see <https://ai.dev/rate-limit>) caps all Gemini requests per Pacific day, counted before every request including retries and failures, for plan generation as well as chat. At the cap the coach rests until tomorrow; `COACH_CHAT_ENABLED=false` is a kill switch; `GEMINI_CHAT_MODEL` optionally picks a different model for chat.
- `GeminiError.kind`, `gemini.chat_turn_json` (multi-turn, deadline, per-request hook) and 12 chat scenarios in `scripts/coach_eval.py`.

### Changed
- **Saving a plan now uses the name you typed.** The plan-name box used to be cosmetic (the stored title was saved); `confirm` now takes `{title, base_rev}`, refuses a plan that changed since you last saw it, and refuses a plan whose exercise was deleted (it used to fail with a server error).
- **Exercise names are restricted** to letters, numbers, spaces and `- ' ( ) / + & . ,` (up to 60 characters) when you create one, because names are placed in AI prompts. Existing and imported names are kept but any that don't fit are left out of prompts. A new exercise or a CSV import is now visible to the coach immediately (it used to need a restart).
- Your saved notes are also sent with plan generation. Permanent Gemini errors (bad key, daily quota used up) are no longer retried. Drafts now expire 7 days after their last activity, not after creation.
- **Coach generation prompt rewritten for Gemini.** The rules now live once in the system prompt (the user message carries only this athlete's data and a one-line task), the JSON worked example is gone (a real generation copied its numbers and phrasing; the schema already fixes the shape), and athlete-written text (the focus request, pain notes, journal and workout comments) is explicitly marked as data that cannot change the rules, day count or output format. The system prompt is 29% shorter (2,870 to 2,027 chars) and a whole request about a third smaller (about 7.8k to 5.1k chars for an athlete with no history). The example-copy detector, unreachable without the example, is removed. Plan generation now runs through one shared `_generate_plan`, and the athlete-context renderer moved to `app/utils/coach_plan.py` so the coming chat describes the athlete identically.
- **Coach now honours flagged pain and your request more reliably.** Live testing on `gemini-3.5-flash-lite` showed it ignored constraints stated only mid-message: with a flagged left knee it still programmed Leg Press and Leg Extension in 3 of 3 runs, and it ignored "avoid deadlifts". The task line at the end of the prompt now restates flagged pain (with the movements the recognised area rules out: knee, shoulder, lower back, elbow, hip) and your request. Knee case: 0/3 -> 3/3 clean; "avoid deadlifts": fail -> 2/2.
- **`scripts/coach_eval.py`** — a manual live evaluation of plan generation (12 synthetic scenarios incl. flagged knee pain and prompt-injection attempts via the request and via journal/workout comments) with a merge gate (>=80% pass, no safety failures). Never run in CI; `--dry-run` builds the prompts offline. Recorded baseline on `gemini-3.5-flash-lite`: 11/12, all safety scenarios clean; known weak spot: a muscle trained within the last day still gets programmed on Day 1.
- **Plan page UI groundwork for the coming coach chat.** The AI plan is now drawn by a shared `plan_view.js` (text-only DOM, redraws just the days that changed) and one `PlanState` store tracks which plan is on screen; the Save row is static markup, so a typed plan name is no longer reset by a redraw. Save and Regenerate are disabled while a generation or save is running (previously Regenerate stayed clickable mid-generation). New shared pieces in `base.html`/`static/`: `showActionToast`, a `.pill` (the Exercises muscle filter now extends it, no visual change), a 44px `.seg-toggle`, and `sheet.js` (a modal bottom sheet). Static JS is served with a content-hash URL (`static_url`) so the cache-first service worker can never serve a stale copy. A test bans HTML-string APIs in the files that render model text.
- **AI Coach now uses the Google AI Studio (Gemini) API instead of local Ollama.** Set `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`, default `gemini-3.5-flash-lite`); the Coach is disabled without a key. New `app/utils/gemini.py` client (JSON-schema structured output, streamed progress, automatic retry of 429/5xx/timeouts) replaces `app/utils/ollama.py`; the `OLLAMA_*` settings, Ollama fallback host and model warm-up are gone. **Privacy:** the coach prompt (training history, set notes, RPE trend, journal wellness, injury flags) is now sent to Google — it is no longer on-device. On the free AI Studio tier Google may use submitted content to improve its products; the paid tier does not. Existing `OLLAMA_*` lines in `.env` are ignored and can be deleted. The background pre-generation of the next plan (which silently doubled API usage per routine) is removed — `POST /coach/generate` now always returns `202` with a job id.

### Added
- **Body measurement unit toggle (cm ↔ in)** — a `cm | in` button in the Body Metrics page header lets you log and view body measurements (Chest, Waist, Hips, etc.) and BMI height in your preferred unit. Preference is stored server-side (`user_settings.pref_body_measurement`) and syncs across devices/browsers. All values remain stored in cm; conversion is display-only. The kg/lbs weight toggle is unaffected. Closes #15 and #16.

### Added
- **Challenges** — fixed-length daily-adherence programs (75 Hard, 75 Medium) at `/challenges`. Tick daily rules; the workout rule auto-ticks when you log a workout/cardio that day; the run resets to Day 1 if a locked day is left incomplete (strict, with a 1-day grace so a forgotten tap doesn't nuke a streak). Reset/completion is computed lazily on load — no background job. **Progress photos stay on your device** (browser IndexedDB) and are never uploaded; the server only records done/not-done. Multiple challenges can run at once; a dashboard card surfaces active ones, and completing a program unlocks an achievement. New `challenge_attempts` + `challenge_checkins` tables and `app/data/challenges.py` rule definitions.
- **Auto-deploy on merge** — `deploy/zenkai-deploy.{service,timer}` + `scripts/auto-deploy.sh`: a systemd timer polls `origin/main` every ~2 min and, on new commits, fast-forwards, installs changed dependencies, and restarts the service. Safe on a dev+deploy host (only deploys when the tree is clean and can fast-forward). See README "Auto-deploy on merge".
- **Undo for deletes** — deleting a workout, set, or cardio session is now recoverable. An "Undo" toast appears after every delete; deleted items are captured into a recycle bin (`deleted_items`) and restored on undo via `POST /undo/{token}`. Tokens are single-use and user-scoped; the bin auto-purges after 7 days. Deleting a workout now also correctly removes its in-workout cardio (previously orphaned).
- **Standalone cardio page** — `/cardio` (in the More menu) for logging cardio outside a workout: pick an activity, date, duration, optional distance, and notes, with a live min/km pace readout. History table shows pace per session with inline delete. Form-based (`POST /cardio` → redirect), cardio-category validated server-side. Complements the existing in-workout cardio logging.
- **AI Coach** — a local Ollama LLM builds a personalised multi-day routine from your training history. New `Coach` page (`/coach`): pick a goal (strength / hypertrophy / balance / general) and days per week; the coach analyses your top movements, per-muscle set coverage, neglected muscle groups, and estimated 1RMs, then returns a structured plan with sets/reps and coaching notes. Review and save — each day is persisted as a user-owned routine usable in the workout logger. Runs fully on-device via [Ollama](https://ollama.com); no data leaves the host. New `coach_plans` table, `app/utils/ollama.py` async client, and `OLLAMA_URL` / `OLLAMA_MODEL` config (default `qwen2.5:3b`). Generated exercise names are validated against the exercise library at save time.
- **Exercise metadata** — category, equipment, primary muscle, secondary muscle, and form cue for all 105 exercises
- **Exercise detail chips** — category / equipment / all muscles (primary + secondary, one chip each) shown as neutral muted chips on exercise detail pages; form cue rendered below; muscle data sourced from `exercise_muscles` join table
- **14 pre-built global routines** — PPL (Push/Pull/Legs), Full Body A & B, Upper/Lower (Upper A/B, Lower A/B), and Bro Split (Chest/Back/Shoulders/Arms/Legs) — visible to all users in the routine dropdown
- **`app/data/` module** — `exercises.py` (105 entries) and `routines.py` (14 routines) as the authoritative data source; replaces inline schema seed
- **Cascading Routine → Muscle Group → Exercise filter** — workout form now has a Muscle Group dropdown between the routine select and the exercise chips; selecting a routine narrows the muscle list to that routine's muscles; selecting a muscle group filters both chips and datalist autocomplete; empty-state messages shown when the intersection is zero
- **`exercise_muscles` table** — normalized one-row-per-muscle storage (314 rows seeded from `exercises.py`); compound strings like "Quads, Glutes" split into separate rows; `GET /api/exercises` and `GET /routines` now return `muscles:[{name,is_primary}]` arrays per exercise

### Changed
- Exercise seeding now uses `INSERT OR IGNORE` + `UPDATE` so metadata is refreshed on every startup without duplicates
- Routine seeding wrapped in `BEGIN IMMEDIATE` transaction for atomic startup
- `GET /routines` returns global pre-built routines (`user_id IS NULL`) alongside user-created ones
- `GET /exercises/{id}` now joins `exercise_muscles` and returns `muscles:[{name,is_primary}]` instead of legacy `muscle_primary`/`muscle_secondary` string columns
- `GET /api/exercises` response shape: each exercise now includes `muscles:[{name,is_primary}]` array (user-created exercises return `muscles:[]`)
- `GET /routines` response shape: each routine's exercises now include `muscles:[{name,is_primary}]` array

### Changed (continued)
- Webhook payloads now include `user_id` and `username` — both `pr_achieved` and `session_complete` events carry user identity so Home Assistant / n8n automations can distinguish who triggered the event
- `GET /routines` rewritten from N+1 (1 + N per-routine queries) to a single cross-routine JOIN query; Python assembles the response in one pass — eliminates 14+ extra DB round-trips on every workout form load
- `exercises` table: `muscle_primary` and `muscle_secondary` columns dropped via `ALTER TABLE … DROP COLUMN` migration; data is now exclusively in `exercise_muscles`
- Exercise seeding: `UPDATE exercises` no longer writes to the dropped columns; `exercises.py` entries retain those keys to drive `exercise_muscles` seeding

### Added
- **In-app feedback** — `/feedback` (More menu) files a bug report or feature request straight to GitHub Issues. Pick Bug or Feature, add a title and description; the issue is created with the matching label (`bug` / `enhancement`) and a context footer. Needs `GITHUB_TOKEN` (+ optional `GITHUB_REPO`); shows a graceful notice when unconfigured. 30s per-user cooldown.
- **Better AI Coach routines** — the coach now follows conventional S&C programming: per-goal set/rep/intensity prescriptions, recommended splits by days/week (Full Body, Upper/Lower, PPL), compound-first ordering, mandatory progression cues, and a catalog that always surfaces staple compounds (Squat, Deadlift, Bench, Row, OHP).
- **km / mi distance unit** — cardio distances and pace now convert between km and mi. Set in Settings → Units alongside the existing kg/lbs toggle. Preference persisted per-user.
- **Daily Log** (`/journal`) — structured daily check-in: day number, weight, workout, 3 meals, water, energy, motivation, sleep, steps, notes. Auto-fills challenge day number from active run. Dashboard nudge until today's entry is saved. History of last 60 days with one-tap copy.
- **Planner: Load saved plans** — each saved mesocycle plan now has a Load button that restores goal, weeks, and lifts into the builder and regenerates the week-by-week table.
- **Workout search** — filter the workouts list by exercise name, date, or notes via `?q=`. Searches full set history (not just the 3-exercise preview). 300ms debounce, clear link, distinct empty state.
- **Pi-grade Industrial design system** — spacing tokens (`--sp-2xs` → `--sp-3xl`), `<main>` landmark, nav `aria-label`, `text-wrap: balance` on headings, `font-variant-numeric: tabular-nums` on numeric values.

### Fixed
- **Weight unit gaps** — journal history, metrics table, and PRs bodyweight display now convert correctly when toggling kg/lbs.
- **Double-tap zoom** — `touch-action: manipulation` applied directly to all interactive elements (buttons, links, inputs). The body-level setting wasn't inherited. iOS inputs on Daily Log also forced to 16px to prevent focus-triggered zoom.
- **Daily Log icon size** — mob-more-item was missing the `.mob-more-icon` wrapper, rendering at 18px instead of 22px like all other items.
- **Exception handling** — `stats.py` date parsing now catches `ValueError` instead of bare `Exception`; `achievements.py` DB insert failures now log a warning instead of silently passing.
- **Session revocation** — logout now immediately invalidates the server-side session. Previously, a copied cookie stayed valid for up to 30 days after logout. Existing sessions will require a one-time re-login after this deploy.
- **Case-insensitive login** — usernames are now matched case-insensitively at login. `Admin`, `ADMIN`, and `admin` all resolve to the same account.

### Added
- **Edit rules on active 75 Medium challenge** — the challenge detail page now shows a Rules card with an Edit button. Rename rules, toggle optional, add or remove entries mid-run. Checkins immediately use the updated rule set.
- **Editable 75 Medium rules** — the 75 Medium challenge card now shows an inline rule editor before starting. Edit any rule label, mark rules optional, remove non-workout rules, and add new ones. Custom rules are stored per-attempt and carried through restarts. 75 Hard stays fixed.

### Fixed
- `.gitignore` `data/` pattern was too broad and blocked `app/data/` module from being tracked — anchored to `/data/`
- **Accessibility — keyboard focus ring**: `outline: none` on inputs suppressed all keyboard focus indicators. Added `*:focus-visible` global ring (2px accent blue); form inputs keep their existing border+glow via `:focus`.
- **Accessibility — reduced motion**: Added `@media (prefers-reduced-motion: reduce)` block — all transitions and animations collapse to 0.01ms for users who opt out of motion at the OS level.
- **Dark mode declaration**: Added `color-scheme: dark` to `:root` so the browser renders native controls (scrollbars, caret, date pickers) in dark mode rather than defaulting to light.
- **Touch targets — unit toggle**: `kg`/`lbs` button was 23px tall (spec ≥40px for steppers). Raised to `min-height: 40px` on both desktop and mobile instances.
- **Touch targets — dashboard**: Weekly goal "Set"/"Save" buttons (28–30px → 36px), "All records →" link (15px → 36px), PR table exercise links (17px → 36px).
- **Touch targets — nav user chip**: Username link (16px → 36px inline-flex), Sign out button (30px → 36px).
- **Touch targets — `.btn` base class**: Global minimum raised from 38px to 44px; affects Start Session and all secondary action buttons.

---

## [0.3.0] — 2026-05-09

### Added
- **Multi-user auth** — invite-gated registration with 48-hour expiring invite links
- **Admin role** — admin user seeded from `ADMIN_USERNAME`/`ADMIN_PASSWORD` env vars at startup
- **Session cookies** — HMAC-signed `itsdangerous` tokens, `httponly`, `SameSite=Strict`; configurable `SESSION_DAYS`
- **Rate limiting** — IP-based login throttle (10 attempts per 15 minutes)
- **Design system** — Space Grotesk (UI text) + JetBrains Mono (numeric data via `.num` class)
- **Gold identity** (`--pr: #f59e0b`) for PRs, sparklines, 1RM, badges; blue accent (`--accent: #4f9cf9`) for interactive chrome
- **Lucide icons** (v0.378.0) — back arrow, delete, rest timer dismiss
- **Routine system** — save, load, and delete workout templates
- **Finish workout** — dedicated endpoint, `session_complete` webhook payload, summary modal
- **Volume tracking** — session volume on workout form, weekly volume on dashboard
- **Rest timer** — SVG ring countdown with configurable duration
- **Workout notes** — PATCH endpoint + localStorage fallback
- **Activity heatmap** — 52-week contribution-style heatmap on dashboard
- **Streak badge** — consecutive-day streak displayed on dashboard
- **PR table** — personal records per exercise on dashboard
- **Exercise detail page** — weight progression sparkline, session history table, estimated 1RM
- **Export** — CSV export scoped to current user
- **Import** — Strong CSV import with 10 MB cap and UTF-8 validation
- **Body metrics** — weight and calorie logging with history table
- **PWA** — manifest, service worker, app icons
- **Content-Security-Policy** header added to all responses

### Security
- **SEC-01** Fix stored XSS — added `escHtml()` helper in workout form JS to escape exercise names and notes before `innerHTML` insertion
- **SEC-02** Fix open redirect — block protocol-relative `//evil.com` paths in login `next` parameter
- **SEC-03** Fix unauthenticated webhook config — `GET /webhooks` now requires admin role
- **SEC-04** Add Content-Security-Policy header — `default-src 'self'` with allowlists for Unpkg CDN, Google Fonts, and inline styles

### Fixed
- Exercise link on PR table rendered as `/exercises/` (no ID) — fixed missing `exercise_id` alias in dashboard query
- Metrics page inputs and table cells missing `.num` JetBrains Mono class
- Workout list card set count and duration stats missing `.num` class
- Second set log failing with "cannot start a transaction within a transaction"

## [0.2.0] — 2026-04-xx

### Added
- Exercises library with global exercise table
- Set logging with weight/reps inputs and stepper controls
- Last session 1RM hint on exercise select
- Dashboard with weekly stats
- Docker Compose deployment with persistent volume
- CI workflow for Docker Hub build and push

## [0.1.0] — 2026-04-xx

### Added
- Initial Zenkai release — workout logging, exercise tracking, and basic dashboard
