# AI Data Policy

## Scope

These are requirements for the AI integration.
The Day 1 smoke test sends one fixed synthetic request.
Passing that test does not verify privacy or guardrail enforcement
throughout the application.

## Never include in model input

- Real student names.
- Real student IDs (`student_id`). Use synthetic IDs in tests.
- Passport numbers, real SEVIS IDs, or SSN numbers.
- Passport, visa, I-20, or other personal document files or images.
- Personal email addresses, phone numbers, or home addresses.
- Payment details, passwords, API keys, or other credentials.

API keys are used only for API authentication, never as prompt content.

## Minimum necessary context

When needed for a specific feature, model input may include:

- School identifier, state, visa category, and relevant dates.
- Whether a student has an SSN, never the SSN itself.
- Self-reported readiness checkboxes.
- Task IDs, engine-computed task states, and missing prerequisites.
- Rule text, source references, and verification status.

Remove identifying information from free-text requests before sending them.
If safe processing is uncertain, ask the user to rephrase without personal data.

## Product requirements

- Do not accept document uploads.
- Readiness is self-reported, not document verification.
- The rule engine determines task status; the AI explains and drafts.
- Preserve unverified labels and never invent requirements or citations.
- Refer immigration-status and work-authorization questions to the DSO
  or official sources instead of giving definitive answers.
- Email drafts use placeholders such as [YOUR NAME].
- Users complete and send emails themselves.
- Do not send emails or persist email drafts in the application.

## Smoke test

Run manually from the repository root:

    uv run --locked python scripts/smoke_test_openai.py

The test reads credentials and model settings from environment variables,
falling back to the local .env file. Existing environment variables take precedence.
The tested model is gpt-6-luna with reasoning effort set to none.
It uses a synthetic request, store=False, a 30-second timeout,
zero automatic retries, and a 200-token output limit.
It prints the parsed result or error identifiers, never the API key.
It makes a paid API request and must not run automatically in CI.
Test labels do not define the final workflow task IDs.

## Secrets

Keep .env and secret backups out of Git.
Use deployment secret settings for hosted credentials.
Revoke exposed keys and update local or deployment configuration.

## Talk to the office (`POST /handoff`)

Added on branch hayley/profile-improvements (2026-12-02). Until now the model only picked a
task ID. This feature lets it write text, within these limits:

- **What the model writes:** up to two follow-up questions in the student's own language
  (only when the office could not answer without them), and the student's own points
  rewritten as polite English, each with a translation back so the student can check it.
- **What plain code writes:** the greeting, who the student is, the office, the thanks, the
  email subject and layout, and the placeholders `[Your name]` and `[Your student ID]`.
- **Any language** is accepted here (the intent mapper still refuses unsupported languages).
- **Never sent to the model:** high-risk questions (immigration status, work authorization)
  get one fixed English line asking to speak with a DSO; text with a self-introduction
  (“my name is”, “我叫”…) or numbers, emails or IDs is refused with a request to leave them
  out. Names and IDs are only ever placeholders the student fills in on their own screen.
- **No added facts:** the instructions forbid adding requirements, documents, fees, dates or
  facts the student didn't write; an output containing a number is discarded.
- `store=False`, no retries, 30-second timeout, 900 output tokens. With no `OPENAI_API_KEY`
  or `OPENAI_MODEL`, the API answers in demo mode: English text and suggested questions only.
- The student's sign-in email can be added to the email signature on their screen (Profile
  switch); it is never sent to the API or the model.

Limitation: name detection is pattern-based. A name typed in another script without an
introduction phrase may not be caught, so the page tells students not to type names.
