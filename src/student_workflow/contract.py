"""Shared API shapes; missing verification is always explicit rather than inferred."""

from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

# extra='forbid': an unknown key in a request (a typo like 'completed_task') is a 422, not ignored.
STRICT = ConfigDict(extra='forbid')

# The demo has eight tasks. Leave room to grow while bounding untrusted progress lists.
MAX_PROGRESS_TASKS = 1000
MAX_ASSISTANT_QUESTION_CHARS = 500

Status = Literal['Blocked', 'Ready', 'In Progress', 'Completed']
Priority = Literal['Required', 'Recommended', 'Optional']
# What a task is about, for its label on the route (School, Immigration, DMV, Bank, SSN & work).
TaskCategory = Literal['school', 'immigration', 'dmv', 'bank', 'ssn_work']
EnrollmentTerm = Literal['fall_2026', 'spring_2027']
# 'new' = an initial F-1 student just admitted to the U.S.; 'transfer' = a SEVIS transfer
# from another U.S. school. None = not answered; the workflow then treats it as 'new'.
StudentType = Literal['new', 'transfer']
# What the student wants from DMV. None = not answered (the ID card steps, as before).
DmvGoal = Literal['id_card', 'driver_license']
RegistrationPriority = Literal[
    '0', '0.5', '0.75', '1', '1.1', '1.2', '1.3', '1.4', '2', '3',
    'open_by_appointment', 'open',
]


class NextAction(BaseModel):
    task_id: str
    text: str


class Blocker(BaseModel):
    type: Literal['timing', 'missing_prerequisite', 'document']
    rule_id: str
    unlocks_on: date | None = None
    verification_status: Literal['verified', 'needs_verification']
    explanation: str


class Citation(BaseModel):
    """Where one before-you-go fact comes from, so FE can label it "Not verified"."""

    field: Literal[
        'required_documents', 'fees', 'hours', 'appointment_rules', 'phone',
        'official_url', 'warnings',
    ]
    text: str
    rule_id: str
    verification_status: Literal['verified', 'needs_verification']


class BeforeYouGo(BaseModel):
    required_documents: list[str] = []
    fees: str | None = None
    hours: str | None = None
    appointment_rules: str | None = None
    phone: str | None = None
    official_url: str | None = None
    warnings: list[str] = []
    # Added beside the strings (not replacing them), so dashboards that read the strings keep
    # working. [] = no per-fact source supplied (the mock), so every fact counts as unverified.
    citations: list[Citation] = []


class Source(BaseModel):
    rule_id: str
    url: str | None = None
    last_verified: date | None = None
    verification_status: Literal['verified', 'needs_verification'] | None = None


class OfficeHoursWindow(BaseModel):
    day: str
    open: time
    close: time
    mode: Literal['in_person', 'phone', 'virtual']
    appointment: Literal['required', 'walk_in', 'either', 'unknown'] = 'unknown'


class OfficeClosure(BaseModel):
    date: date
    note: str
    source_url: str | None = None


class TaskOffice(BaseModel):
    """An office this task sends the student to, with its published hours (rules file)."""

    office_id: str
    name: str
    address: str | None = None
    timezone: str = 'America/Los_Angeles'
    period_note: str
    # True = the source's dates cover the workflow's as_of; False = they don't;
    # None = the source gives no dates (current hours), so they may not match as_of.
    in_effect: bool | None = None
    # The dates the source says these hours apply to; None = it gives none.
    valid_from: date | None = None
    valid_to: date | None = None
    # None = the source publishes no hours for this office.
    weekly_hours: list[OfficeHoursWindow] | None = None
    closures: list[OfficeClosure] = []
    source_url: str
    evidence: str
    retrieved_on: date
    verification_status: Literal['verified', 'needs_verification']
    notes: str | None = None


class TaskDue(BaseModel):
    """When a task is due, worked out from a rule's deadline and the profile."""

    # None = can't be worked out yet; `needs` says which profile date is missing.
    due_on: date | None = None
    needs: Literal['enrollment_date', 'enrollment_term', 'program_start_date'] | None = None
    rule_id: str
    verification_status: Literal['verified', 'needs_verification']
    # True = as_of is after due_on. None when due_on is unknown.
    past_due: bool | None = None


class RegistrationWindow(BaseModel):
    term: EnrollmentTerm
    priority: RegistrationPriority | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    needs: Literal['enrollment_priority', 'published_period'] | None = None
    rule_id: str
    source_url: str | None = None
    verification_status: Literal['verified', 'needs_verification']


class GuideDocument(BaseModel):
    name: str
    meaning: str
    where_to_get: str


class GuideStep(BaseModel):
    """One guide step, with its source copied from the rule it cites (W3)."""

    title: str
    instructions: str
    # None = this step names no document.
    document: GuideDocument | None = None
    next_step: str
    rule_id: str
    # None = the rule has no URL or check date recorded yet; it is then needs_verification.
    source_url: str | None = None
    last_checked: date | None = None
    # Copied from the rule, so an unverified step stays labelled "Not verified".
    verification_status: Literal['verified', 'needs_verification']


class Guide(BaseModel):
    steps: list[GuideStep]


class TaskStep(BaseModel):
    """One small step of a task: what to prepare, book or do, with the rule it comes from."""

    id: str
    kind: Literal['prepare', 'book', 'do']
    text: str
    rule_id: str
    verification_status: Literal['verified', 'needs_verification']


class Task(BaseModel):
    id: str
    title: str
    status: Status
    priority: Priority
    # None = no category on file for this task.
    category: TaskCategory | None = None
    prerequisites: list[str] = []
    missing_prerequisites: list[str] = []
    next_action: NextAction | None = None
    blockers: list[Blocker] = []
    before_you_go: BeforeYouGo | None = None
    sources: list[Source] = []
    # [] = no office researched for this task (not "no office needed").
    offices: list[TaskOffice] = []
    # None = no deadline applies (or the task is completed).
    due: TaskDue | None = None
    registration_window: RegistrationWindow | None = None
    # None = no guide written for this task yet, or not one for this student's school.
    guide: Guide | None = None
    # The task's small steps, in order; [] = none on file for this student's school.
    steps: list[TaskStep] = []
    # True = the student left this step out (profile.skipped_tasks). Its status is still
    # worked out, so adding it back shows the right one; progress does not count it.
    skipped: bool = False


class StudentProfile(BaseModel):
    # The dashboard sends back the profile it received, so a strict model costs it nothing.
    model_config = STRICT

    student_id: str
    institution: str
    visa_type: str
    arrival_date: date
    has_ssn: bool
    completed_tasks: list[str] = Field(default_factory=list, max_length=MAX_PROGRESS_TASKS)
    # Tasks whose office the student has written to ("Resolve blocker"); shown as In Progress.
    awaiting_reply: list[str] = Field(default_factory=list, max_length=MAX_PROGRESS_TASKS)
    # Recommended or Optional tasks the student chose to leave out (never Required ones).
    skipped_tasks: list[str] = Field(default_factory=list, max_length=MAX_PROGRESS_TASKS)
    school_id: str | None = None
    school_verified: bool = False
    # None = not given. Only used to work out enrollment-based deadlines (CRC fees).
    enrollment_date: date | None = None
    enrollment_term: EnrollmentTerm | None = None
    enrollment_priority: RegistrationPriority | None = None
    # Profile questions that choose steps and deadlines. None = not answered.
    # The program start date printed on the Form I-20: the check-in deadline counts from it.
    program_start_date: date | None = None
    student_type: StudentType | None = None
    # An on-campus job or job offer: what makes an F-1 student eligible for an SSN.
    has_campus_job: bool | None = None
    dmv_goal: DmvGoal | None = None


class Workflow(BaseModel):
    schema_version: str
    is_mock: bool = False
    as_of: date
    student_profile: StudentProfile
    workflow: list[Task]


class WorkflowRequest(BaseModel):
    """Body of POST /workflow and both task actions: the server stores nothing between calls."""

    model_config = STRICT

    # None = not sent, so the API uses today's date in California (see docs/contract.md).
    as_of: date | None = None
    student_profile: StudentProfile


class AssistantProfile(BaseModel):
    """The workflow inputs needed for an answer, without a student identifier."""

    model_config = STRICT

    institution: str
    visa_type: str
    arrival_date: date
    has_ssn: bool
    school_id: str | None = None
    completed_tasks: list[str] = Field(default_factory=list, max_length=MAX_PROGRESS_TASKS)
    awaiting_reply: list[str] = Field(default_factory=list, max_length=MAX_PROGRESS_TASKS)
    skipped_tasks: list[str] = Field(default_factory=list, max_length=MAX_PROGRESS_TASKS)
    # Accepted so a profile from a workflow response can be sent back as-is (deadlines only).
    enrollment_date: date | None = None
    enrollment_term: EnrollmentTerm | None = None
    enrollment_priority: RegistrationPriority | None = None
    program_start_date: date | None = None
    student_type: StudentType | None = None
    has_campus_job: bool | None = None
    dmv_goal: DmvGoal | None = None


# Where in Flyover the question was asked. A display hint only; see docs/contract.md.
PageContext = Literal['journey', 'readiness', 'airshow']


class AssistantRequest(BaseModel):
    model_config = STRICT

    question: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_ASSISTANT_QUESTION_CHARS
        ),
    ]
    task_id: str | None = None
    as_of: date
    # None = the caller didn't say (older clients): the answer is unchanged.
    page_context: PageContext | None = None
    student_profile: AssistantProfile


class HandoffAnswer(BaseModel):
    """A follow-up question the handoff asked, and the student's answer to it."""

    model_config = STRICT

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    answer: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class HandoffRequest(BaseModel):
    """POST /handoff: what the student wants to ask an office, in any language."""

    model_config = STRICT

    task_id: str
    as_of: date
    student_profile: AssistantProfile
    office: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    message: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ''
    presets: list[Annotated[str, StringConstraints(max_length=200)]] = Field(
        default_factory=list, max_length=6)
    answers: list[HandoffAnswer] = Field(default_factory=list, max_length=4)


class AnswerSource(BaseModel):
    model_config = STRICT

    rule_id: str
    url: str | None
    last_verified: date | None
    verification_status: Literal['verified', 'needs_verification', 're-checking']


class AssistantAnswer(BaseModel):
    model_config = STRICT

    answer: str = Field(min_length=1)
    steps: list[str]
    sources: list[AnswerSource]
    verified: bool = Field(strict=True)
    contact: str | None
    task_id: str | None
    is_mock: bool = Field(strict=True)


class ReminderRequest(BaseModel):
    """POST /notifications/reminders: schedule one reminder email (docs/contract.md)."""

    model_config = STRICT

    recipient: str = Field(min_length=3, max_length=254)
    # Literal[True]: the student must have ticked "Email me this reminder"; false is a 422.
    consent: Literal[True]
    # The dashboard's own ID for this request, sent to the provider as an idempotency key so
    # a retried request never schedules a second email (kept 24 hours by the provider).
    operation_id: str = Field(min_length=1, max_length=256, pattern=r'^[A-Za-z0-9._:-]+$')
    task_id: str
    # AwareDatetime: a time without a timezone is ambiguous, so it's rejected (422).
    send_at: AwareDatetime
    as_of: date
    student_profile: AssistantProfile


class ReminderResult(BaseModel):
    reminder_id: str
    status: Literal['scheduled', 'cancelled']
    task_id: str | None = None
    send_at: datetime | None = None


class ReminderStatus(BaseModel):
    """GET /notifications/reminders/{id}: what the email service last did with it."""

    reminder_id: str
    # Resend's last_event (scheduled, sent, delivered, bounced, failed, ...) or 'unknown'.
    provider_status: str


class EmailDraft(BaseModel):
    """A placeholder draft for the student to review and send."""

    subject: str
    body: str


class ResolveResult(BaseModel):
    """Answer of POST /tasks/{task_id}/resolve."""

    workflow: Workflow
    email_draft: EmailDraft | None = None
