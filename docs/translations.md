# Site language (English, 繁體中文, Español)

Students choose the language with 🌐 in the header, on the first screen or in Settings. The
choice is kept for the session and in the address (`?lang=zh-Hant`, `?lang=es`), so a reload
keeps it. English is the default.

## How it works

- `src/student_workflow/flyover_i18n.py`: `t('English text', name=value)` returns the text in
  the chosen language. The English text is the key, so anything not translated yet stays
  English.
- `src/student_workflow/i18n/<code>.json`: `"ui"` maps English to the translation; `"tasks"`
  holds the task titles and small steps we wrote ourselves (by task id and step id).
- Dates use the language's own format (`short_day`, `long_day`, `weekday`, `month_year`).

## What is never translated

Official rule text stays in English: rule statements and evidence, notes and closures copied
from an office's page, document names from a rule, blocker explanations and next actions from
the API, and anything a student typed. Readers act on these, and the English source is the
authority. Every translated page says "Translated by AI. The English version is the official
one, and official rule text stays in English."

## Adding or changing text

1. Wrap new interface text in `t(...)`; put values in `{placeholders}`, never in the key.
2. Add the English text and its translation to both JSON files.
3. Run `tests/test_i18n.py`: it fails if a key is missing, a placeholder differs, or a task or
   step in `data/rules/rules.json` has no translation.

The first translations were written by AI (Claude). A native speaker should review them before
students rely on them.

Not translated yet (phase 2): Talk to the office, AI Help, the tutorial, Updates and credits,
and the reminder emails.
