/* QuizForge tool registry.
 *
 * One place for every tool name, icon, slug, and status. Renaming a tool is a
 * one-line change here; routes stay stable because they use `slug`.
 *
 * status: "live"     — the feature is implemented and routable
 *         "soon"     — placeholder workspace, scheduled in the phase shown
 * route:  existing top-level view to open instead of the generic workspace
 */
window.QF_TOOLS = [
  /* Learn & practise */
  { slug: "learn-anything", name: "Learn Anything", icon: "", category: "Learn", phase: 5, status: "live", hot: true, route: "learn-anything", desc: "Type any subject — languages, coding, science, music, business — and get a custom cheat sheet with key terms, worked examples, practice questions, and next steps." },
  { slug: "quizzes", name: "QuizForge Quizzes", icon: "", category: "Learn", phase: 1, status: "live", route: "create", desc: "Create, AI-generate, share, and play quizzes in study, test, practice, or adaptive mode." },
  { slug: "flashcards", name: "Flashcards", icon: "", category: "Learn", phase: 2, status: "live", route: "explore", desc: "Spaced-repetition review. Pick a community quiz in Explore, then flip cards with Again/Hard/Good/Easy scheduling, audio, and print-friendly decks." },
  { slug: "scheduled-tests", name: "Scheduled Tests", icon: "", category: "Learn", phase: 2, status: "live", route: "scheduled-tests", desc: "Opt in to a suggested quiz every two weeks, built from the Google Classroom coursework and materials you choose using read-only access." },
  { slug: "mistake-bank", name: "Mistake Bank", icon: "", category: "Learn", phase: 4, status: "live", route: "mistake-bank", desc: "Collect every missed question from your attempts, review the correct answers, and build a fresh practice quiz." },
  { slug: "past-papers", name: "Past Papers", icon: "", category: "Learn", phase: 4, status: "live", route: "past-papers", desc: "Browse past papers from 65 exam boards worldwide. Filter by region, board, subject, and year, then launch practice or open the official archive." },
  { slug: "past-paper", name: "Past Paper Analyser", icon: "", category: "Learn", phase: 4, status: "live", route: "past-paper", desc: "Paste or upload a past paper to see topic frequency, question types, likely topics, and revision priorities." },
  { slug: "snap-solve", name: "Snap & Solve", icon: "", category: "Read & research", phase: 4, status: "live", route: "snap-solve", desc: "Snap a photo or type a question to get a clear step-by-step worked solution and the key ideas behind it." },
  { slug: "mock-oral", name: "Mock Oral", icon: "", category: "Learn", phase: 4, status: "live", route: "mock-oral", desc: "Practise a viva-style oral exam: answer generated questions aloud or in writing and get rubric-based feedback." },
  { slug: "formula-sheet", name: "Formula Sheet Maker", icon: "", category: "Visual", phase: 4, status: "live", route: "formula-sheet", desc: "Build a clean, printable formula sheet for a topic, subject, and level, with notes on when to use each formula." },
  { slug: "study-lab", name: "Study Lab", icon: "", category: "Learn", phase: 3, status: "live", route: "lab", desc: "One workspace for due cards, weak questions, a focus timer, and your next best action." },
  { slug: "study-hub", name: "AuTron Study Hub", icon: "", category: "Learn", phase: 3, status: "live", route: "study-hub", desc: "One upload, every study format: drop notes, a file, or a link and launch summaries, cards, quizzes, exams, mind maps, podcasts, and tutors." },
  { slug: "horizon", name: "AuTron Horizon", icon: "", category: "Learn", phase: 3, status: "live", route: "horizon", desc: "Adaptive mastery ladder and guided worksheets across Grade 1–12 and 4 stages: First encounter, Build the rule, Mixed practice, and Fluent recall." },
  { slug: "exam-gallery", name: "AuTron Exam Gallery", icon: "", category: "Learn", phase: 3, status: "live", route: "exam-gallery", desc: "Browse 65 exam boards across 12 regions (GCSE, A-Level, IB, AP, SAT, Leaving Cert, JEE, NEET, Gaokao, HSC, WAEC, Abitur, Baccalauréat, and more) and launch worksheets, roadmaps, or tutor practice." },
  { slug: "exams", name: "Test / Examinations", icon: "", category: "Learn", phase: 3, status: "live", route: "exam", desc: "Timed mock papers with mark schemes, autosave, grading, and printable exam sheets." },
  { slug: "train-memory", name: "AuTron Train Memory", icon: "", category: "Learn", phase: 3, status: "live", route: "train", desc: "Blurt, reverse mastery, and recall-ladder drills with a live retention curve." },
  { slug: "speed-reader", name: "Speed Reader", icon: "", category: "Learn", phase: 3, status: "live", route: "speed-read", desc: "RSVP and chunked reading with a comprehension check, WPM tracking, and saved texts." },
  { slug: "pomodoro", name: "AI Pomodoro", icon: "", category: "Learn", phase: 3, status: "live", route: "pomodoro", desc: "A focus timer that adapts each block to task difficulty and your energy, with a focus coach and session log." },
  { slug: "roadmaps", name: "Study Roadmaps", icon: "", category: "Learn", phase: 3, status: "live", route: "roadmaps", desc: "A day-by-day plan from your topics and deadline that adapts to your quiz mastery." },
  { slug: "study-planner", name: "Study Planner", icon: "", category: "Learn", phase: 5, status: "live", hot: true, route: "planner", desc: "Plan tests, study sessions, revision blocks, and deadlines on a monthly calendar with weekly study-time totals and an upcoming list." },
  { slug: "dailys", name: "AuTron Dailys", icon: "", category: "Learn", phase: 3, status: "live", route: "dailys", desc: "A daily mastery curriculum built from your due cards and weak quizzes, with knowledge points, streaks, and a heatmap." },
  { slug: "arcade", name: "Arcade", icon: "", category: "Learn", phase: 3, status: "live", route: "arcade", desc: "Learning games: Match, 60-second Speed Quiz, Memory, and personal bests." },

  /* Read, write, research */
  { slug: "olearn", name: "OLearn", icon: "", category: "Read & research", phase: 3, status: "live", route: "olearn", desc: "A personalised path through any quiz: diagnose, explain, practise, then prove mastery at 80%." },
  { slug: "notes", name: "Notes", icon: "", category: "Read & research", phase: 3, status: "live", route: "notes", desc: "Markdown, LaTeX, and code notes with an AI co-writer, local library, and read-only share links." },
  { slug: "summarize", name: "Note Summarization", icon: "", category: "Read & research", phase: 3, status: "live", route: "summarize", desc: "Summarise text, files, and public URLs. Every quote is checked against the source." },
  { slug: "youtube-summarizer", name: "YouTube Summariser", icon: "", category: "Read & research", phase: 3, status: "live", route: "summarize", desc: "Paste a YouTube link to pull the transcript, extract key points, and turn it into notes, cards, or quizzes." },
  { slug: "feynman", name: "Feynman Lab", icon: "", category: "Read & research", phase: 3, status: "live", route: "feynman", desc: "Explain any topic in plain words. Get clarity, simplicity, and gap scores, jargon flags, analogies, and a rewrite guide." },
  { slug: "real-sources", name: "AuTron Real Sources", icon: "", category: "Read & research", phase: 3, status: "live", route: "real-sources", desc: "Research with real, linked sources. No fabricated citations." },
  { slug: "tutor", name: "AI Tutor", icon: "", category: "Read & research", phase: 3, status: "live", route: "tutor", desc: "Streaming chat with Socratic, gentle, or challenging modes, attachments, and deep think." },
  { slug: "visual-tutor", name: "Visual Tutor", icon: "", category: "Read & research", phase: 3, status: "live", route: "visual-tutor", desc: "A whiteboard sketch plus narration that explains any concept visually." },
  { slug: "debate", name: "Debate with/watch AI", icon: "", category: "Read & research", phase: 3, status: "live", route: "debate", desc: "Watch two AI experts argue a topic, then join a side or judge the round." },
  { slug: "time-traveler", name: "Time Traveler Interview", icon: "", category: "Read & research", phase: 3, status: "live", route: "time-traveler", desc: "Chat with historical figures, grounded in real biographies and primary sources." },
  { slug: "tone-rewriter", name: "Tone Rewriter", icon: "", category: "Read & research", phase: 3, status: "live", route: "tone-rewriter", desc: "Slide from casual to academic, with a change list and a reason for every edit." },
  { slug: "essay-feedback", name: "Essay Feedback", icon: "", category: "Read & research", phase: 3, status: "live", route: "essay-feedback", desc: "Rubric-based marking with criterion scores, strengths, fixes, and a concrete rewrite plan." },
  { slug: "lecture", name: "Lecture", icon: "", category: "Read & research", phase: 3, status: "live", route: "lecture", desc: "Live transcription and AI highlights that turn a lecture into notes, quizzes, and cards." },
  { slug: "podcast", name: "Podcast", icon: "", category: "Read & research", phase: 3, status: "live", route: "podcast", desc: "Two-host audio episodes generated from any material, saved to your library." },
  { slug: "otranslator", name: "OTranslator", icon: "", category: "Read & research", phase: 3, status: "live", route: "otranslator", desc: "Translate text and documents, plus an oral-exam mode with speech and a report." },
  { slug: "mailings", name: "AuTron Mailings", icon: "", category: "Read & research", phase: 4, status: "live", route: "mailings", desc: "Draft, schedule, and send study or class emails and weekly digests, with a local send queue." },

  /* Visual & structured */
  { slug: "mindmap", name: "AI Mindmap", icon: "", category: "Visual", phase: 3, status: "live", route: "mindmap", desc: "An expandable, exportable mind map from a topic, note, or outline." },
  { slug: "graph-maker", name: "Graph Maker", icon: "", category: "Visual", phase: 3, status: "live", route: "graph", desc: "Function and data graphs with a safe parser, CSV import, and SVG/PNG export." },
  { slug: "flowchart", name: "Flowchart Maker", icon: "", category: "Visual", phase: 3, status: "live", route: "flowchart", desc: "Drag nodes, connect steps, tidy the layout, and export SVG or PNG." },
  { slug: "whiteboard", name: "Whiteboard", icon: "", category: "Visual", phase: 3, status: "live", route: "whiteboard", desc: "A big scrollable canvas with pen, shapes, text, images, an AI teacher that draws with you, undo/redo, and PNG export." },
  { slug: "table-gen", name: "Table Gen", icon: "", category: "Visual", phase: 3, status: "live", route: "table", desc: "AI-built comparison and study tables with manual editing, CSV import, and CSV/Markdown/PNG export." },
  { slug: "presentation", name: "Presentation Gen", icon: "", category: "Visual", phase: 3, status: "live", route: "presentation", desc: "Slide decks from notes or a topic, with speaker notes, present mode, and HTML/Markdown export." },
  { slug: "surveys", name: "Survey & Questions", icon: "", category: "Visual", phase: 4, status: "live", route: "surveys", desc: "Build surveys, polls, and questionnaires; share a link, collect responses, and read the analysis." },

  /* Social, teaching, groups */
  { slug: "community", name: "Community", icon: "", category: "Social", phase: 4, status: "live", route: "community", desc: "Posts, replies, polls, media, badges, and moderation in one feed." },
  { slug: "courses", name: "Public Courses", icon: "", category: "Social", phase: 4, status: "live", route: "courses", desc: "Publish a course of quizzes and decks; enrol learners and issue certificates." },
  { slug: "study-rooms", name: "Study Rooms", icon: "", category: "Social", phase: 4, status: "live", route: "study-rooms", desc: "Co-study rooms with live chat, shared notes, a group timer, and goals." },
  { slug: "live-quiz", name: "Live Quiz", icon: "", category: "Social", phase: 4, status: "live", route: "live-quiz", desc: "Host a join-code quiz game with a live leaderboard, built for classes." },
  { slug: "classrooms", name: "Classrooms", icon: "", category: "Social", phase: 4, status: "live", route: "classrooms", desc: "Classes, join codes, assignments, attendance, and report cards." },
  { slug: "parent-portal", name: "Parent Portal", icon: "", category: "Social", phase: 4, status: "live", route: "parent-portal", desc: "Link a student, follow progress, view grades, pause access, and message teachers." },
  { slug: "academy-architect", name: "AuTron Academy Architect", icon: "", category: "Social", phase: 4, status: "live", route: "academy", desc: "Generate a full course: syllabus, lessons, quizzes, decks, and a schedule." },

  /* Utilities */
  { slug: "templates", name: "Template Hub", icon: "", category: "Utilities", phase: 3, status: "live", route: "templates", desc: "Ready-made study and business templates that open directly in Notes, Essay Feedback, Presentation Gen, or Roadmaps." },
  { slug: "calc", name: "AuTron-Calc", icon: "", category: "Utilities", phase: 3, status: "live", route: "calc", desc: "A scientific calculator with history, unit conversion, and grade target tools." },
  { slug: "filing-sorter", name: "AuTron Filing Sorter", icon: "", category: "Utilities", phase: 3, status: "live", route: "filing-sorter", desc: "Auto-sort notes, files, and quizzes into folders and tags." },
];

window.QF_TOOL_CATEGORIES = ["All", "Learn", "Read & research", "Visual", "Social", "Utilities"];
