"""slack-mcp tests with a fake Slack client -- no network."""

from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

from slack_mcp import server as S


# -- pure helpers ----------------------------------------------------------

def test_allowlist_parsing(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_CHANNELS", "#mu2e-shift, C0123456789 test_llm")
    assert S.allowlist() == ["mu2e-shift", "C0123456789", "test_llm"]
    monkeypatch.setenv("SLACK_MCP_CHANNELS", "")
    assert S.allowlist() == []


def test_parse_time_forms():
    now = time.time()
    assert abs((now - S.parse_time("24h")) - 86400) < 5
    assert abs((now - S.parse_time("-7d")) - 7 * 86400) < 5
    assert abs((now - S.parse_time("now-30m")) - 1800) < 5
    assert S.parse_time(1700000000) == 1700000000.0
    assert S.parse_time("1700000000000") == 1700000000.0  # ms
    assert S.parse_time("2026-10-05T12:00:00+00:00") == 1791201600.0
    assert abs(S.parse_time(None) - (now - 86400)) < 5  # default: 24h ago
    with pytest.raises(ValueError):
        S.parse_time("yesterday")


def test_render_text_resolves_markup():
    names = {"U1": "Alice", "U2": "Bob"}
    out = S.render_text("<@U1> see <#C9|mu2e-shift> and <https://x.y/z|the log> or <https://a.b> &lt;ok&gt; <!here>",
                        lambda uid: names.get(uid, uid))
    assert out == "@Alice see #mu2e-shift and the log (https://x.y/z) or https://a.b <ok> @here"


def test_permalink():
    assert S.permalink("https://mu2e.slack.com/", "C1", "1791227465.254249") == \
        "https://mu2e.slack.com/archives/C1/p1791227465254249"
    assert S.permalink("https://mu2e.slack.com", "C1", "1791227470.1", "1791227465.254249").endswith(
        "?thread_ts=1791227465.254249&cid=C1")


# -- reader with a fake client -------------------------------------------

class _SlackError(Exception):
    def __init__(self, error, needed=None):
        super().__init__(error)
        self.response = {"error": error, **({"needed": needed} if needed else {})}


class FakeClient:
    def __init__(self):
        self.calls = []
        self.channels = [
            {"id": "C0000000001", "name": "mu2e-shift", "is_private": False, "topic": {"value": "shift"}, "purpose": {"value": ""}, "num_members": 40},
            {"id": "G0000000002", "name": "test_llm", "is_private": True, "topic": {"value": ""}, "purpose": {"value": "tests"}, "num_members": 3},
            {"id": "C0000000003", "name": "secret", "is_private": False, "topic": {"value": ""}, "purpose": {"value": ""}, "num_members": 9},
        ]
        self.history_rows = [
            {"ts": "100.000001", "user": "U1", "text": "run 125037 started <@U2>", "reply_count": 2},
            {"ts": "200.000002", "user": "U2", "text": "BR corruption again", "thread_ts": "200.000002", "reactions": [{"name": "eyes", "count": 2}]},
            {"ts": "150.000003", "bot_id": "B1", "username": "watchdog", "text": "report", "subtype": "bot_message"},
        ]

    def auth_test(self):
        return {"user": "mu2eshifterbot", "user_id": "UB", "team": "Mu2e", "url": "https://mu2e.slack.com/"}

    def conversations_list(self, types, limit, cursor, exclude_archived):
        self.calls.append(("list", types))
        return {"channels": [c for c in self.channels if c["is_private"] == (types == "private_channel")],
                "response_metadata": {"next_cursor": ""}}

    def conversations_info(self, channel):
        return {"channel": next(c for c in self.channels if c["id"] == channel)}

    def users_info(self, user):
        return {"user": {"real_name": {"U1": "Alice", "U2": "Bob"}[user]}}

    def users_lookupByEmail(self, email):
        self.calls.append(("lookup", email))
        if email == "gkim1@fnal.gov":
            return {"user": {"id": "U123", "name": "gkim1", "real_name": "", "profile": {"display_name": ""}}}
        if email == "noscope@fnal.gov":
            raise _SlackError("missing_scope", needed="users:read.email")
        raise _SlackError("users_not_found")

    def conversations_history(self, channel, oldest, limit, cursor, latest=None):
        self.calls.append(("history", channel, oldest, latest, limit))
        rows = [r for r in self.history_rows if float(r["ts"]) >= float(oldest)]
        return {"messages": rows[:limit], "has_more": False}

    def conversations_replies(self, channel, ts, limit, cursor):
        self.calls.append(("replies", channel, ts))
        return {"messages": [{"ts": ts, "user": "U1", "text": "parent"},
                             {"ts": "101.0", "user": "U2", "text": "reply 1", "thread_ts": ts},
                             {"ts": "102.0", "user": "U2", "text": "reply 2", "thread_ts": ts}], "has_more": False}

    def chat_postMessage(self, channel, text, thread_ts=None, **options):
        self.calls.append(("post", channel, text, thread_ts, options))
        return {"ts": f"{900 + len([c for c in self.calls if c[0] == 'post'])}.000001"}

    def chat_delete(self, channel, ts):
        self.calls.append(("delete", channel, ts))
        if ts == "100.000001":
            raise RuntimeError("cant_delete_message")
        return {"ok": True}


@pytest.fixture
def reader(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_CHANNELS", "mu2e-shift,G0000000002")
    r = S.SlackReader(client=FakeClient())
    monkeypatch.setattr(S, "_reader", r)
    return r


def test_list_channels_only_allowlisted(reader):
    chans = S.list_channels()
    assert [c["name"] for c in chans] == ["mu2e-shift", "test_llm"]
    assert chans[0]["topic"] == "shift" and chans[1]["is_private"]
    assert not any(c["name"] == "secret" for c in chans)


def test_resolve_refuses_non_allowlisted(reader):
    assert reader.resolve("#mu2e-shift")["id"] == "C0000000001"
    assert reader.resolve("G0000000002")["name"] == "test_llm"
    with pytest.raises(ValueError) as e:
        reader.resolve("secret")
    assert "#mu2e-shift (C0000000001)" in str(e.value) and "#secret is not readable" in str(e.value)
    with pytest.raises(ValueError) as e:
        reader.resolve("C0000000003")  # by id either — and the id is named in the message
    assert "#secret (C0000000003) is not readable" in str(e.value)


def test_read_channel_formats_and_orders(reader):
    out = S.read_channel("mu2e-shift", since=0, limit=50)
    assert out["channel"] == {"id": "C0000000001", "name": "mu2e-shift"} and out["count"] == 3
    texts = [m["text"] for m in out["messages"]]
    assert texts == ["run 125037 started @Bob", "report", "BR corruption again"]  # oldest first
    first = out["messages"][0]
    assert first["user"] == "Alice" and first["reply_count"] == 2 and first["thread_ts"] == "100.000001"
    assert first["permalink"] == "https://mu2e.slack.com/archives/C0000000001/p100000001"
    assert out["messages"][1]["user"] == "watchdog" and out["messages"][1]["subtype"] == "bot_message"
    assert out["messages"][2]["reactions"] == {"eyes": 2}
    assert "replies" not in first


def test_read_channel_with_threads_and_thread_tool(reader):
    out = S.read_channel("mu2e-shift", since=0, include_threads=True)
    first = out["messages"][0]
    assert [r["text"] for r in first["replies"]] == ["reply 1", "reply 2"]
    assert first["replies"][0]["in_thread"] == "100.000001"
    th = S.read_thread("mu2e-shift", "100.000001")
    assert th["count"] == 3 and th["messages"][0]["text"] == "parent"


def test_tool_errors_are_tool_errors(reader):
    from mcp.server.mcpserver.exceptions import ToolError
    with pytest.raises(ToolError) as e:
        S.read_channel("secret")
    assert "bad_request" in str(e.value)


# -- posting -----------------------------------------------------------------

@pytest.fixture
def poster(reader, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_POST_CHANNELS", "test_llm")
    monkeypatch.delenv("SLACK_MCP_POST_DRY_RUN", raising=False)
    monkeypatch.setenv("SLACK_MCP_POST_FOOTER", "")
    return reader


def posts(reader):
    return [c for c in reader.client.calls if c[0] == "post"]


def test_post_tool_only_with_a_post_list(monkeypatch):
    monkeypatch.delenv("SLACK_MCP_POST_CHANNELS", raising=False)
    assert S._register_post() is False and S.post_allowlist() == []
    assert S.get_server_info()["read_only"] is True


def test_post_refused_without_a_post_list(reader, monkeypatch):
    monkeypatch.delenv("SLACK_MCP_POST_CHANNELS", raising=False)
    with pytest.raises(ValueError):
        S.post_message("mu2e-shift", "hello")
    assert not posts(reader)


def test_post_only_to_the_post_list(poster):
    out = S.post_message("#test_llm", "**Digest**\n\n- see [the note](https://docdb.example/1)")
    assert out["posted"] and out["permalinks"] == ["https://mu2e.slack.com/archives/G0000000002/p901000001"]
    (_, channel, text, thread, options), = posts(poster)
    assert channel == "G0000000002" and thread is None
    assert text == "*Digest*\n\n\u2022 see <https://docdb.example/1|the note>"
    assert options == {"link_names": False, "unfurl_links": False, "unfurl_media": False}
    for readable_but_not_postable in ("mu2e-shift", "C0000000001", "secret"):
        with pytest.raises(ValueError) as e:
            S.post_message(readable_but_not_postable, "hello")
        assert "posts only to: #test_llm" in str(e.value)
    assert len(posts(poster)) == 1


def test_post_notifies_nobody(poster):
    S.post_message("test_llm", "<!channel> <@U1> <!subteam^S1> @here a < b & c\n```\n<!everyone>\n```")
    text = posts(poster)[0][2]
    assert "<" not in text and "&lt;!channel&gt; &lt;@U1&gt;" in text
    assert "@\u200bhere" in text and "a &lt; b &amp; c" in text and "&lt;!everyone&gt;" in text


def test_post_limits(poster, monkeypatch):
    with pytest.raises(ValueError):
        S.post_message("test_llm", "  ")
    with pytest.raises(ValueError):
        S.post_message("test_llm", "x" * (S.POST_MAX_CHARS + 1))
    with pytest.raises(ValueError):
        S.post_message("test_llm", "hi", thread_ts="../x")
    monkeypatch.setattr(S, "POST_PER_HOUR", 2)
    S.post_message("test_llm", "one")
    S.post_message("test_llm", "two", thread_ts="100.000001")
    assert posts(poster)[1][3] == "100.000001"
    with pytest.raises(ValueError) as e:
        S.post_message("test_llm", "three")
    assert "at most 2 messages an hour" in str(e.value) and len(posts(poster)) == 2


def test_post_long_text_is_split_and_fences_kept(poster):
    text = "intro\n```\n" + "\n".join(f"line {i:04d} " + "x" * 60 for i in range(120)) + "\n```\nend"
    out = S.post_message("test_llm", text)
    pieces = [c[2] for c in posts(poster)]
    assert out["messages"] == len(pieces) > 1 and all(len(p) <= 3500 for p in pieces)
    assert all(p.count("```") % 2 == 0 for p in pieces)
    assert "line 0000" in pieces[0] and "line 0119" in pieces[-1] and pieces[-1].rstrip().endswith("end")


def test_post_dry_run_and_log(poster, monkeypatch, tmp_path):
    monkeypatch.setenv("SLACK_MCP_POST_DRY_RUN", "1")
    out = S.post_message("test_llm", "**x**")
    assert "not a refusal" in out.pop("note")
    assert out == {"channel": {"id": "G0000000002", "name": "test_llm"}, "posted": False, "dry_run": True,
                   "ts": S.DRY_RUN_TS, "messages": ["*x*"]} and not posts(poster)
    # the ts of a dry run is accepted for a reply, which is not posted either
    assert S.post_message("test_llm", "more", thread_ts=out["ts"])["posted"] is False and not posts(poster)
    monkeypatch.delenv("SLACK_MCP_POST_DRY_RUN")
    monkeypatch.setenv("SLACK_MCP_POST_LOG", str(tmp_path / "posts.jsonl"))
    S.post_message("test_llm", "secret words")
    line = (tmp_path / "posts.jsonl").read_text()
    assert "p901000001" in line and "test_llm" in line and "secret words" not in line


def test_list_channels_marks_post_channels(poster, monkeypatch):
    assert [(c["name"], c["post"]) for c in S.list_channels()] == [("mu2e-shift", False), ("test_llm", True)]
    monkeypatch.setenv("SLACK_MCP_CHANNELS", "")
    rows = S.list_channels(refresh=True)                    # a copy that only posts
    assert [(c["name"], c["read"], c["post"]) for c in rows] == [("test_llm", False, True)]


def test_delete_by_permalink(poster, capsys):
    assert S.parse_permalink("https://mu2e.slack.com/archives/C0000000001/p1791227465254249?thread_ts=1.2&cid=C1") \
        == ("C0000000001", "1791227465.254249")
    with pytest.raises(ValueError):
        S.parse_permalink("https://mu2e.slack.com/archives/C0000000001")
    ok = "https://mu2e.slack.com/archives/G0000000002/p901000001"
    assert S._delete([ok]) == 0
    assert ("delete", "G0000000002", "901.000001") in poster.client.calls
    assert S._delete([ok, "https://mu2e.slack.com/archives/C0000000001/p100000001", "nonsense"]) == 1
    err = capsys.readouterr().err
    assert "not a message of this bot" in err and "not a link to a Slack message" in err


def test_http_refuses_a_post_list(poster):
    with pytest.raises(SystemExit) as e:
        S.main([])
    assert e.value.code == 2


def test_same_text_is_not_posted_twice(poster, monkeypatch, tmp_path):
    S.post_message("test_llm", "the digest")
    with pytest.raises(ValueError) as e:
        S.post_message("test_llm", " the digest\n")
    assert "already posted" in str(e.value) and len(posts(poster)) == 1
    S.post_message("test_llm", "the digest", thread_ts="100.000001")    # a reply is another post
    S.post_message("test_llm", "another digest")
    assert len(posts(poster)) == 3
    # A retry in a new process knows it from the post log.
    monkeypatch.setenv("SLACK_MCP_POST_LOG", str(tmp_path / "posts.jsonl"))
    S.post_message("test_llm", "logged digest")
    fresh = S.SlackReader(client=FakeClient())
    monkeypatch.setattr(S, "_reader", fresh)
    with pytest.raises(ValueError):
        S.post_message("test_llm", "logged digest")
    assert not posts(fresh)


def test_footer(poster, monkeypatch):
    monkeypatch.delenv("SLACK_MCP_POST_FOOTER")
    S.post_message("test_llm", "one\n")
    assert posts(poster)[-1][2] == "one\n\n_AI-generated; may contain mistakes._"
    monkeypatch.setenv("SLACK_MCP_POST_FOOTER", "_Daily digest, AI-generated._ [about](https://x.example/a)")
    S.post_message("test_llm", "two")
    assert posts(poster)[-1][2] == "two\n\n_Daily digest, AI-generated._ <https://x.example/a|about>"


def test_no_empty_lines_around_a_code_block():
    from slack_mcp.mrkdwn import to_mrkdwn
    assert to_mrkdwn("a\n\n```\nx < y\n```\n\n\nb") == "a\n```\nx &lt; y\n```\nb"


def test_post_returns_the_ts_for_a_reply(poster):
    first = S.post_message("test_llm", "the short post")
    assert first["ts"] and first["permalinks"]
    reply = S.post_message("test_llm", "more on one topic", thread_ts=first["ts"])
    assert reply["posted"] is True and reply["ts"] != first["ts"]
    assert [c[3] for c in posts(poster)] == [None, first["ts"]]


# -- review of the posting change ---------------------------------------------

def test_long_line_is_cut_at_a_space_not_in_a_link_or_escape():
    from slack_mcp.mrkdwn import chunks
    link = "<https://docdb.example/cgi-bin/ShowDocument?docid=1|a note with spaces>"
    line = ("word " * 30 + link + " ") * 40 + "a &amp; b " * 300          # one line, far over a piece
    pieces = chunks(line, 400)
    assert len(pieces) > 1 and all(len(p) <= 400 for p in pieces) and "".join(pieces) == line
    for piece in pieces:
        assert piece.count("<") == piece.count(">")                       # no link cut open
        assert not __import__("re").search(r"&[a-z]{0,3}$", piece)        # no escape cut open
        assert piece == pieces[-1] or piece.endswith(" ") or piece.endswith(">")
    # nothing to cut at: the limit itself
    assert [len(p) for p in chunks("x" * 1000, 400)] == [392, 392, 216]


class SlackRefusal(Exception):
    """Like slack_sdk's SlackApiError: Slack answered, with an error code."""

    def __init__(self, error):
        super().__init__(error)
        self.response = {"ok": False, "error": error}


def test_refused_post_can_be_retried_and_does_not_count(poster, monkeypatch):
    monkeypatch.setattr(S, "POST_PER_HOUR", 1)
    real = poster.client.chat_postMessage

    def refuse(**kwargs):
        raise SlackRefusal("not_in_channel")

    monkeypatch.setattr(poster.client, "chat_postMessage", refuse)
    with pytest.raises(ValueError) as e:
        S.post_message("test_llm", "the digest")
    assert "invite" in str(e.value)
    monkeypatch.setattr(poster.client, "chat_postMessage", real)           # the bot was invited
    assert S.post_message("test_llm", "the digest")["posted"] is True      # same text, same hour, only slot


def test_timeout_keeps_the_block(poster, monkeypatch):
    def time_out(**kwargs):
        raise TimeoutError("timed out")                                    # the post may be there

    real = poster.client.chat_postMessage
    monkeypatch.setattr(poster.client, "chat_postMessage", time_out)
    with pytest.raises(TimeoutError):
        S.post_message("test_llm", "the digest")
    monkeypatch.setattr(poster.client, "chat_postMessage", real)
    with pytest.raises(ValueError) as e:
        S.post_message("test_llm", "the digest")
    assert "already posted" in str(e.value) and not posts(poster)


def test_post_that_fails_part_way_is_logged_and_named(poster, monkeypatch, tmp_path):
    import json
    monkeypatch.setenv("SLACK_MCP_POST_LOG", str(tmp_path / "posts.jsonl"))
    real = poster.client.chat_postMessage

    def second_fails(**kwargs):
        if posts(poster):
            raise SlackRefusal("ratelimited")
        return real(**kwargs)

    monkeypatch.setattr(poster.client, "chat_postMessage", second_fails)
    text = "\n".join(f"line {i:04d} " + "x" * 60 for i in range(120))     # several messages
    with pytest.raises(ValueError) as e:
        S.post_message("test_llm", text)
    assert "only the first 1 of" in str(e.value) and "p901000001" in str(e.value) and "ratelimited" in str(e.value)
    record = json.loads((tmp_path / "posts.jsonl").read_text())
    assert record["partial"] is True and record["messages_posted"] == 1 and record["messages_total"] > 1
    assert record["permalinks"] == ["https://mu2e.slack.com/archives/G0000000002/p901000001"]
    # a retry, also from a new process, does not post the first message again
    monkeypatch.setattr(poster.client, "chat_postMessage", real)
    fresh = S.SlackReader(client=FakeClient())
    monkeypatch.setattr(S, "_reader", fresh)
    with pytest.raises(ValueError) as e:
        S.post_message("test_llm", text)
    assert "already posted" in str(e.value) and not posts(fresh)


def test_list_channels_with_unresolved_channels(poster, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_CHANNELS", "mu2e-shift,gone-read")
    monkeypatch.setenv("SLACK_MCP_POST_CHANNELS", "test_llm,gone-post")
    rows = {c["name"]: c for c in S.list_channels(refresh=True)}
    assert set(rows) == {"mu2e-shift", "gone-read", "test_llm", "gone-post"}
    assert rows["gone-read"]["post"] is False and rows["gone-read"]["id"] is None      # was: post true
    assert rows["gone-post"]["post"] is False and rows["gone-post"]["read"] is False   # was: not listed
    assert rows["test_llm"]["post"] is True and rows["mu2e-shift"]["post"] is False


def test_http_posting_needs_an_explicit_switch_and_auth(poster, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.delenv("SLACK_MCP_POST_OVER_HTTP", raising=False)
    assert "stdio only" in S.http_post_refusal()
    monkeypatch.setenv("SLACK_MCP_POST_OVER_HTTP", "1")
    monkeypatch.setattr(S.mcp, "settings", SimpleNamespace(auth=None))
    assert "needs authentication" in S.http_post_refusal()
    monkeypatch.setattr(S.mcp, "settings", SimpleNamespace(auth=object()))
    assert S.http_post_refusal() == ""
    monkeypatch.setenv("SLACK_MCP_POST_CHANNELS", "")           # read-only: nothing to refuse
    monkeypatch.delenv("SLACK_MCP_POST_OVER_HTTP")
    assert S.http_post_refusal() == ""


# -- slack_notify ------------------------------------------------------------

@pytest.fixture
def notifier(reader, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_POST_CHANNELS", "mu2e-shift")
    monkeypatch.setenv("SLACK_MCP_NOTIFY_CHANNELS", "mu2e-shift")
    monkeypatch.delenv("SLACK_MCP_POST_DRY_RUN", raising=False)
    monkeypatch.setenv("SLACK_MCP_POST_FOOTER", "")
    return reader


def test_notify_only_when_switched_on(monkeypatch):
    monkeypatch.setenv("SLACK_MCP_POST_CHANNELS", "mu2e-shift")
    monkeypatch.delenv("SLACK_MCP_NOTIFY_CHANNELS", raising=False)
    assert S._register_notify() is False
    monkeypatch.setenv("SLACK_MCP_NOTIFY_CHANNELS", "mu2e-shift")
    assert S._register_notify() is True


def test_notify_mentions_one_person(notifier):
    out = S.notify("mu2e-shift", "CRV dropped out of run 126265", email="gkim1@fnal.gov")
    sent = posts(notifier)[0][2]
    assert sent.startswith("<@U123> CRV dropped") and out["mentioned"] == "gkim1" and out["posted"]
    S.notify("mu2e-shift", "again", email="gkim1@fnal.gov")
    assert [c for c in notifier.client.calls if c[0] == "lookup"] == [("lookup", "gkim1@fnal.gov")]


def test_notify_without_a_known_email_posts_plainly(notifier):
    out = S.notify("mu2e-shift", "x", email="nobody@fnal.gov")
    assert "<@" not in posts(notifier)[0][2] and out["mentioned"] is None and "not found" in out["mention_problem"]


def test_notify_missing_scope(notifier):
    out = S.notify("mu2e-shift", "x", email="noscope@fnal.gov")
    assert out["posted"] and out["mentioned"] is None and "lacks users:read.email" in out["mention_problem"]


def test_notify_no_email(notifier):
    for email in (None, ""):
        out = S.notify("mu2e-shift", f"x{email}", email=email)
        assert out["mentioned"] is None and "mention_problem" not in out
    assert not [c for c in notifier.client.calls if c[0] == "lookup"]
    assert all("<@" not in c[2] for c in posts(notifier))


def test_notify_keeps_broadcasts_plain(notifier):
    S.notify("mu2e-shift", "<!channel> @here <@U1> look", email="gkim1@fnal.gov")
    text = posts(notifier)[0][2]
    assert text.startswith("<@U123> ") and "<!channel>" not in text and "<@U1>" not in text and "@here" not in text and "@\u200bhere" in text


def test_notify_dry_run(notifier, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_POST_DRY_RUN", "1")
    out = S.notify("mu2e-shift", "x", email="gkim1@fnal.gov")
    assert out["dry_run"] is True and posts(notifier) == []
    assert out["messages"][0].startswith("<@U123> ")


def test_notify_refuses_other_channels(notifier, monkeypatch):
    monkeypatch.setenv("SLACK_MCP_POST_CHANNELS", "mu2e-shift,test_llm")
    with pytest.raises(ValueError):
        S.notify("test_llm", "x", email="gkim1@fnal.gov")


def test_notify_only_on_channels_it_can_post_to(monkeypatch, caplog):
    monkeypatch.setenv("SLACK_MCP_POST_CHANNELS", "mu2e-shift,test_llm")
    monkeypatch.setenv("SLACK_MCP_NOTIFY_CHANNELS", "mu2e-shift,other,test_llm")
    S.mcp._tool_manager._tools.pop("slack_notify", None)
    with caplog.at_level("ERROR", logger="slack_mcp"):
        assert S._register_notify() is True
    assert "other" in caplog.text and "SLACK_MCP_POST_CHANNELS" in caplog.text
    schema = S.mcp._tool_manager.get_tool("slack_notify").parameters
    assert schema["properties"]["channel"]["enum"] == ["mu2e-shift", "test_llm"]


def test_notify_only_config_offers_no_tool(monkeypatch, caplog):
    monkeypatch.delenv("SLACK_MCP_POST_CHANNELS", raising=False)
    monkeypatch.setenv("SLACK_MCP_NOTIFY_CHANNELS", "mu2e-shift")
    S.mcp._tool_manager._tools.pop("slack_notify", None)
    with caplog.at_level("ERROR", logger="slack_mcp"):
        assert S._register_notify() is False
    assert "mu2e-shift" in caplog.text
    assert S.mcp._tool_manager.get_tool("slack_notify") is None


def test_http_refusal_names_the_notify_variable(monkeypatch):
    monkeypatch.delenv("SLACK_MCP_POST_CHANNELS", raising=False)
    monkeypatch.delenv("SLACK_MCP_POST_OVER_HTTP", raising=False)
    monkeypatch.setenv("SLACK_MCP_NOTIFY_CHANNELS", "mu2e-shift")
    assert "SLACK_MCP_NOTIFY_CHANNELS" in S.http_post_refusal()
    monkeypatch.setenv("SLACK_MCP_POST_CHANNELS", "mu2e-shift")
    assert "SLACK_MCP_POST_CHANNELS" in S.http_post_refusal()
