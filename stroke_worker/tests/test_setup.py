import hashlib
import json

import httpx
import pytest

from vhrs_strokes import config, numbered, weights
from vhrs_strokes.__main__ import main
from vhrs_strokes.config import KEY_VARIABLE, ConfigError

GOOD = {"backend_url": "https://be.test/", "name": "gpu-1"}


def write(tmp_path, data):
    p = tmp_path / "worker.json"
    p.write_text(json.dumps(data))
    return p


def test_the_settings_are_read_and_the_key_is_not_shown(tmp_path):
    cfg = config.load(write(tmp_path, GOOD), {KEY_VARIABLE: "secret"})
    assert cfg.backend_url == "https://be.test" and cfg.key == "secret" and "secret" not in repr(cfg)
    assert config.load(write(tmp_path, {**GOOD, "backend_url": "http://127.0.0.1:8000"}), {KEY_VARIABLE: "k"})


@pytest.mark.parametrize("change", [{"backend_url": "http://be.test"}, {"backend_url": ""}, {"key": "x"}, {"name": "a b"},
                                    {"poll_s": 0}, {"poll_s": "soon"}, {"heartbeat_s": 600}])
def test_wrong_settings_are_refused(tmp_path, change):
    with pytest.raises(ConfigError):
        config.load(write(tmp_path, {**GOOD, **change}), {KEY_VARIABLE: "k"})


def test_a_computer_without_settings_or_key_takes_no_jobs(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv(KEY_VARIABLE, raising=False)
    assert main(["run", "--config", str(tmp_path / "none.json")]) == 1
    assert main(["run", "--config", str(write(tmp_path, GOOD))]) == 1
    assert "not found" in (err := capsys.readouterr().err) and KEY_VARIABLE in err


def serve(files, asked):
    def handler(request):
        asked.append(request.url.path)
        return httpx.Response(200, content=files[request.url.path.split(weights.REVISION + "/")[1]])
    return httpx.MockTransport(handler)


def test_download_checks_and_does_not_fetch_twice(tmp_path, monkeypatch):
    files = {"a.pb": b"one", "variables/b": b"two"}
    monkeypatch.setattr(weights, "FILES", {k: (len(v), hashlib.sha256(v).hexdigest()) for k, v in files.items()})
    asked = []
    for _ in range(2):
        weights.download(tmp_path, transport=serve(files, asked), say=lambda _: None)
    weights.check(tmp_path)
    assert len(asked) == 2 and all(weights.REVISION in p for p in asked)


def test_a_changed_file_is_never_used(tmp_path, monkeypatch):
    monkeypatch.setattr(weights, "FILES", {"a.pb": (3, hashlib.sha256(b"one").hexdigest())})
    with pytest.raises(weights.WeightsError):
        weights.download(tmp_path, transport=serve({"a.pb": b"two"}, []), say=lambda _: None)
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(weights.WeightsError):
        weights.check(tmp_path)


def test_numbered_picture():
    page = {"strokes": [{"word": "w1", "points": [[10, 10], [20, 10]]}, {"word": "w2", "points": [[30, 10], [30, 20]]}]}
    whole, one = numbered.draw(page), numbered.draw(page, ["w1"])
    assert whole.shape[1] > one.shape[1] and (one < 100).any()
    assert numbered.draw({"strokes": []}).shape == (60, 200, 3)
