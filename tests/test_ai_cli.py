from types import SimpleNamespace

import pytest

from jobpilot import cli
from jobpilot.ai import AIError, Writer, template_cover_letter
from jobpilot.pipeline import run
from jobpilot.storage import Store


class FakeMessages:
    def __init__(self, stop_reason="end_turn", text="Dear Hiring Team,\nHello."):
        self.calls = []
        self.stop_reason, self.text = stop_reason, text

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text=self.text),
            ],
        )


def fake_client(**kw):
    messages = FakeMessages(**kw)
    return SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages)), messages


PROFILE = {
    "first_name": "Ada",
    "last_name": "Lovelace",
    "school": "State U",
    "major": "CS",
    "summary": "I build data tools.",
    "email": "ada@example.com",
}
JOB = {"company": "Acme", "title": "Data Intern", "location": "Remote", "description": "SQL and Python."}


def test_writer_request_shape(tmp_path):
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4")
    client, messages = fake_client()
    writer = Writer({**PROFILE, "resume_path": str(resume)}, client=client)
    assert writer.cover_letter(JOB) == "Dear Hiring Team,\nHello."
    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["fallbacks"] == "default" and call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["output_config"] == {"effort": "medium"}
    assert "temperature" not in call and "thinking" not in call
    content = call["messages"][0]["content"]
    assert content[0]["type"] == "document" and content[0]["source"]["media_type"] == "application/pdf"
    assert "Acme" in content[1]["text"] and "State U" in call["system"][0]["text"]


def test_writer_other_model_skips_fallbacks():
    client, messages = fake_client()
    Writer(PROFILE, model="claude-haiku-5-5", effort="low", client=client).answer("Why us?", JOB)
    assert "fallbacks" not in messages.calls[0] and messages.calls[0]["model"] == "claude-haiku-5-5"


def test_writer_refusal_raises():
    client, _ = fake_client(stop_reason="refusal")
    with pytest.raises(AIError):
        Writer(PROFILE, client=client).answer("Why us?", JOB)


def test_template_cover_letter():
    letter = template_cover_letter(PROFILE, JOB)
    assert "Data Intern position at Acme" in letter and "I build data tools." in letter
    assert letter.rstrip().endswith("ada@example.com")
    assert "[ADD:" in template_cover_letter({}, JOB)


@pytest.fixture
def populated(config, http, no_channels, tmp_path):
    import yaml

    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(yaml.safe_dump({k: config[k] for k in ("search", "sources", "report", "storage")}))
    with Store(config["storage"]["path"]) as store:
        run(config, store, http, send=False)
    return str(cfg_path)


def test_cli_list_mark_report(populated, capsys):
    assert cli.main(["-c", populated, "list"]) == 0
    out = capsys.readouterr().out
    assert "Data Science Intern" in out
    job_id = next(line.split()[0] for line in out.splitlines() if "Data Science Intern" in line)

    assert cli.main(["-c", populated, "mark", job_id[:5], "applied"]) == 0
    assert "applied" in capsys.readouterr().out
    cli.main(["-c", populated, "list"])
    assert "Data Science Intern" not in capsys.readouterr().out  # default list hides applied jobs
    cli.main(["-c", populated, "list", "--status", "applied"])
    assert "Data Science Intern" in capsys.readouterr().out

    assert cli.main(["-c", populated, "show", job_id]) == 0
    assert "machine learning" in capsys.readouterr().out.lower()
    assert cli.main(["-c", populated, "report"]) == 0


def test_cli_errors_are_friendly(populated, capsys):
    assert cli.main(["-c", populated, "show", "doesnotexist"]) == 2
    assert "No job with id" in capsys.readouterr().err
    assert cli.main(["-c", "missing.yaml", "list"]) == 2


def test_cli_cover_letter_template(populated, tmp_path, capsys):
    import yaml

    profile = tmp_path / "profile.yaml"
    profile.write_text(yaml.safe_dump(PROFILE))
    cli.main(["-c", populated, "list"])
    job_id = capsys.readouterr().out.splitlines()[1].split()[0]
    out_file = tmp_path / "letter.txt"
    assert (
        cli.main(
            ["-c", populated, "-p", str(profile), "cover-letter", job_id, "--no-ai", "-o", str(out_file)]
        )
        == 0
    )
    assert out_file.read_text().startswith("Dear Hiring Team,")


def test_duration_parsing():
    assert cli._duration("6h") == 21600 and cli._duration("30m") == 1800 and cli._duration("90") == 90


def test_auto_submit_refuses_example_profile(populated, tmp_path, capsys):
    import shutil
    from pathlib import Path

    import yaml

    shutil.copy(Path(__file__).parents[1] / "profile.example.yaml", tmp_path / "profile.example.yaml")
    example = yaml.safe_load((tmp_path / "profile.example.yaml").read_text())
    profile = tmp_path / "profile.yaml"
    profile.write_text(yaml.safe_dump({**example, "first_name": "Jamie", "last_name": "Rivera"}))

    code = cli.main(["-c", populated, "-p", str(profile), "apply", "--auto-submit"])
    err = capsys.readouterr().err
    assert code == 2
    assert "example email, phone, linkedin, github, school, summary" in err
    assert cli.example_leftovers({**example, **{k: "mine" for k in cli.PERSONAL_KEYS}}, profile) == []
