"""Pydantic request models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SignupIn(BaseModel):
    username: str = Field(min_length=2, max_length=30)
    password: str = Field(min_length=8, max_length=200)
    displayName: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=255)


class SigninIn(BaseModel):
    username: str
    password: str


class ForgotIn(BaseModel):
    email: str | None = None
    username: str | None = None


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=200)


class UpdateProfileIn(BaseModel):
    displayName: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=255)
    avatarUrl: str | None = Field(default=None, max_length=500)
    bio: str | None = Field(default=None, max_length=1000)


class ChangePasswordIn(BaseModel):
    currentPassword: str
    newPassword: str = Field(min_length=8, max_length=200)


class DeleteAccountIn(BaseModel):
    password: str


class AIGenerateIn(BaseModel):
    sources: list[dict[str, Any]] = Field(default_factory=list)
    provider: str = ""
    count: int = Field(default=10, ge=1, le=50)
    difficulty: str = "Medium"
    type: str = "Mixed"
    focus: str = "Balanced"
    tone: str = "Neutral"
    personality: str = "Standard"


class ImportIn(BaseModel):
    url: str | None = None
    text: str | None = None


class AITextIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=80_000)
    system: str = Field(default="", max_length=12_000)
    provider: str = ""
    temperature: float = Field(default=0.5, ge=0, le=2)
    max_tokens: int = Field(default=4096, ge=64, le=16_384)


class SummarizeIn(BaseModel):
    text: str = Field(default="", max_length=80_000)
    url: str = Field(default="", max_length=2000)
    length: str = Field(default="standard", max_length=20)
    style: str = Field(default="Clear and academic", max_length=80)


class MindmapIn(BaseModel):
    topic: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=80_000)
    depth: int = Field(default=3, ge=2, le=4)


class ShareNoteIn(BaseModel):
    title: str = Field(default="", max_length=160)
    content: str = Field(min_length=1, max_length=200_000)


class PresentationIn(BaseModel):
    topic: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=60_000)
    slides: int = Field(default=8, ge=3, le=20)
    style: str = Field(default="clean and academic", max_length=60)
    audience: str = Field(default="students", max_length=80)


class RoadmapIn(BaseModel):
    topic: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=60_000)
    deadline: str = Field(default="", max_length=20)
    days: int = Field(default=14, ge=3, le=60)
    hours_per_day: float = Field(default=2.0, ge=0.25, le=12)
    level: str = Field(default="standard", max_length=20)


class RewriteIn(BaseModel):
    text: str = Field(min_length=1, max_length=60_000)
    tone: str = Field(default="neutral", max_length=20)
    strength: int = Field(default=3, ge=1, le=5)
    keep_meaning: bool = True


class EssayIn(BaseModel):
    text: str = Field(min_length=1, max_length=60_000)
    question: str = Field(default="", max_length=1_000)
    level: str = Field(default="standard", max_length=40)


class FeynmanIn(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    explanation: str = Field(min_length=1, max_length=20_000)
    source: str = Field(default="", max_length=60_000)
    audience: str = Field(default="12-year-old", max_length=60)


class WorksheetIn(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    subject: str = Field(default="General", max_length=80)
    grade: str = Field(default="Grade 9", max_length=40)
    stage: int = Field(default=1, ge=1, le=4)
    count: int = Field(default=5, ge=3, le=10)
    source: str = Field(default="", max_length=40_000)


class TutorMessage(BaseModel):
    role: str = Field(default="user", max_length=20)
    content: str = Field(default="", max_length=20_000)


class TutorChatIn(BaseModel):
    messages: list[TutorMessage] = Field(default_factory=list, max_length=40)
    mode: str = Field(default="socratic", max_length=20)
    deep: bool = False
    material: str = Field(default="", max_length=60_000)


class WhiteboardAIIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    subject: str = Field(default="", max_length=100)
    context: str = Field(default="", max_length=4000)


class VisualIn(BaseModel):
    topic: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=60_000)
    style: str = Field(default="flow", max_length=20)
    steps: int = Field(default=5, ge=3, le=8)


class DebateIn(BaseModel):
    motion: str = Field(default="", max_length=300)
    text: str = Field(default="", max_length=60_000)
    rounds: int = Field(default=3, ge=1, le=5)


class InterviewIn(BaseModel):
    figure: str = Field(min_length=1, max_length=120)
    era: str = Field(default="", max_length=80)
    topic: str = Field(default="", max_length=200)
    question: str = Field(default="", max_length=4_000)
    history: list[TutorMessage] = Field(default_factory=list, max_length=30)


class SourcesIn(BaseModel):
    query: str = Field(default="", max_length=300)
    text: str = Field(default="", max_length=60_000)
    depth: str = Field(default="standard", max_length=20)
    kinds: list[str] = Field(default_factory=lambda: ["web", "academic"], max_length=4)


class FilingItem(BaseModel):
    id: str = Field(min_length=1, max_length=120)
    kind: str = Field(default="note", max_length=20)
    title: str = Field(default="", max_length=300)
    text: str = Field(default="", max_length=20_000)
    tags: list[str] = Field(default_factory=list, max_length=24)
    folder: str = Field(default="", max_length=80)


class FilingIn(BaseModel):
    items: list[FilingItem] = Field(default_factory=list, max_length=300)
    mode: str = Field(default="both", max_length=20)
    folders: list[str] = Field(default_factory=list, max_length=60)


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=30_000)
    source: str = Field(default="auto", max_length=12)
    target: str = Field(default="es", max_length=12)
    formality: str = Field(default="neutral", max_length=20)
    glossary: str = Field(default="", max_length=2_000)


class PodcastIn(BaseModel):
    topic: str = Field(default="", max_length=200)
    text: str = Field(default="", max_length=60_000)
    hosts: list[str] = Field(default_factory=lambda: ["Alex", "Sam"], max_length=2)
    minutes: int = Field(default=5, ge=1, le=20)
    style: str = Field(default="conversation", max_length=20)
    level: str = Field(default="standard", max_length=20)


class LectureIn(BaseModel):
    title: str = Field(default="", max_length=200)
    transcript: str = Field(min_length=1, max_length=60_000)
    focus: str = Field(default="", max_length=200)
    style: str = Field(default="notes", max_length=20)


# ── AuTron Mailings ──


class MailDraftIn(BaseModel):
    brief: str = Field(default="", max_length=4_000)
    tone: str = Field(default="warm", max_length=20)
    audience: str = Field(default="students", max_length=60)
    kind: str = Field(default="email", max_length=20)
    subject: str = Field(default="", max_length=200)


class MailDigestIn(BaseModel):
    period: str = Field(default="this week", max_length=40)
    audience: str = Field(default="learners", max_length=60)
    items: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    note: str = Field(default="", max_length=1_000)


class MailCampaignIn(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=60_000)
    recipients: list[str] = Field(default_factory=list, max_length=500)
    kind: str = Field(default="email", max_length=20)
    scheduledAt: str | None = Field(default=None, max_length=40)


# ── Survey & Questions ──


class SurveyQuestionIn(BaseModel):
    id: str = Field(default="", max_length=40)
    type: str = Field(default="short", max_length=20)
    prompt: str = Field(min_length=1, max_length=500)
    options: list[str] = Field(default_factory=list, max_length=40)
    required: bool = False
    scaleMin: int = Field(default=1, ge=0, le=100)
    scaleMax: int = Field(default=5, ge=1, le=100)


class SurveyIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2_000)
    questions: list[SurveyQuestionIn] = Field(default_factory=list, max_length=100)
    anonymous: bool = True


class SurveyGenerateIn(BaseModel):
    brief: str = Field(min_length=2, max_length=4_000)
    count: int = Field(default=6, ge=1, le=25)
    kinds: list[str] = Field(default_factory=list, max_length=10)


class SurveyRespondIn(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)


# ── AuTron Academy Architect / Public Courses ──


class CourseLessonIn(BaseModel):
    id: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=600)
    objectives: list[str] = Field(default_factory=list, max_length=12)
    content: str = Field(default="", max_length=20_000)
    keyTerms: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    quiz: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    minutes: int = Field(default=20, ge=1, le=600)


class CourseModuleIn(BaseModel):
    id: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=600)
    lessons: list[CourseLessonIn] = Field(default_factory=list, max_length=40)


class CourseIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4_000)
    level: str = Field(default="beginner", max_length=20)
    category: str = Field(default="", max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=24)
    modules: list[CourseModuleIn] = Field(default_factory=list, max_length=40)
    certificateEnabled: bool = True


class CourseGenerateIn(BaseModel):
    brief: str = Field(min_length=2, max_length=4_000)
    level: str = Field(default="beginner", max_length=20)
    modules: int = Field(default=4, ge=1, le=12)
    lessonsPerModule: int = Field(default=3, ge=1, le=10)
    category: str = Field(default="", max_length=60)


class AcademyLessonIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    courseTitle: str = Field(default="", max_length=200)
    level: str = Field(default="beginner", max_length=20)
    objectives: list[str] = Field(default_factory=list, max_length=12)


class CourseEnrollIn(BaseModel):
    name: str = Field(default="", max_length=80)


class CourseProgressIn(BaseModel):
    token: str = Field(min_length=4, max_length=64)
    lessonId: str = Field(min_length=1, max_length=40)
    done: bool = True


class CourseCertificateIn(BaseModel):
    token: str = Field(min_length=4, max_length=64)
    name: str = Field(default="", max_length=80)


# ───────────────────────── Patch 15: classrooms ─────────────────────────


class ClassroomIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    subject: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=4_000)


class ClassroomPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    subject: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=4_000)
    status: str | None = Field(default=None, max_length=20)


class ClassroomJoinIn(BaseModel):
    code: str = Field(min_length=3, max_length=20)


class ClassroomMemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class ClassroomAssignmentIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    instructions: str = Field(default="", max_length=8_000)
    quizId: str | None = Field(default=None, max_length=80)
    due: str | None = Field(default=None, max_length=40)
    points: int = Field(default=100, ge=0, le=10_000)


class ClassroomSubmitIn(BaseModel):
    score: float | None = Field(default=None, ge=0, le=1_000_000)
    total: float | None = Field(default=None, ge=0, le=1_000_000)
    note: str = Field(default="", max_length=2_000)


class ClassroomGradeIn(BaseModel):
    memberId: int = Field(ge=1)
    score: float | None = Field(default=None, ge=0, le=1_000_000)
    total: float | None = Field(default=None, ge=0, le=1_000_000)
    feedback: str = Field(default="", max_length=4_000)
    status: str = Field(default="graded", max_length=20)


class AttendanceRowIn(BaseModel):
    memberId: int = Field(ge=1)
    status: str = Field(default="present", max_length=20)
    note: str = Field(default="", max_length=200)


class AttendanceIn(BaseModel):
    day: str = Field(min_length=8, max_length=40)
    records: list[AttendanceRowIn] = Field(default_factory=list, max_length=500)


# ──────────────────────── Patch 15: parent portal ─────────────────────────


class ParentLinkCodeIn(BaseModel):
    code: str = Field(min_length=3, max_length=20)


class ParentLinkStatusIn(BaseModel):
    status: str = Field(min_length=3, max_length=20)


class ParentMessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=4_000)


# ────────────────────────── Patch 16: community ──────────────────────────


class CommunityPostIn(BaseModel):
    kind: str = Field(default="text", max_length=20)
    title: str = Field(default="", max_length=200)
    body: str = Field(default="", max_length=20_000)
    tags: list[str] = Field(default_factory=list, max_length=8)
    linkUrl: str = Field(default="", max_length=500)
    imageUrl: str = Field(default="", max_length=500)
    pollOptions: list[str] = Field(default_factory=list, max_length=6)


class CommunityPostPatchIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=20_000)
    tags: list[str] | None = Field(default=None, max_length=8)
    linkUrl: str | None = Field(default=None, max_length=500)
    imageUrl: str | None = Field(default=None, max_length=500)


class CommunityReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=10_000)
    parentId: int | None = Field(default=None, ge=1)


class CommunityVoteIn(BaseModel):
    optionIndex: int = Field(ge=0, le=5)


class CommunityReportIn(BaseModel):
    targetType: str = Field(default="post", max_length=10)
    targetId: str = Field(min_length=1, max_length=80)
    reason: str = Field(default="other", max_length=40)
    note: str = Field(default="", max_length=1_000)


class CommunityModerationIn(BaseModel):
    action: str = Field(min_length=3, max_length=20)


# ───────────────────────── Patch 17: study rooms ─────────────────────────


class StudyRoomIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    topic: str = Field(default="", max_length=240)


class StudyRoomPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    topic: str | None = Field(default=None, max_length=240)
    status: str | None = Field(default=None, max_length=20)


class StudyRoomJoinIn(BaseModel):
    code: str = Field(min_length=3, max_length=20)


class StudyRoomMessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=2_000)


class StudyRoomNotesIn(BaseModel):
    notes: str = Field(default="", max_length=40_000)


class StudyRoomTaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class StudyRoomTaskPatchIn(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    done: bool | None = None


class StudyRoomTimerIn(BaseModel):
    action: str = Field(min_length=3, max_length=20)
    seconds: int | None = Field(default=None, ge=30, le=7_200)


# ───────────────────────── Patch 17: live quiz ───────────────────────────


class LiveSessionIn(BaseModel):
    quizId: str | None = Field(default=None, max_length=80)
    title: str = Field(default="", max_length=200)
    questions: list[dict] = Field(default_factory=list, max_length=200)
    questionSeconds: int = Field(default=20, ge=5, le=300)


class LiveSessionPatchIn(BaseModel):
    questionSeconds: int = Field(ge=5, le=300)


class LiveJoinIn(BaseModel):
    code: str = Field(min_length=3, max_length=20)
    name: str = Field(default="", max_length=80)
    playerToken: str = Field(default="", max_length=80)


class LiveAnswerIn(BaseModel):
    playerToken: str = Field(min_length=8, max_length=80)
    questionIndex: int = Field(ge=0, le=500)
    choice: int | str | list[int] | None = None


# ───────────────────── Phase 4: learning tools ─────────────────────


class PastPaperIn(BaseModel):
    text: str = Field(min_length=20, max_length=80_000)
    subject: str = Field(default="", max_length=100)
    board: str = Field(default="", max_length=100)
    year: str = Field(default="", max_length=20)


class SnapSolveIn(BaseModel):
    text: str = Field(default="", max_length=12_000)
    image: str = Field(default="", max_length=12_000_000)
    mime: str = Field(default="image/jpeg", max_length=80)
    subject: str = Field(default="", max_length=100)


class MockOralIn(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    subject: str = Field(default="", max_length=100)
    level: str = Field(default="standard", max_length=40)
    count: int = Field(default=5, ge=1, le=10)


class MockOralGradeIn(BaseModel):
    topic: str = Field(default="", max_length=200)
    question: str = Field(min_length=1, max_length=1_000)
    answer: str = Field(min_length=1, max_length=12_000)
    keyPoints: list[str] = Field(default_factory=list, max_length=12)


class FormulaSheetIn(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    subject: str = Field(default="", max_length=100)
    level: str = Field(default="standard", max_length=40)
    text: str = Field(default="", max_length=30_000)


class LearnAnythingIn(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    subject: str = Field(default="", max_length=100)
    level: str = Field(default="beginner", max_length=40)
    goal: str = Field(default="", max_length=300)
