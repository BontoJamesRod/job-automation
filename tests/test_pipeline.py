import json

import pytest

from jobpilot import notify as notify_mod
from jobpilot.pipeline import run, summary
from jobpilot.storage import Store
from tests.conftest import FakeHttp


@pytest.fixture
def store(config):
    with Store(config["storage"]["path"]) as s:
        yield s


def test_full_run_end_to_end(config, store, http, no_channels, monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/webhook")
    monkeypatch.setenv("DASHBOARD_URL", "https://me.github.io/jobs/")

    result = run(config, store, http)

    titles = {r["title"] for r in store.query()}
    assert "Software Engineering Intern, Summer 2027" in titles  # greenhouse
    assert "Data Science Intern" in titles  # lever
    assert "Software Engineer, New Grad" in titles  # ashby
    assert "Hardware Engineering Intern" in titles  # workday (30+ day old one dropped)
    assert "Product Development AI Intern" in titles  # simplify
    assert "Junior Backend Engineer" in titles  # remoteok (Worldwide is unknown-ish but remote)
    assert "Senior Software Engineer" not in titles
    assert "Quant Intern" not in titles  # London
    assert "Werkstudent Software (Intern)" not in titles  # Berlin
    assert result.new == len(titles) == result.matched

    # One Discord digest with the best jobs and a dashboard link
    [(url, kwargs)] = [p for p in http.posts if "discord" in p[0]]
    content = kwargs["json"]["content"]
    assert f"{result.new} new job matches" in content and "https://me.github.io/jobs/" in content
    assert result.channels == {"discord": "ok"}

    # Dashboard + exports
    site = config["report"]["output_dir"]
    html = open(f"{site}/index.html", encoding="utf-8").read()
    assert "Data Science Intern" in html and "/*__DATA__*/null" not in html
    data = json.load(open(f"{site}/jobs.json", encoding="utf-8"))
    assert len(data["jobs"]) == result.new
    assert open(f"{site}/jobs.csv", encoding="utf-8").read().startswith("id,score,title")
    assert "greenhouse" in summary(result)


def test_second_run_only_notifies_new_jobs(config, store, no_channels, monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/x")
    first = FakeHttp()
    run(config, store, first)
    assert any("slack" in u for u, _ in first.posts)

    second = FakeHttp()
    result = run(config, store, second)
    assert result.new == 0
    assert not any("slack" in u for u, _ in second.posts)


def test_digest_is_capped(config, store, http, no_channels, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "c")
    config["notify"]["max_jobs"] = 2
    result = run(config, store, http)
    [(url, kwargs)] = [p for p in http.posts if "telegram" in p[0]]
    text = kwargs["json"]["text"]
    assert f"{result.new} new job matches (top 2 shown)" in text
    assert text.count("<a href=") == 2
    assert all(r["notified"] for r in store.query())  # whole batch marked, so nothing resurfaces later


def test_no_notify_flag(config, store, http, no_channels, monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/webhook")
    run(config, store, http, send=False)
    assert not any("discord" in u for u, _ in http.posts)
    assert not any(r["notified"] for r in store.query())


def test_failed_channel_does_not_break_run(config, store, no_channels, monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/secret-token")

    class Boom(FakeHttp):
        def post(self, url, **kwargs):
            raise RuntimeError(f"failed posting to {url}")

    result = run(config, store, Boom())
    assert result.channels == {"discord": "failed (RuntimeError)"}  # secret URL never echoed
    assert result.new > 0
    assert not any(r["notified"] for r in store.query())  # retried on the next run


def test_backlog_is_sent_once_a_channel_is_configured(config, store, no_channels, monkeypatch):
    first = run(config, store, FakeHttp())  # e.g. the first GitHub Actions run, before adding a webhook
    assert first.channels == {} and not any(r["notified"] for r in store.query())

    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/webhook")
    http = FakeHttp()
    second = run(config, store, http)
    assert second.new == 0  # nothing new on the boards...
    [(url, kwargs)] = [p for p in http.posts if "discord" in p[0]]
    assert f"{first.matched} new job matches" in kwargs["json"]["content"]  # ...but you still get them
    assert all(r["notified"] for r in store.query())


def test_store_status_and_prefix_lookup(config, store, http, no_channels):
    run(config, store, http)
    row = store.query(limit=1)[0]
    updated = store.set_status(row["id"][:6], "applied", note="sent")
    assert updated["status"] == "applied" and updated["notes"] == "sent"
    assert store.counts()["applied"] == 1
    with pytest.raises(ValueError):
        store.set_status(row["id"], "bogus")
    with pytest.raises(KeyError):
        store.get("zzzz")


def test_email_digest(monkeypatch):
    monkeypatch.setenv("EMAIL_TO", "me@example.com")
    monkeypatch.setenv("SMTP_USERNAME", "bot@example.com")
    jobs = [
        {
            "title": "Intern <script>",
            "company": "A&B",
            "location": "Remote",
            "posted_at": None,
            "score": 7,
            "reasons": ["skills: python"],
            "url": "https://x.com/1",
        }
    ]
    msg = notify_mod.build_email(jobs, 3, "https://dash")
    assert msg["Subject"] == "3 new job matches (top 1 shown)"
    html = msg.get_body(("html",)).get_content()
    assert "Intern &lt;script&gt;" in html and "A&amp;B" in html and "https://dash" in html


def test_chunking_respects_limits():
    lines = [f"line {i} " + "x" * 90 for i in range(100)]
    chunks = notify_mod._chunks(lines, 1900)
    assert all(len(c) <= 1900 for c in chunks) and sum(c.count("line ") for c in chunks) == 100


@pytest.fixture
def clock(monkeypatch):
    """Each run starts a minute later, as real runs (hours apart) would."""
    from datetime import timedelta

    import jobpilot.pipeline as pipeline
    from jobpilot.util import utcnow

    ticks = iter(range(1, 1000))
    monkeypatch.setattr(pipeline, "utcnow", lambda: utcnow() + timedelta(minutes=next(ticks)))


def test_jobs_that_stop_matching_drop_out(config, store, no_channels, clock):
    run(config, store, FakeHttp())
    assert "Data Science Intern" in {r["title"] for r in store.open_jobs(3)}

    config["search"]["exclude_title"] = ["senior", "data"]  # you change config.yaml
    run(config, store, FakeHttp())
    titles = {r["title"] for r in store.open_jobs(3)}
    assert "Data Science Intern" not in titles
    assert "Software Engineering Intern, Summer 2027" in titles
    html = open(f"{config['report']['output_dir']}/index.html", encoding="utf-8").read()
    assert "Data Science Intern" not in html


def test_jobs_from_a_failed_source_stay_visible(config, store, no_channels, clock):
    run(config, store, FakeHttp())
    routes = dict(FakeHttp().routes)
    del routes["api.lever.co"]  # Lever is down for this run
    run(config, store, FakeHttp(routes))
    assert "Data Science Intern" in {r["title"] for r in store.open_jobs(3)}


class FakeSMTP:
    instances: list = []

    def __init__(self, host, port, **kwargs):
        self.host, self.port, self.logins, self.sent, self.tls = host, port, [], [], False
        FakeSMTP.instances.append(self)

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        if password == "wrong":
            import smtplib

            raise smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
        self.logins.append((user, password))

    def send_message(self, msg):
        self.sent.append(msg)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.instances = []
    monkeypatch.setattr(notify_mod.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(notify_mod.smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP


JOBS = [
    {
        "title": "Firmware Intern",
        "company": "Acme",
        "location": "Austin, TX",
        "posted_at": None,
        "score": 9,
        "reasons": [],
        "url": "https://x.com/1",
    }
]


def test_email_needs_only_address_and_app_password(no_channels, monkeypatch, fake_smtp):
    monkeypatch.setenv("EMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("EMAIL_APP_PASSWORD", "abcd efgh ijkl mnop")  # Google shows it with spaces
    assert notify_mod.configured_channels() == ["email"]
    assert notify_mod.notify(JOBS, 1, FakeHttp()) == {"email": "ok"}
    [smtp] = fake_smtp.instances
    assert (smtp.host, smtp.port, smtp.tls) == ("smtp.gmail.com", 587, True)
    assert smtp.logins == [("me@gmail.com", "abcdefghijklmnop")]
    assert smtp.sent[0]["To"] == "me@gmail.com" and "Firmware Intern" in smtp.sent[0].as_string()


def test_email_other_providers_and_overrides(no_channels, monkeypatch, fake_smtp):
    monkeypatch.setenv("EMAIL_ADDRESS", "me@yahoo.com")
    monkeypatch.setenv("EMAIL_APP_PASSWORD", "pw")
    monkeypatch.setenv("EMAIL_TO", "other@school.edu")
    notify_mod.notify(JOBS, 1, FakeHttp())
    [smtp] = fake_smtp.instances
    assert (smtp.host, smtp.port, smtp.tls) == ("smtp.mail.yahoo.com", 465, False)
    assert smtp.sent[0]["To"] == "other@school.edu"

    monkeypatch.setenv("EMAIL_ADDRESS", "me@unknown-provider.org")
    assert notify_mod.configured_channels() == []  # needs SMTP_HOST for unknown providers
    monkeypatch.setenv("SMTP_HOST", "mail.unknown-provider.org")
    assert notify_mod.configured_channels() == ["email"]


def test_email_wrong_password_gets_a_hint(no_channels, monkeypatch, fake_smtp):
    monkeypatch.setenv("EMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setenv("EMAIL_APP_PASSWORD", "wrong")
    result = notify_mod.notify(JOBS, 1, FakeHttp())
    assert "use an app password" in result["email"]


@pytest.fixture
def in_github_actions(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_test")
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/jobsitory")
    monkeypatch.setenv("GITHUB_REPOSITORY_OWNER", "someone")


def test_github_alerts_need_no_setup(config, store, no_channels, in_github_actions):
    previous = [
        {
            "url": "https://api.github.com/repos/someone/jobsitory/issues/7",
            "title": "🎯 3 new job matches",
            "user": {"login": "github-actions[bot]"},
        },
        {
            "url": "https://api.github.com/repos/someone/jobsitory/issues/8",
            "title": "🎯 a human's issue",
            "user": {"login": "someone"},
        },
    ]
    http = FakeHttp({**FakeHttp().routes, "api.github.com/repos/someone/jobsitory/issues": previous})
    config["notify"]["max_jobs"] = 3
    result = run(config, store, http)

    assert result.channels == {"github": "ok"}
    [(url, kwargs)] = [p for p in http.posts if "api.github.com" in p[0]]
    assert url == "https://api.github.com/repos/someone/jobsitory/issues"
    assert kwargs["headers"]["Authorization"] == "Bearer ghs_test"
    body = kwargs["json"]["body"]
    assert body.startswith("@someone ") and body.count("](https://") == 3
    assert f"…and {result.new - 3} more" in body
    assert kwargs["json"]["title"] == f"🎯 {result.new} new job matches (top 3 shown)"
    # only the bot's previous digest is closed, never a person's issue
    assert [u for u, _ in http.patches] == ["https://api.github.com/repos/someone/jobsitory/issues/7"]
    assert all(r["notified"] for r in store.query())


def test_github_alerts_step_aside_for_other_channels(no_channels, in_github_actions, monkeypatch):
    assert notify_mod.configured_channels() == ["github"]
    monkeypatch.setenv("EMAIL_ADDRESS", "me@gmail.com")
    assert notify_mod.configured_channels() == ["email"]
    monkeypatch.setenv("NOTIFY_GITHUB", "true")
    assert notify_mod.configured_channels() == ["email", "github"]
    monkeypatch.setenv("NOTIFY_GITHUB", "false")
    monkeypatch.delenv("EMAIL_ADDRESS")
    assert notify_mod.configured_channels() == []
    monkeypatch.delenv("NOTIFY_GITHUB")
    monkeypatch.delenv("GITHUB_TOKEN")  # e.g. running locally: no GitHub alerts
    assert notify_mod.configured_channels() == []
