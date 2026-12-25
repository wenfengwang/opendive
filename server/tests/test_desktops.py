import pytest
from closed_loop.tasks import TASKS

from desktops import desktop as desktops
from desktops import isolation

container = pytest.mark.container
ISOLATED = {"status": "NoNewPrivs:\t1\nSeccomp:\t2\n" + "\n".join(f"{name}:\t0000000000000000" for name in isolation.CAPABILITIES), "interfaces": ["lo"], "read_only": True}


@pytest.mark.parametrize("change, found", [
    ({}, []),
    ({"interfaces": ["lo", "eth0"]}, ["a network"]),
    ({"status": ISOLATED["status"].replace("CapBnd:\t0000000000000000", "CapBnd:\t0000000000000001")}, ["capabilities"]),
    ({"status": ISOLATED["status"].replace("NoNewPrivs:\t1", "NoNewPrivs:\t0")}, ["a way to gain privileges"]),
    ({"status": ISOLATED["status"].replace("Seccomp:\t2", "Seccomp:\t0")}, ["unfiltered system calls"]),
    ({"read_only": False}, ["a writable root"]),
])
def test_every_missing_restriction_is_noticed(change, found):
    assert isolation.gaps(**ISOLATED | change) == found


def test_a_desktop_does_not_start_outside_a_container():
    with pytest.raises(SystemExit, match="a desktop does not start with .*a writable root"):
        isolation.check()


@container
@pytest.mark.parametrize("flag, found", [("--cap-drop=all", "capabilities"), ("--security-opt=no-new-privileges", "a way to gain privileges"), ("--read-only", "a writable root")])
def test_a_container_that_lacks_a_restriction_does_not_start(monkeypatch, flag, found):
    monkeypatch.setattr(desktops, "ISOLATION", [f for f in desktops.ISOLATION if f != flag])
    with pytest.raises(RuntimeError, match=f"a desktop does not start with {found}\n$"):
        desktops.Desktop(TASKS["form_send_en"].app)
