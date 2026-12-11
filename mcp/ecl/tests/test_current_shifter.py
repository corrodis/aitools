"""ecl_current_shifter -- who is signed in to the shift; no network."""

from __future__ import annotations

from ecl_mcp import server


def E(i, who, form, ts, category="Shift"):
    return {"id": i, "author": who, "form": form, "timestamp": ts,
            "category": category, "url": f"u{i}"}


def test_latest_start_without_end():
    es = [E(1, "vbharatw", "Start Shift", "12/10/2026 18:18:11"),
          E(2, "vbharatw", "End Shift ", "12/11/2026 00:22:05"),
          E(3, "gkim1", "begin_shift", "12/11/2026 07:58:26")]
    out = server.current_shifter(es, "fnal.gov")
    assert out["username"] == "gkim1" and out["email"] == "gkim1@fnal.gov" and out["entry_id"] == 3
    assert out["started"] == "12/11/2026 07:58:26" and out["url"] == "u3"


def test_nobody_on_shift():
    es = [E(1, "a", "Start Shift", "12/10/2026 18:18:11"), E(2, "a", "End Shift", "12/11/2026 00:22:05")]
    out = server.current_shifter(es, "fnal.gov")
    assert out["username"] is None and out["reason"]


def test_unparseable_and_authorless_skipped():
    es = [E(1, "a", "Start Shift", "garbage"), E(2, None, "Start Shift", "12/11/2026 01:00:00")]
    assert server.current_shifter(es, "fnal.gov")["username"] is None


class FakeECL:
    def __init__(self, found):
        self.found, self.kwargs = found, None

    def search(self, **kwargs):
        self.kwargs = kwargs
        return self.found


def test_tool_matches_subcategory_end_shift(monkeypatch):
    found = [E(1, "a", "Start Shift", "12/10/2026 18:00:00"),
             E(2, "a", "End Shift ", "12/11/2026 00:22:05", category="Shift/Shift summary"),
             E(3, "b", "Start Shift", "12/11/2026 07:00:00"),
             E(4, "c", "Start Shift", "12/11/2026 08:00:00", category="Other")]
    fake = FakeECL(found)
    monkeypatch.setattr(server, "_ecl_instance", fake)
    monkeypatch.setenv("ECL_SHIFT_EMAIL_DOMAIN", "example.org")
    out = server.current_shifter_tool()
    assert out["username"] == "b" and out["email"] == "b@example.org"
    assert fake.kwargs["after"] == "24hours" and fake.kwargs["limit"] == 300
    assert not fake.kwargs.get("category")


def test_subcategory_end_closes_shift(monkeypatch):
    found = [E(1, "a", "Start Shift", "12/10/2026 18:00:00"),
             E(2, "a", "End Shift ", "12/11/2026 00:22:05", category="Shift/Shift summary")]
    monkeypatch.setattr(server, "_ecl_instance", FakeECL(found))
    assert server.current_shifter_tool()["username"] is None
