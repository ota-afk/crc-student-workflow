"""Shape of ENG's rules file (data/rules/rules.json) and how to load it (STU-D02-BE).

docs/contract.md, section "The rules file", is the written version of these models.
"""

from datetime import date, time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import guides_path, rules_path
from .contract import (
    DmvGoal,
    EnrollmentTerm,
    Priority,
    RegistrationPriority,
    StudentType,
    TaskCategory,
)

# extra='forbid': an unknown key (a typo like "timming") is an error, not silently ignored.
STRICT = ConfigDict(extra="forbid")

# school_id of ENG's generic F-1 check-in rules, used when a school has no rule of its own.
GENERIC = "_generic"


class Timing(BaseModel):
    """Proposed: blocks a task until `days` after a date in the student's profile."""

    model_config = STRICT

    # "from" is a Python keyword, so the field is called from_ and read from the JSON key "from".
    from_: Literal["arrival_date"] = Field(alias="from")
    # ge=0: a negative wait makes no sense, so it fails loudly.
    days: int = Field(ge=0)


class Deadline(BaseModel):
    """A due date worked out from a date in the student's profile (STU-D07-due-dates).

    From enrollment_date, for the selected term (docs/sources.md): enrolled on or before
    `cutoff` → due on `due_if_by_cutoff`; enrolled later → due `days_after` days after
    enrolling. From program_start_date: due `days_after` days after the program start date
    on the Form I-20, for the `student_type` named (None = every student).
    """

    model_config = STRICT

    from_: Literal["enrollment_date", "program_start_date"] = Field(alias="from")
    term: EnrollmentTerm | None = None
    student_type: StudentType | None = None
    cutoff: date | None = None
    due_if_by_cutoff: date | None = None
    days_after: int = Field(ge=0)

    @model_validator(mode="after")
    def _cutoff_goes_with_enrollment(self) -> "Deadline":
        has_cutoff = self.cutoff is not None and self.due_if_by_cutoff is not None
        if self.from_ == "enrollment_date" and not has_cutoff:
            raise ValueError("an enrollment_date deadline needs cutoff and due_if_by_cutoff")
        if self.from_ == "program_start_date" and (self.cutoff or self.due_if_by_cutoff
                                                    or self.term):
            raise ValueError("a program_start_date deadline takes no cutoff or term")
        return self


class RegistrationPeriod(BaseModel):
    model_config = STRICT

    starts_on: date
    ends_on: date | None = None

    @model_validator(mode="after")
    def _dates_are_in_order(self) -> "RegistrationPeriod":
        if self.ends_on is not None and self.starts_on > self.ends_on:
            raise ValueError("registration period ends before it starts")
        return self


class RegistrationSchedule(BaseModel):
    model_config = STRICT

    term: EnrollmentTerm
    periods: dict[RegistrationPriority, RegistrationPeriod]


class Rule(BaseModel):
    model_config = STRICT

    rule_id: str
    statement: str
    layer: Literal["federal", "california", "school"]
    school_id: str | None = None
    # Required on purpose: a missing flag must never quietly mean "not high risk".
    high_risk: bool
    verification_status: Literal["verified", "needs_verification"]
    # None = not recorded yet. Such a rule can only be needs_verification (checked below).
    source_url: str | None = None
    evidence: str | None = None
    last_checked: date | None = None
    last_verified: date | None = None
    verified_by: str | None = None
    second_checker: str | None = None
    second_check_date: date | None = None
    # None = the Day 4 source checker has not looked at this page yet.
    changed: bool | None = None
    # None = this rule never blocks a task on its own.
    timing: Timing | None = None
    # None = this rule sets no deadline. A deadline never blocks a task; it's shown with it.
    deadline: Deadline | None = None
    registration: RegistrationSchedule | None = None

    @model_validator(mode="after")
    def _school_id_matches_layer(self) -> "Rule":
        # The plan: school rules name a school (or "_generic"); federal and california use null.
        if self.layer == "school":
            if not self.school_id or not self.school_id.strip():
                raise ValueError(f"school rule {self.rule_id} needs a school_id")
            self.school_id = self.school_id.strip()
        elif self.school_id is not None:
            raise ValueError(
                f"{self.layer} rule {self.rule_id} must have school_id null"
            )
        return self

    @model_validator(mode="after")
    def _verified_needs_evidence(self) -> "Rule":
        # The plan: a rule changes to verified only when all of its evidence is filled in.
        if self.verification_status == "verified":
            evidence = {
                "source_url": self.source_url,
                "evidence": self.evidence,
                "last_verified": self.last_verified,
                "verified_by": self.verified_by,
                "second_checker": self.second_checker,
            }
            missing = [
                name
                for name, value in evidence.items()
                if not value or (isinstance(value, str) and not value.strip())
            ]
            if missing:
                raise ValueError(
                    f"rule {self.rule_id} is verified but missing: {', '.join(missing)}"
                )
            first = " ".join(self.verified_by.split()).casefold()
            second = " ".join(self.second_checker.split()).casefold()
            if first == second:
                raise ValueError(f"rule {self.rule_id} needs two different checkers")
        return self


class CitedText(BaseModel):
    """One visit-details fact and the rule it comes from, so its source travels with it."""

    model_config = STRICT

    text: str = Field(min_length=1)
    rule_id: str


# The field order of BeforeYouGo, used for the response and its citations. The two list
# fields hold several facts; the other five hold one fact or None.
VISIT_FIELDS = (
    "required_documents",
    "fees",
    "hours",
    "appointment_rules",
    "phone",
    "official_url",
    "warnings",
)
LIST_FIELDS = ("required_documents", "warnings")
SINGLE_FIELDS = tuple(f for f in VISIT_FIELDS if f not in LIST_FIELDS)


class RuleBeforeYouGo(BaseModel):
    """Visit details as ENG writes them: the response's BeforeYouGo, with every fact cited."""

    model_config = STRICT

    required_documents: list[CitedText] = []
    fees: CitedText | None = None
    hours: CitedText | None = None
    appointment_rules: CitedText | None = None
    phone: CitedText | None = None
    official_url: CitedText | None = None
    warnings: list[CitedText] = []

    @model_validator(mode="after")
    def _no_repeated_facts(self) -> "RuleBeforeYouGo":
        # The same fact twice in one list is a copy-paste slip; say so instead of showing it twice.
        for field in LIST_FIELDS:
            seen: set[tuple[str, str]] = set()
            for fact in getattr(self, field):
                key = (fact.text, fact.rule_id)
                if key in seen:
                    raise ValueError(f"before_you_go.{field} repeats a fact: {fact.text!r}")
                seen.add(key)
        return self

    def facts(self) -> list[tuple[str, CitedText]]:
        """Every fact with its field name, in field order; [] = nothing filled in."""
        found: list[tuple[str, CitedText]] = []
        for field in VISIT_FIELDS:
            value = getattr(self, field)
            # A list field holds several facts, the others one fact or None.
            items = value if isinstance(value, list) else [value] if value else []
            found += [(field, item) for item in items]
        return found


Weekday = Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class OpeningHours(BaseModel):
    """One day's published opening hours at one office, exactly as the source gives them."""

    model_config = STRICT

    day: Weekday
    open: time
    close: time
    mode: Literal["in_person", "phone", "virtual"]
    # What the source says about appointments. "unknown" unless the page says so.
    appointment: Literal["required", "walk_in", "either", "unknown"] = "unknown"

    @model_validator(mode="after")
    def _opens_before_it_closes(self) -> "OpeningHours":
        if not self.open < self.close:
            raise ValueError(f"{self.day}: open {self.open} is not before close {self.close}")
        return self


class Closure(BaseModel):
    model_config = STRICT

    date: date
    note: str = Field(min_length=1)
    # The page that lists this closure, when it isn't the office's own page (an academic
    # calendar, DMV's holiday list). None = the office's source_url.
    source_url: str | None = None


class Office(BaseModel):
    """An office a task sends the student to, with its published hours and their source.

    Hours are facts like any rule: they carry their source, the exact quoted evidence and a
    verification state, and stay "needs_verification" until a second person checks them.
    """

    model_config = STRICT

    office_id: str
    name: str
    # The school whose students this office is for (CRC's offices, and the DMV/SSA offices
    # nearest CRC). None = for every student. Scoping drops it for other schools' students.
    school_id: str | None = None
    address: str | None = None
    timezone: Literal["America/Los_Angeles"] = "America/Los_Angeles"
    # The dates the source says these hours apply to. None = the source gives no range
    # (today's hours, seen on retrieved_on), so they may not match the workflow's date.
    valid_from: date | None = None
    valid_to: date | None = None
    period_note: str = Field(min_length=1)
    # None = the source publishes no hours for this office. Never filled in with a guess.
    weekly_hours: list[OpeningHours] | None = None
    closures: list[Closure] = []
    source_url: str
    evidence: str = Field(min_length=1)  # the source's exact words for the hours
    retrieved_on: date
    verification_status: Literal["verified", "needs_verification"]
    checked_by: str
    second_checker: str | None = None
    second_check_date: date | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _range_is_in_order(self) -> "Office":
        if self.valid_from and self.valid_to and self.valid_from > self.valid_to:
            raise ValueError(f"office {self.office_id}: valid_from is after valid_to")
        if self.verification_status == "verified" and not self.second_checker:
            raise ValueError(f"office {self.office_id}: verified needs a second checker")
        return self


class TaskStep(BaseModel):
    """One small step inside a task, from a cited rule: what to prepare, book or do."""

    model_config = STRICT

    # Stable within its task, so a ticked step stays ticked when the workflow is rebuilt.
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    kind: Literal["prepare", "book", "do"]
    text: str = Field(min_length=1)
    rule_id: str


class AppliesIf(BaseModel):
    """Profile answers a task depends on. Each field given must match; None = any answer.

    A list names the answers that show the task. null in a list stands for "not answered",
    so a task every student used to see keeps showing until the student says otherwise.
    """

    model_config = STRICT

    student_type: list[StudentType | None] | None = Field(default=None, min_length=1)
    has_ssn: list[bool] | None = Field(default=None, min_length=1)
    has_campus_job: list[bool | None] | None = Field(default=None, min_length=1)
    dmv_goal: list[DmvGoal | None] | None = Field(default=None, min_length=1)

    def matches(self, profile) -> bool:
        return all(
            getattr(profile, field) in allowed
            for field in type(self).model_fields
            if (allowed := getattr(self, field)) is not None
        )


class RuleTask(BaseModel):
    """A task as ENG writes it. The engine turns it into a contract Task with a status."""

    model_config = STRICT

    id: str
    title: str
    priority: Priority
    # None = not grouped yet; the route then shows no category label.
    category: TaskCategory | None = None
    prerequisites: list[str] = []
    # min_length=1: every task needs a source. Unfinished research still cites a rule,
    # marked needs_verification, so it shows as "Not verified" instead of looking sourced.
    rule_ids: list[str] = Field(min_length=1)
    # None = no visit details for this task yet. Never a reason to call it "ready".
    before_you_go: RuleBeforeYouGo | None = None
    # The offices this task sends the student to (office_id in RulesFile.offices).
    offices: list[str] = []
    # None = every student sees this task.
    applies_if: AppliesIf | None = None
    # The task's small steps, in order; [] = none written yet (never "nothing to do").
    steps: list[TaskStep] = []


class GuideDocument(BaseModel):
    """A document a guide step names, explained in plain words (W3)."""

    model_config = STRICT

    name: str = Field(min_length=1)
    meaning: str = Field(min_length=1)
    where_to_get: str = Field(min_length=1)


class GuideStep(BaseModel):
    """One step of a task's guide. rule_id is its source: no step without one (W3)."""

    model_config = STRICT

    title: str = Field(min_length=1)
    instructions: str = Field(min_length=1)
    # None = this step names no document.
    document: GuideDocument | None = None
    next_step: str = Field(min_length=1)
    rule_id: str = Field(min_length=1)


class RuleGuide(BaseModel):
    """A task's step-by-step guide, from data/guides/<task_id>.json (W3)."""

    model_config = STRICT

    task_id: str
    steps: list[GuideStep] = Field(min_length=1)


class RulesFile(BaseModel):
    model_config = STRICT

    tasks: list[RuleTask]
    rules: list[Rule]
    # [] = no office hours researched yet; tasks then simply have no offices.
    offices: list[Office] = []

    @model_validator(mode="after")
    def _ids_are_consistent(self) -> "RulesFile":
        task_ids = _unique([t.id for t in self.tasks], "task")
        rule_ids = _unique([r.rule_id for r in self.rules], "rule")
        for task in self.tasks:
            for prerequisite in task.prerequisites:
                if prerequisite not in task_ids:
                    raise ValueError(
                        f"task {task.id} needs unknown task {prerequisite}"
                    )
            for rule_id in task.rule_ids:
                if rule_id not in rule_ids:
                    raise ValueError(f"task {task.id} cites unknown rule {rule_id}")
            _unique([step.id for step in task.steps], f"step in task {task.id}")
            for step in task.steps:
                if step.rule_id not in rule_ids:
                    raise ValueError(f"task {task.id} step {step.id} cites unknown rule "
                                     f"{step.rule_id}")
            # A visit-details fact must point at a real rule, or its source would be missing.
            for field, fact in task.before_you_go.facts() if task.before_you_go else []:
                if fact.rule_id not in rule_ids:
                    raise ValueError(
                        f"task {task.id} before_you_go.{field} cites unknown rule "
                        f"{fact.rule_id}"
                    )
        office_ids = _unique([o.office_id for o in self.offices], "office")
        for task in self.tasks:
            for office_id in task.offices:
                if office_id not in office_ids:
                    raise ValueError(f"task {task.id} names unknown office {office_id}")
        _reject_loops(self.tasks)
        return self

    def office(self, office_id: str) -> "Office":
        return next(o for o in self.offices if o.office_id == office_id)

    def task(self, task_id: str) -> RuleTask:
        return next(t for t in self.tasks if t.id == task_id)

    def rule(self, rule_id: str) -> Rule:
        return next(r for r in self.rules if r.rule_id == rule_id)


def _unique(ids: list[str], kind: str) -> set[str]:
    seen: set[str] = set()
    for item in ids:
        if item in seen:
            raise ValueError(f"duplicate {kind} id {item}")
        seen.add(item)
    return seen


def _reject_loops(tasks: list[RuleTask]) -> None:
    """Fail if prerequisites go in a circle (A needs B, B needs A): no task could ever start."""
    needs = {t.id: t.prerequisites for t in tasks}
    done: set[str] = set()  # tasks already checked, so each is walked only once

    def walk(task_id: str, path: list[str]) -> None:
        if task_id in path:
            loop = " -> ".join([*path[path.index(task_id) :], task_id])
            raise ValueError(f"prerequisite loop: {loop}")
        if task_id in done:
            return
        for prerequisite in needs[task_id]:
            walk(prerequisite, [*path, task_id])
        done.add(task_id)

    for task_id in needs:
        walk(task_id, [])


def applicable_rules(
    rules: RulesFile, task: RuleTask, school_id: str | None
) -> list[Rule]:
    """The rules of one task that apply to this school, in the order the task cites them.

    Federal and California rules always apply. For school rules, the school's own rule
    replaces the generic one, but only for this task: a task the school has not covered
    keeps its generic steps. An empty list means the task does not apply to this school.
    """
    cited = [rules.rule(rule_id) for rule_id in task.rule_ids]
    # None or "_generic" = no school picked, so only generic school rules can apply.
    has_own = school_id not in (None, GENERIC) and any(
        r.layer == "school" and r.school_id == school_id for r in cited
    )
    scope = school_id if has_own else GENERIC
    # Another school's rule never applies here; it is skipped, not substituted.
    return [r for r in cited if r.layer != "school" or r.school_id == scope]


def applicable_facts(
    rules: RulesFile, task: RuleTask, school_id: str | None
) -> list[tuple[str, CitedText]]:
    """The visit-details facts of one task that apply to this school; [] = none.

    Federal and California facts always apply. A school fact applies only if it is the
    student's own school's, or a _generic fact while this task uses the generic steps, so
    one school's phone number or office never reaches a student at another school. A task
    with no school rules at all uses the generic steps for everyone, so its _generic facts
    are shown to every student (and keep school_verified false, like any generic step).
    """
    if task.before_you_go is None:
        return []
    own_school = school_id not in (None, GENERIC)
    # Same choice as applicable_rules: the task uses the generic steps unless the student
    # has a real school AND the task's own rule list has a rule for that school.
    task_uses_generic = not own_school or not any(
        r.layer == "school" and r.school_id == school_id
        for r in (rules.rule(rule_id) for rule_id in task.rule_ids)
    )
    kept = []
    for field, fact in task.before_you_go.facts():
        rule = rules.rule(fact.rule_id)
        if (
            rule.layer != "school"
            or (own_school and rule.school_id == school_id)
            or (rule.school_id == GENERIC and task_uses_generic)
        ):
            kept.append((field, fact))
    return kept


def applicable_steps(rules: RulesFile, task: RuleTask, school_id: str | None) -> list[TaskStep]:
    """The task's steps that apply to this school, chosen exactly like applicable_facts: a
    school step only for that school's students, a _generic one while the task uses the
    generic steps, every federal or California step for everyone."""
    own_school = school_id not in (None, GENERIC)
    task_uses_generic = not own_school or not any(
        r.layer == "school" and r.school_id == school_id
        for r in (rules.rule(rule_id) for rule_id in task.rule_ids)
    )
    kept = []
    for step in task.steps:
        rule = rules.rule(step.rule_id)
        if (
            rule.layer != "school"
            or (own_school and rule.school_id == school_id)
            or (rule.school_id == GENERIC and task_uses_generic)
        ):
            kept.append(step)
    return kept


def load_rules(path: Path | None = None) -> RulesFile:
    # None = use RULES_PATH (default data/rules/rules.json), read fresh on every call.
    source = path or rules_path()
    return RulesFile.model_validate_json(source.read_text(encoding="utf-8"))


def load_guides(rules: RulesFile, folder: Path | None = None) -> dict[str, RuleGuide]:
    """Every guide in the folder, by task id, checked against the rules file (W3)."""
    # None = use GUIDES_PATH (default data/guides), read fresh on every call like the rules.
    folder = folder or guides_path()
    task_ids = {task.id for task in rules.tasks}
    guides = {}
    for path in sorted(folder.glob("*.json")):
        guide = RuleGuide.model_validate_json(path.read_text(encoding="utf-8"))
        # The file name is the task id, so a guide can't be filed under the wrong task.
        if path.stem != guide.task_id:
            raise ValueError(f"{path.name} holds the guide for {guide.task_id}")
        if guide.task_id not in task_ids:
            raise ValueError(f"guide {path.name} is for unknown task {guide.task_id}")
        task = rules.task(guide.task_id)
        # Only rules the task already cites (its own, its visit details' or its checklist
        # steps', the same set the engine uses): the step's source is then one the team
        # already checked for this task.
        facts = task.before_you_go.facts() if task.before_you_go else []
        cited = (set(task.rule_ids) | {fact.rule_id for _field, fact in facts}
                 | {step.rule_id for step in task.steps})
        for number, step in enumerate(guide.steps, 1):
            if step.rule_id not in cited:
                raise ValueError(
                    f"guide {path.name} step {number} cites {step.rule_id}, which task "
                    f"{task.id} does not cite"
                )
        guides[guide.task_id] = guide
    return guides
