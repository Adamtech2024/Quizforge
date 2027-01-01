"""Regression tests for the AuTron/PWA/tutorial/create/past-paper UI updates."""

from pathlib import Path

from app.services import exam_catalog

ROOT = Path(__file__).resolve().parent.parent


def test_irish_exam_boards_link_to_live_sec_site():
    by_id = {board["id"]: board for board in exam_catalog.EXAM_BOARDS}
    assert by_id["leaving-cert"]["pastPapersUrl"] == "https://www.examinations.ie/"
    assert by_id["junior-cert"]["pastPapersUrl"] == "https://www.examinations.ie/"


def test_contact_and_about_include_company_details():
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    assert 'href="mailto:adam.autron@gmail.com"' in html
    assert "adam.autron@gmail.com" in html
    about = html[html.index('id="view-about"'):html.index('id="view-contact"')]
    assert "AuTron" in about
    assert "part of <b>AuTron's quiz app</b>" in about
    assert 'href="https://autron.me"' in about
    assert "visit it to explore every app we make" in about
    assert "https://autron-info.pages.dev" in about
    # Raw URLs are not shown as link text; links read naturally.
    assert "autron-info.pages.dev</a>" not in about
    assert "au-topbar" not in html
    assert "An AuTron app" not in html
    assert "coming soon" not in html


def test_voice_preview_button_and_handler_exist():
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    assert 'id="settings-voice-preview"' in html
    assert 'onclick="qfPreviewVoice()"' in html
    assert "function qfPreviewVoice()" in js
    assert "qfSpeakText('Hi! This is '" in js


def test_pwa_install_prompt_is_captured_early_and_home_button_hides_when_installed():
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    assert "window.qfDeferredInstallPrompt = e" in html
    assert 'id="home-install-btn"' in html
    assert "let qfInstallPrompt = window.qfDeferredInstallPrompt || null;" in js
    assert "function qfIsInstalledApp()" in js
    assert "function qfMarkInstalled()" in js
    assert "homeBtn.style.display = installed ? 'none' : ''" in js


def test_tutorial_finish_closes_on_last_step():
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    assert 'id="tut-next" onclick="qfTutorialNext()"' in html
    assert "function qfTutorialNext()" in js
    assert "if(qfTutIndex >= QF_TUTORIAL_STEPS.length - 1){ qfTutorialClose(); return; }" in js


def test_create_starts_empty_and_question_remove_buttons_have_x():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    reset = js[js.index("function resetCreate(){"):js.index("function editQuiz(")]
    assert "addQ();" not in reset
    assert 'aria-label="Remove question ${i+1}" title="Remove question">✕</button>' in js
    assert 'aria-label="Remove question image" title="Remove image">✕</button>' in js


def test_motion_layer_is_loaded_and_respects_reduced_motion():
    css = (ROOT / "website" / "static" / "css" / "app.css").read_text()
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    assert '/static/css/app.css?v=34' in html
    assert '/static/js/app.js?v=36' in html
    for name in (
        "auroraDrift", "btnShine", "cardIn", "correctPop", "wrongShake",
        "modalSpring", "toastSpring", "progressShine",
        "titleGlow", "orbFloat", "sweepAcross", "rippleOut", "confettiFly", "blockIn",
    ):
        assert f"@keyframes {name}" in css
    tail = css[css.index("MOTION LAYER 2"):]
    assert "@media(prefers-reduced-motion:reduce)" in tail
    assert ".lp-hero::before" in tail and ".btn-primary::after" in tail and "animation:none!important" in tail
    assert ".quiz-grid>*,.tools-grid>*" in tail
    layer3 = css[css.index("MOTION LAYER 3"):]
    assert "@media(prefers-reduced-motion:reduce)" in layer3
    assert ".lp-hero-title" in layer3 and ".qf-confetti" in layer3 and "animation:none!important" in layer3
    assert "color:transparent" not in layer3 and "-webkit-text-fill-color:transparent" not in layer3
    assert "function qfMotionLayer3()" in js
    assert "window.qfCelebrate" in js and "window.qfOnNav" in js
    assert "qf-scroll-prog" in js and "qf-ripple" in js


def test_update_sh_pulls_from_git_without_touching_sensitive_files(tmp_path):
    import os
    import shutil
    import subprocess

    script = (ROOT / "update.sh").read_text()
    assert "--source" in script and "IMPORT_MODE" in script
    assert "git fetch" in script and "git pull --ff-only" in script
    assert "git stash push" in script
    assert "git reset --hard" not in script
    assert "git clean" not in script

    git = shutil.which("git")
    if not git:
        return
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    other = tmp_path / "other"
    subprocess.run([git, "init", "--bare", str(origin)], check=True, capture_output=True)
    subprocess.run([git, "clone", str(origin), str(work)], check=True, capture_output=True, env=env)
    (work / "app.txt").write_text("v1")
    (work / ".gitignore").write_text(".env\ndata/\n")
    shutil.copy(ROOT / "update.sh", work / "update.sh")
    (work / "update.sh").chmod(0o755)
    subprocess.run([git, "add", "."], cwd=work, check=True, capture_output=True, env=env)
    subprocess.run([git, "commit", "-m", "init"], cwd=work, check=True, capture_output=True, env=env)
    branch = subprocess.run(
        [git, "branch", "--show-current"], cwd=work, check=True, capture_output=True, text=True
    ).stdout.strip()
    subprocess.run([git, "push", "origin", branch], cwd=work, check=True, capture_output=True, env=env)

    # Local sensitive state that must survive the update.
    (work / ".env").write_text("SECRET=keepme\n")
    (work / "data" / "database").mkdir(parents=True)
    db = work / "data" / "database" / "quizforge.db"
    db.write_text("sqlite-data")
    (work / "data" / "uploads").mkdir(parents=True)
    (work / "data" / "uploads" / "file.txt").write_text("upload")

    subprocess.run([git, "clone", str(origin), str(other)], check=True, capture_output=True, env=env)
    (other / "app.txt").write_text("v2")
    subprocess.run([git, "add", "."], cwd=other, check=True, capture_output=True, env=env)
    subprocess.run([git, "commit", "-m", "v2"], cwd=other, check=True, capture_output=True, env=env)
    subprocess.run([git, "push", "origin", branch], cwd=other, check=True, capture_output=True, env=env)

    # A local edit to a tracked file must be stashed, not discarded.
    (work / "app.txt").write_text("local-edit")
    res = subprocess.run([str(work / "update.sh")], cwd=work, capture_output=True, text=True, env=env)
    assert res.returncode == 0, res.stderr
    assert (work / "app.txt").read_text() == "v2"
    stashes = subprocess.run(
        [git, "stash", "list"], cwd=work, check=True, capture_output=True, text=True
    ).stdout
    assert "quizforge-pre-update-" in stashes
    assert (work / ".env").read_text() == "SECRET=keepme\n"
    assert db.read_text() == "sqlite-data"
    assert (work / "data" / "uploads" / "file.txt").read_text() == "upload"


def test_study_planner_calendar_is_wired_up():
    html = (ROOT / "website" / "templates" / "index.html").read_text()
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    css = (ROOT / "website" / "static" / "css" / "app.css").read_text()
    tools = (ROOT / "website" / "static" / "js" / "core" / "tools.js").read_text()
    assert 'id="view-planner"' in html
    assert 'id="plan-grid"' in html and 'id="plan-form"' in html and 'id="plan-upcoming"' in html
    assert 'onclick="nav(\'planner\')"' in html
    assert 'slug: "study-planner"' in tools and 'route: "planner"' in tools
    assert "else if(view==='planner')planLoad();" in js
    for fn in ("function planLoad()", "function planRender()", "function planSubmit()", "function planEdit(", "function planDelete(", "function planToggleDone(", "function planPrevMonth()", "function planNextMonth()"):
        assert fn in js
    assert "qf3_study_plan" in js
    assert ".plan-grid" in css and ".plan-day" in css and ".plan-chip.test" in css
    assert "plan-stats" in css


def test_gradient_buttons_have_solid_fallbacks():
    """2D pass strips background-images; gradient-only buttons must keep a solid fill."""
    css = (ROOT / "website" / "static" / "css" / "app.css").read_text()
    assert "SOLID BUTTON FALLBACKS" in css
    assert ".gen-btn,.next-btn{background:var(--lime);color:var(--lime-ink);border:1px solid var(--lime)}" in css
    for sel in (".pill.active{background:var(--lime)", ".avatar,.avatar-lg{background:var(--lime)",
                ".aca-mod-num{background:var(--lime)", ".trw-tone.active{background:var(--lime)"):
        assert sel in css
    assert ".gen-btn,.next-btn{background:var(--lime)" in css
