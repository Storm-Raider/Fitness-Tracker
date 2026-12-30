---
# gstack: design-md-format=spec
name: Zenkai
description: A training log drawn like an engineering record: drafting paper, graphite ink, one trace blue for data, a highlighter for what matters now.
colors:
  paper: "#eef1ec"
  grid: "#dde4db"
  hairline: "#d3dbd1"
  ink: "#23262b"
  pencil: "#5b615b"
  ring: "#8a908a"
  trace: "#1e5bb8"
  datum: "#b23a26"
  highlighter: "#f5d547"
  highlighter-tint: "#f6e7a1"
  record: "#8c5a00"
  field: "#ffffff"
  error: "#c8372d"
  success: "#1f7a4d"
typography:
  family: Instrument Sans
  label: { size: 13px, weight: 500, color: pencil }
  body: { size: 15px, weight: 400 }
  head: { size: 18px, weight: 600 }
  data: { size: 22px, weight: 600, fontFeature: tnum }
  display: { size: 30px, weight: 600, letterSpacing: -0.02em, desktop: 40px }
  field-text: { size: 16px, note: "typed text only; iOS zooms on focus below 16px" }
rounded:
  all: 4px
  tick: 9999px
spacing:
  step: 8px
  section: 40px
  heading-to-content: 16px
  page-edge-phone: 24px
components:
  box: { border: "1.5px solid ink", background: paper, rounded: 4px, shadow: none }
  button-primary: { backgroundColor: ink, textColor: paper, minHeight: 56px }
  button-secondary: { backgroundColor: paper, textColor: ink, border: "1.5px solid ink", minHeight: 44px }
  input: { backgroundColor: field, border: "ink", minHeight: 48px }
  toggle: { border: "1.5px solid ink", selected: "ink fill, paper text", minHeight: 44px }
  set-row-active: { backgroundColor: highlighter-tint, border: "1.5px solid ink" }
---

# Zenkai

## Overview

**Creative north star:** a training log drawn like an engineering record. Drafting paper with a fine grid, graphite ink, boxed tables, one blue trace for anything plotted, and a yellow highlighter for the one thing that matters right now. Chosen on 2026-10-31 after three type directions and two refinements (see Decisions Log).

**What Home says first:** what changed in your strength, then what to do today, then the week. Everything else (records, volume, activity, muscles) is one tap away on Analytics.

**Mode per surface:** Session = operate (speed first). Home, Analytics, Plan = read. Auth = operate.

## Type

One family, **Instrument Sans** (SIL OFL, self-hosted in `app/static/fonts/`), numbers included, with tabular figures (`.num`) so a changing weight never moves the layout.

Five sizes, one job each. Nothing else.

| Token | Size | Job |
|---|---|---|
| `--t-label` | 13px | Units (kg, reps, h), column heads, dates, meta lines, captions, the tab bar, chart text |
| `--t-body` | 15px | Every row of text: names, plan rows, buttons, chips, toggles, notes |
| `--t-head` | 18px | Section titles, the session name, the one primary button on a screen |
| `--t-data` | 22px | The number you came to read: set weight and reps, plan targets, readouts |
| `--t-display` | 30px | One per screen, read at arm's length: Home's headline, the exercise name, the rest countdown. 40px for the desktop headline |

- **Exception:** text typed into a field is 16px (iOS zooms the page on focus below 16px).
- **Units are labels:** "77.5" at 22px, "kg" at 13px beside it.
- **Weights:** 400 for body, 600 for headings and numbers. Nothing heavier.
- **Sentence case** everywhere. Say "session", not "workout". Dates read "Sat 31 Oct", "Sep 13" in charts, "Today" for today.
- `scripts/e2e/ui_usability.test.mjs` check E11 fails if any main page or the sign-in page uses any other size.

## Color

- **Graphite ink** for text, outlines and the one primary button per screen (ink fill, paper text).
- **Pencil** for labels and secondary text: 5.6:1 on paper.
- **Trace blue** for plotted data: trend lines, bars, the heatmap, "+2.5" progress notes. Never a button.
- **Highlighter yellow** for what matters now: today in the week strip, the set you are on, the lede's key phrase, the newest record. A fill behind ink text, never text itself.
- **Datum red** for targets and limits on a plot (dotted line), and the live-session dot.
- **Record amber** text only on a record's own badge.
- **Error red / success green:** text and status only, always with words.
- No orange. No shadows on boxes. No gradients except the highlighter's half-height underline.

## Layout and spacing

- An 8px step for everything. 40px between sections, 16px from a heading to its content, 24px page edge on a phone, rows at least 60px tall.
- Phone first at 390px. Desktop: max width 1120px, two columns on Home (story left, Today and week right).
- **Boxes:** a 1.5px ink outline on paper, 4px corners. Rows inside a box are split by hairlines. Do not nest boxes.
- The page background is the drafting grid (13px). Boxes cover it with paper.
- Nothing scrolls sideways inside a box, down to 320px (check E8). The live session's exercise strip is the one deliberate exception.

## Home

1. **Top line:** the date, and Oura readiness when connected ("Waiting for today's Oura sync." / "Reconnect Oura in Settings").
2. **Story:** the lift whose estimated 1RM rose most over 12 weeks (at least 4 sessions), as a sentence ("Bench is up 12 kg since August."), then the projection to the next round target when the trend is rising ("At this rate you reach 100 kg in mid-February."). Underneath, the plot: trace line, today's point in highlighter, dashed projection, dotted red target. Logic: `app/utils/home_story.py`; plot: `charts.generate_progress_plot`. With no trend, the page says so plainly and shows less.
3. **Today:** the next day of the newest saved plan (the day trained longest ago), its first two lifts as "3 × 5 at 77.5 kg" with any "+2.5" weight suggestion, the rest as "+ N more". One button, one tap: "Start Push A" starts the session with that routine. With no plan: "Start session". With a session open: "Resume session".
4. **This week:** Monday to Sunday as squares (filled = trained, today highlighted), the count against the weekly goal, last week's one-line recap on Monday to Wednesday, and the daily-log nudge when today's log is empty.
5. A ruled link to Analytics: records, volume and activity live there.

## Session screen

- **Header:** session name, the live line (red dot · elapsed · sets · volume), ⋯, Finish.
- **Exercise strip:** chips. Done ones ticked, the current one filled ink, planned ones dashed.
- **Plan setup:** days and session length are rows of equal toggle buttons (pressed = ink fill). Equipment is a 3-column grid of tiles with Zenkai's own line pictograms (`partials/equipment_icon.html`, 24px grid, 1.75px ink stroke); a picked tile gets an ink outline, a highlighter fill behind its icon and a check badge, an unpicked one a faded icon. Presets are dashed pills. Focus muscles are toggle buttons beside the body map, which mirrors them in highlighter.
- **Exercise detail, Strength goal:** above How to do it. One box: the goal (data size) with its date, a trace-blue bar for the heaviest set so far, the next set to aim for, then the pace as a label.
- **Exercise note:** the user's own text on an exercise, body size under a 13px "Your note" label, Edit on the right. In a session it sits right under the exercise's name, because it is for setting up; with none, an underlined "Add exercise note". On the exercise page it is an ink-outlined box above Strength goal. One script draws both (`static/exercise_notes.js`).
- **Exercise detail, How to do it:** a level label, then the two photos side by side (Start, Finish, 13px captions), then numbered steps at body size. On the Exercises list, the long tail of each muscle folds under a dashed "N more … exercises" box that search opens.
- **The exercise box:** name (display), muscles, last time, then the set table. Logged sets are rows with a filled round tick. The set you are on is highlighter yellow with an ink outline, two white 56px fields and the 56px log tick. Then effort (Easy, Medium, Hard, Max: the boxed toggle) and a note.
- **Warm-up:** one on/off button under the set you are on (ink outline; ink fill and a tick when on), and the same button in a logged set's editor. A warm-up's row says W where the set number goes, in pencil, and isn't counted anywhere.
- **Superset:** a second on/off button beside Warm-up, same style; it opens the exercise picker to choose the partner. Below the two buttons, one label line says what follows the next set. In the strip the two chips sit side by side, joined by a 3px ink line.
- **Taken?:** a plain button beside Superset. It opens the exercise picker without filters, listing replacements with a 13px pencil line each (equipment, last weight). The swap itself is a toast with Undo.
- **Goal:** with a strength goal set, one line under the target, "Goal 100 kg by 1 Jun", then why if today isn't a step up. An ink chip, "Aim for 82.5 kg × 5", fills the set in and takes the place of "Ready for"; once a set is logged the line names it instead. Reached gets the highlighter.
- **The rest timer** is pinned above the tab bar: ink, a white countdown at display size, −30 / +30 / Skip, and a yellow line that shrinks as time runs down.

## Components

- **Primary button:** ink fill, paper text, at least 56px tall. One per screen.
- **Secondary button:** paper with an ink outline, at least 44px tall.
- **Toggle (`.seg-toggle`):** an ink-outlined row of real `<button aria-pressed>`. The picked option is an ink fill with paper text.
- **Fields:** white with an ink outline. The field being edited gets a 3px trace-blue focus outline.
- **Tick:** round. Empty is a ring outline; done is filled ink with a white check; a record gets the highlighter. A set still on the phone (no signal) is an ink outline with an ink check, and says "On phone".
- **Focus:** always visible, 2px ink outline with a 2px offset.

## Accessibility

- WCAG 2.1 AA. Text at least 4.5:1 (check E5), UI outlines at least 3:1. Touch targets at least 44px, primary actions at least 56px (E3). No text under 13px (E4).
- Taps and field focus never zoom the page (the user, 2026-11-02): the viewport sets `maximum-scale=1` (not `user-scalable=no`) and `touch-action: manipulation` covers the whole page. iOS Safari still allows pinch-zoom. Typed field text stays 16px. Reflow at 320px (E8). Reduced motion respected (E9).
- Keep `scripts/e2e/` green: `ui_usability`, `a11y`, `no_overflow`, `js_errors`, `confirm_sheet`, `sheet_drag`, `journal_zero`, `warmup`, `superset`, `swap`, `goals`, `exercise_notes`, `offline`.

## Decisions Log

| Date | Decision | Rationale |
|------|----------|-----------|
| 2026-10-31 | Replaced Daylight with the drafting style (Instrument Sans) | The user asked for a distinct design. Rejected in turn: a tidied Daylight ("too basic"), a today-first Daylight, then three new directions: Loaded bar (plates), Test rig (engineering plot) and Platform (meet board). Picked Test rig, then rejected its font (Schibsted), uneven sizes and density. Of three type options (Barlow, Instrument Sans, Bricolage), picked Instrument Sans; a refined variant (hairlines, dots, one number per row) was rejected in favour of the original boxed version, with more spacing. |
| 2026-10-31 | Five type sizes, one job each | The user: sizes were "all over the place with no distinct reason". 13 / 15 / 18 / 22 / 30, checked in the browser suite. |
| 2026-10-31 | Home leads with the strength story; records, volume and activity move to Analytics | Less on Home. The activity heatmap moved to Analytics with them. |
| 2026-10-31 | One tap from Home into a session | Home starts the next plan day directly (was 2 taps via Sessions). |
| 2026-10-31 | No orange; primary is ink | Orange belonged to Daylight. Ink fill reads as the thing to press on drafting paper, and leaves color for data (blue) and now (yellow). |
| 2026-11-02 | Taps never zoom (`maximum-scale=1`) | The user: tapping anything zoomed the page in or out. Reverses the 2026-10-10 removal; `user-scalable=no` stays off, and iOS keeps pinch-zoom for accessibility. axe's meta-viewport rule is disabled in a11y.mjs with this reason. |
| 2026-11-02 | Logging cardio confirms where you tapped | The user saw no sign it worked: the new entry landed above the form, out of view. A "Logged." line now appears under the button, the entry scrolls into view, the header counts cardio minutes, and the Cardio page opens with a "Logged." banner. |
| 2026-12-26 | Rest alerts: a "Rest over" notification when the phone is locked | iOS pauses the countdown when the screen locks. Per device, turned on in Settings; on screen the timer beeps as before. Checked by `scripts/e2e/rest_alert`. |

Earlier systems: `docs/design-history/DESIGN-daylight.md`, `docs/design-history/DESIGN-redline-console.md`.
