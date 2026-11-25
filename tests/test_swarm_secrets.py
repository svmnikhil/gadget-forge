"""The secrets store's own unit tests: the cases the acceptance test does not pin. Every file is in
tmp_path; none of these opens the real .env."""
import os
import stat

import pytest

from swarm import secrets

TOKEN = "hf_Lm2Qp8Zx4Cv6Bn0Kj3HgFd"


@pytest.fixture(autouse=True)
def never_the_real_file(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "DEFAULT_PATH", tmp_path / "default" / ".env")
    (tmp_path / "default").mkdir()


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def test_the_token_line_keeps_its_place_in_the_file(tmp_path):
    p = tmp_path / ".env"
    p.write_text("A=1\nHF_TOKEN=old\nB=2\n")
    secrets.save(TOKEN, path=p)
    assert p.read_text() == f"A=1\nHF_TOKEN={TOKEN}\nB=2\n"


def test_repeated_token_lines_become_one(tmp_path):
    p = tmp_path / ".env"
    p.write_text("HF_TOKEN=one\nA=1\nHF_TOKEN=two\n")
    assert secrets.get(path=p) == "two"
    secrets.save(TOKEN, path=p)
    assert p.read_text() == f"HF_TOKEN={TOKEN}\nA=1\n"
    secrets.clear(path=p)
    assert p.read_text() == "A=1\n"


def test_other_lines_keep_their_own_line_endings(tmp_path):
    p = tmp_path / ".env"
    p.write_bytes(b"A=1\r\n# note\r\nB=2\r\n")
    secrets.save(TOKEN, path=p)
    assert p.read_bytes() == b"A=1\r\n# note\r\nB=2\r\n" + f"HF_TOKEN={TOKEN}\n".encode()
    secrets.clear(path=p)
    assert p.read_bytes() == b"A=1\r\n# note\r\nB=2\r\n"


def test_a_value_typed_by_hand_in_quotes_is_given_without_them(tmp_path):
    p = tmp_path / ".env"
    p.write_text(f'HF_TOKEN="{TOKEN}"\n')
    assert secrets.get(path=p) == TOKEN
    p.write_text('HF_TOKEN=""\n')
    assert secrets.get(path=p) is None
    assert secrets.status(path=p) == {"set": False}


def test_the_report_is_set_and_nothing_else(tmp_path):
    p = tmp_path / ".env"
    assert secrets.status(path=p) == {"set": False}
    secrets.save(TOKEN, path=p)
    assert secrets.status(path=p) == {"set": True}


def test_clear_does_not_make_a_file_and_tightens_one_with_no_token(tmp_path):
    p = tmp_path / ".env"
    secrets.clear(path=p)
    assert not p.exists()
    p.write_text("A=1\n")
    os.chmod(p, 0o644)
    secrets.clear(path=p)
    assert p.read_text() == "A=1\n" and mode(p) == 0o600


def test_no_working_file_is_left_beside_the_env(tmp_path):
    p = tmp_path / ".env"
    secrets.save(TOKEN, path=p)
    secrets.save(TOKEN, path=p)
    secrets.clear(path=p)
    assert [f.name for f in tmp_path.iterdir() if f.is_file()] == [".env"]


@pytest.mark.parametrize("bad", [None, 7, b"hf_bytes", TOKEN + " ", TOKEN + " "])
def test_what_is_not_a_plain_token_is_refused(tmp_path, bad):
    p = tmp_path / ".env"
    with pytest.raises(ValueError):
        secrets.save(bad, path=p)
    assert not p.exists()


def test_the_default_file_is_used_when_no_path_is_given(tmp_path):
    secrets.save(TOKEN)
    assert (tmp_path / "default" / ".env").read_text() == f"HF_TOKEN={TOKEN}\n"
    assert secrets.get() == TOKEN
    secrets.clear()
    assert secrets.get() is None
