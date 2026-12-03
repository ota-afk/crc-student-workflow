# View Checklist layout and construction notes

Goal: rearrange the existing demo to follow page 1 of the supplied Linear-style PDF, with its appointment-to-route link from page 3. The user's request authorizes the layout work; the handoff supplies context, not permission to push, merge, deploy, or change office data.

Policy: planning=compact; context_depth=dependency; verification_depth=impact; delegation=none. Scope: checklist rendering, its CSS, UI translations, regression tests, and these notes. Existing main is clean and already contains the handoff's original implementation plus W2/W3.

## Design and implementation

- Preserve the existing Fredoka headings, Nunito body, paper #F7F4EF, ink #28323C, deep sage #3D6350, peach #E6CCBE, and quiet #FFFDF9 cards.
- Remove the outer checklist card and nested section cards. Centre an open page at 1180px, with a compact breadcrumb/navigation row, then the task header and its note.
- Keep the task picker and small readiness/priority chips left; put status actions right. Keep the actual API status marker, controls and keys.
- Use a 3:1 steps/sidebar split on desktop, stacked on phones. Only individual steps and the packing list are cards. Put category/priority metadata in the sidebar. Preserve document checkboxes and session state.
- Start scheduling with location search and the real office calendar. Put phone, visit facts, official links and the office-language helper in a collapsed “Contact the office” panel. Keep the appointment form and its route link below the calendar. No invented time slots or office hours.
- Collapse the existing reminder form under its label, preserving form keys, consent and delivery logic.
- Keep breadcrumb arrows and footer navigation in the existing route order; “Task N of M” and the dropdown retain fixed workflow numbering, as the handoff specifies. Keep the footer clouds and previous/next links.
- Keep month arrows/title in one row on phones in both calendars.

## Validation plan

1. Add regressions for breadcrumb navigation/order, contact/reminder grouping, immediate step progress, and packing-list persistence. Run them before implementation.
2. Run the checklist, appointments, reminders, i18n and contrast tests after changes; run Ruff and the full suite.
3. Inspect rendered desktop and phone pages against the supplied PDF, including long task titles, blocked/ready tasks and both calendar headers. Record any browser/environment limits honestly.

## Maintenance

Checklist composition lives in `src/student_workflow/flyover.py`: `_checklist_page`, `_task_header`, `_checklist`, `_task_steps`, `_before_you_go`, `_office_calendar`, `_appointment_section`. Style the keyed containers in the existing View Checklist CSS section in `app/assets/flyover/style.css`; avoid global widget overrides. New interface copy needs Spanish and Traditional Chinese UI entries.

W3 guide content now exists in the API. Step cards use matching guide titles and check dates by rule ID. The engine step IDs and translated instructions remain in place, preserving progress, languages and prerequisite semantics. Languages without translated guide titles use their existing translated step group heading. A future full guide renderer should deliberately migrate step identity and translations together rather than replacing checklist state during a visual rearrangement. The newer handoff's decision to omit “Not verified” labels remains in force; source links stay beside facts. Booking stays on the office website.

## Verification recorded Dec 3, 2026

- `python -m ruff check .`: all checks passed.
- `python -m pytest -q`: 842 passed in 18.88s, including new navigation, grouping, immediate progress, and guide title/date regressions.
- Browser inspection: 1440px desktop and 390px phone. Checklist columns stack to 358px on the phone with no content extending past the viewport. ZIP search `95820` selects Broadway and reports one match. Both office and route calendar month arrows share the same vertical position on the phone.
- Local preview runs at `http://127.0.0.1:8510` with an isolated local API at port 8010 and synthetic demo data. No office booking or reminder was submitted. The existing port 8502 process was left running; restart that process if using it, because Streamlit caches imported source modules.
- Changes remain local for review; no push, merge or deployment was performed.
