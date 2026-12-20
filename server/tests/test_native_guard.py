import pytest
from native_data.cloud import guard


@pytest.fixture(autouse=True)
def machine(monkeypatch):
    fields = {"project/project-id": "expected", "instance/name": "assigned"}
    monkeypatch.setattr(guard, "metadata", fields.__getitem__)
    monkeypatch.setattr(guard.subprocess, "run", lambda *a, **kw: pytest.fail("unexpected command"))
    return fields


@pytest.mark.parametrize("flags", [[], ["--project", "expected"], ["--instance", "assigned"]])
def test_no_identity_fallback_even_on_matching_machine(monkeypatch, flags):
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "expected")
    monkeypatch.setenv("HOSTNAME", "assigned")
    with pytest.raises(SystemExit) as error:
        guard.main([*flags, "watch"])
    assert error.value.code == 2


@pytest.mark.parametrize("project,instance", [("", "assigned"), ("expected", ""), ("  ", "assigned"), ("expected", "\t")])
def test_empty_expectations_are_rejected_before_metadata(monkeypatch, project, instance):
    monkeypatch.setattr(guard, "metadata", lambda field: pytest.fail("unexpected metadata access"))
    with pytest.raises(ValueError, match="required"):
        guard.main(["--project", project, "--instance", instance, "watch"])


@pytest.mark.parametrize("action", [["arm", "3600"], ["run", "/bin/true"], ["watch"]])
@pytest.mark.parametrize("field", ["project/project-id", "instance/name"])
@pytest.mark.parametrize("actual", [None, "", "other"])
def test_guard_rejects_missing_empty_or_wrong_metadata(machine, action, field, actual):
    machine[field] = actual
    with pytest.raises(RuntimeError, match="not the assigned"):
        guard.main(["--project", "expected", "--instance", "assigned", *action])


def test_independent_timer_and_no_job_without_watch(monkeypatch):
    calls = []
    monkeypatch.setattr(guard.time, "time", lambda: 100)
    monkeypatch.setattr(guard.subprocess, "run", lambda argv, **kw: calls.append(argv))
    monkeypatch.setattr(guard, "active", lambda u: len(calls) == 2)
    flags = ["--project", "expected", "--instance", "assigned"]
    with pytest.raises(RuntimeError):
        guard.main([*flags, "run", "/bin/true"])
    with pytest.raises(ValueError):
        guard.main([*flags, "arm", "90"])
    guard.main([*flags, "arm", "3600"])
    assert "--on-active=3500s" in calls[0] and calls[0][-3:] == ["/sbin/shutdown", "-h", "now"]
    assert "--unit=native-data-watch.service" in calls[1]
    assert calls[1][-5:] == [*flags, "watch"]
    guard.main([*flags, "run", "/bin/true"])
    assert "--unit=native-data-job.service" in calls[2]


def test_idle_requires_both_gpu_and_job_quiet(monkeypatch):
    calls = []
    now = [0]
    monkeypatch.setattr(guard.subprocess, "run", lambda argv, **kw: calls.append(argv))
    monkeypatch.setattr(guard.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(guard.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    monkeypatch.setattr(guard, "active", lambda u: now[0] == 900)
    monkeypatch.setattr(guard, "gpu_busy", lambda: now[0] == 1800)
    guard.watch("expected", "assigned")
    assert now[0] == 3000
    assert calls[-1][-3:] == ["/sbin/shutdown", "-h", "now"]
