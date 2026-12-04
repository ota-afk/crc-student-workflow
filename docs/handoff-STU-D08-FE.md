# Handoff: View Checklist redesign, route calendar and booking (STU-D08-FE)

Written Dec 3, 2026 for the next agent (Codex) picking up this work. Read this first, then
the files it points to. Everything below was true at commit time; check `git log` for
anything newer.

## Where things are

| What | Where |
| --- | --- |
| Repo | `ota-afk/crc-student-workflow` (Streamlit frontend + FastAPI backend, `uv`) |
| This work | branch `feature/STU-D08-FE-view-checklist`, 3 commits (two of code, then this handoff) on top of `hayley/profile-improvements` (c9d5591) |
| Target | Hayley's PR #72 "Flyover front-end rework" (`hayley/profile-improvements` → `main`). The plan is to fast-forward her branch to this one, so it ships in #72. |
| Separate, not in #72 | branch `docs/long-term-schedule` (from `main`): archives the November hackathon docs into `docs/archive/2026-11-hackathon/`, adds `docs/roadmap.md`. Its own PR; expect a small README conflict with #72. |
| Design (approved) | Design canvas "Flyover – View Checklist (Linear-style)": checklist page, route calendar (desktop + phone), the one-link checklist change |
| Build plan | Team folder `CRC Hacks Fall '26/plans/`: "Flyover View Checklist Redesign – Build Handoff" and Nergis's "Flyover Wed–Thu Task Plan (Dec 2–3, 2026)" |
| Art sources | Team folder `CRC Hacks Fall '26/output/flyover-lowpoly/`: Blender scripts (`build_lowpoly.py`, `clouds_render.py`), PNG renders, `clouds.json` |

Other teammate branches exist and were not touched: `feature/STU-W2-sources`,
`feature/STU-W3-guides` (Nergis's plan items W2/W3).

## What was built

### Commit 1: View Checklist redesign (`2714e13`)
- **Task header** (`_task_header`, now in `flyover_checklist_page.py`): "YOUR CHECKLIST / Task N of M", one
  status bar per task (`fly_bar_<kind>[_cur]_<n>` buttons; click opens that task), an ⓘ
  popover with a color key (`BAR_LEGEND`), "x of M done", a task dropdown
  (`fly_cl_pick:<lang>`), the existing status buttons, and the note "The steps below finish
  this one task… N other tasks".
- **Steps one at a time** (`_task_steps`): ordered Prepare → Book → Go (`STEP_GROUPS`),
  each a card (`fly_step_<done|now|open>_<n>`) with its checkbox
  (`flyover_step:<task>:<step>`, same keys and session store as before), a
  "Done · next step (x/y)" button (`fly_step_next`), slide-in CSS animation. Ticking never
  changes status; `fly_steps_done` ("Mark as done") still does, then `fly_cl_next_open`
  goes to the next unfinished task.
- **Before you go** (`_before_you_go`, `_bag_items`): every required document as a
  checkbox (`flyover_doc:<task>:<doc>`), "x of y packed"; hidden when a task lists none.
- **Schedule your appointment** section: plane + clouds art, office search
  (`fly_office_search:<task>`, `search_offices`) above the existing office calendar, then
  "Your appointment" (moved here from under the Book step).
- **Low-poly art**: `app/assets/flyover/lowpoly-*.webp` (2–9 KB) via `lowpoly_img`; the
  interactive cloud strip is `clouds_html()` in `flyover_art.py`, rendered with
  `components.html` (canvas; still with Flyover's Reduce motion or the OS setting).

### Commit 2: route calendar and booking from Flyover (`a83a403`)
- **Route page**: `ROUTE_VIEW` segmented control (`fly_route_view`: `list` default,
  `calendar`). Calendar = `_route_calendar`: month grid (`fly_rc_<flags>_<yyyymmdd>`,
  buttons `fly_rc_pick:<iso>`), cells tinted by `ROUTE_TINTS` (appt / duex / shut), a day
  panel (`fly_rc_detail`) with "Open task" (`fly_rc_open:<n>:<task>`). Data from
  `route_dates(tasks, appointments)`: recorded appointments, task deadlines, and closures of
  offices that unfinished tasks use. Office opening hours are deliberately NOT shown here.
- **Booking from Flyover**: in `_office_calendar`'s day panel, for an open/unconfirmed day
  from today on, a `st.link_button` (`fly_book:<task>`) from `booking_link(task, office)`:
  the task's cited booking page (`BOOKING_RULES`), else the office's appointment phone,
  else the office's own page. Its `on_click` (`_start_booking`) applies
  `booking_state(...)`: appointment = that office + day, time empty, `fly_booking[task]`
  prompt ("Booked it?…") until a time is saved. Appointments may now carry `office_id`.
- **Link back**: "See all your dates on your route" (`fly_appt_route:<task>`) appears once a
  date is set; `_open_route_calendar` opens the route in Calendar view on that day.
  Opening a task's page resets the route to List.

Pure helpers (no Streamlit) live in `flyover_checklist.py`: `task_number`,
`other_open_tasks`, `next_unfinished`, `revealed_steps`, `search_offices`, `booking_link`,
`booking_state`, `route_dates`.

## Decisions to know (some reverse earlier choices)

1. **No "Not verified" labels.** Hayley removed them on Nov 17 (PR #71) and
   `test_phone_links_to_its_exact_official_source_without_a_separate_panel` enforces it;
   steps show source links only. Nergis's plan asks for the labels. **Open: the team decides.**
2. **The task dropdown reverses Hayley's "no selector" choice** (the user's design asks for
   it). `test_the_task_page_has_a_task_picker_and_pages_through_the_route` replaces her test.
3. **Documents appear twice on purpose**: as a step (what to do) and in Before you go (what
   to pack). The old code de-duplicated them, which left Before you go empty for most tasks.
4. **"Task N of M" uses the workflow's fixed order**; Previous / Next keep route order.
5. **Booking cannot happen inside Flyover.** Office sites can't be embedded reliably and
   Flyover can't read what was booked; `link_button` opens a new tab (no side-by-side
   window). DMV's form can't be pre-filled from outside.
6. **Route calendar defaults to List**; Calendar only via the switch or the link.

## How to run and test

```bash
uv sync --locked
USE_MOCK=false uv run uvicorn student_workflow.api:app --reload --port 8001      # API
API_URL=http://127.0.0.1:8001 uv run streamlit run app/flyover_app.py --server.port 8502
uv run ruff check . && uv run pytest -q                                          # 789 pass
```

- Streamlit does not reload modules under `src/` on its own: restart it after editing them.
- `tests/test_audit_secrets.py::test_main_finds_a_key_typed_into_a_merge_and_a_file_renamed_to_env`
  needs git ≥ 2.36 (`--diff-merges=remerge`); it fails on older git, passes in CI.
- Team rule: tests ship with each feature; never change a test just to make it pass. The
  tests changed here describe deliberately new behavior (see the commit messages).

### Gotchas found while building
- **Every `t('…')` string needs es and zh-Hant** in `src/student_workflow/i18n/*.json`
  (`test_i18n.py`). Strings passed through a variable (`BAR_LEGEND`, `ROUTE_VIEWS`,
  `ROUTE_LEGEND`) are listed in `used_keys()` there.
- **No text below 0.78rem** (`test_flyover_contrast.py`).
- **AppTest can't click `st.link_button`**: test the effect through `booking_state`.
- **A selectbox's `format_func` must not read session state** (AppTest calls it outside a
  run): build a dict of labels up front. Widgets whose options are translated get a
  per-language key (`fly_cl_pick:<lang>`).
- **Read a checkbox's new value from `st.session_state[key]` before deciding what to
  render**, or the change shows one rerun late (this caused the reveal bug fixed here).
- Colored markdown backgrounds (`:red-background[]`) barely show inside button labels; tint
  via container key classes in `style.css` instead.

## Next steps (not done)

1. **Push and merge**: fast-forward `hayley/profile-improvements` to this branch (PR #72), let
   CI run, get review; merge #72, then `docs/long-term-schedule`.
2. **Office data gaps** (data person): the SSA office for the SSN task (it has a Book step
   but no office), the CRC International Students Office's hours, and a bank option.
   **Verified office hours**: when the backend and research deliver them, switch the office
   calendar / appointment panel to that data and drop placeholder hours.
3. **Online-only tasks** (I-94, SEVIS fee): a short "No visit needed: done online" line in
   place of the missing calendar (proposed, approved in principle, not built).
4. **Phone polish**: the month arrows stack above/below the title on phones, in both the
   office calendar and the route calendar (shared `fly_cal_nav` styles).
5. **Nergis's plan**: W3 guide files (`data/guides/<task_id>.json`, branch
   `feature/STU-W3-guides`) should feed the step cards when they land; today the cards use
   the engine's `steps`. T2 (RAG) untouched. T3 (split `flyover.py`, now ~2,570 lines): the
   redesign code is grouped (`_task_header`, `_task_steps`, `_before_you_go`,
   `_route_calendar`, booking callbacks) to make a `checklist` page module easy.
6. Resolve decision 1 above ("Not verified").
