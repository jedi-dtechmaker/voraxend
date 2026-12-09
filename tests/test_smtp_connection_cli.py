"""The primary mailbox can be checked without sending or reading mail."""

import asyncio
from types import SimpleNamespace

import pytest

from sellbird import cli, config
from sellbird.integrations import smtp_mail


def _env():
    return SimpleNamespace(
        smtp_host="smtp.example.com", smtp_port=465,
        smtp_username="mailbox@example.com", smtp_password="secret-password",
        imap_host="imap.example.com", imap_port=993,
        imap_username="mailbox@example.com", imap_password="imap-secret",
    )


def test_connection_only_logs_in_and_observes_timeout(monkeypatch):
    operations = []

    class SMTP:
        def __init__(self, **kwargs):
            operations.append(("smtp", kwargs))

        async def connect(self):
            operations.append(("connect",))

        async def login(self, user, password):
            operations.append(("smtp_login", user, password))

        async def quit(self):
            operations.append(("quit",))

    class IMAP:
        def __init__(self, host, port, **kwargs):
            operations.append(("imap", host, port, kwargs))

        def login(self, user, password):
            operations.append(("imap_login", user, password))

        def logout(self):
            operations.append(("logout",))

    monkeypatch.setattr(smtp_mail.aiosmtplib, "SMTP", SMTP)
    monkeypatch.setattr(smtp_mail.imaplib, "IMAP4_SSL", IMAP)
    async def immediate_executor(loop, executor, function, *args):
        return function(*args)
    monkeypatch.setattr(asyncio.BaseEventLoop, "run_in_executor", immediate_executor)
    provider = smtp_mail.SmtpImapProvider(SimpleNamespace(), _env())
    ok, _ = asyncio.run(provider.test_connection())
    assert ok
    assert [item[0] for item in operations] == [
        "smtp", "connect", "smtp_login", "quit", "imap", "imap_login", "logout"
    ]
    assert operations[0][1]["use_tls"] is True
    assert operations[4] == ("imap", "imap.example.com", 993, {"timeout": 15})


@pytest.mark.parametrize("ok", [True, False])
def test_smtp_test_cli_redacts_credentials_and_sets_exit_status(monkeypatch, capsys, ok):
    env = _env()
    monkeypatch.setattr(config, "load_env", lambda: env)
    monkeypatch.setattr(config, "load_config", lambda: SimpleNamespace())

    async def test_connection(self):
        return ok, "mailbox@example.com secret-password imap-secret"

    monkeypatch.setattr(smtp_mail.SmtpImapProvider, "test_connection", test_connection)
    monkeypatch.setattr("sys.argv", ["sellbird", "smtp", "test"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == (0 if ok else 1)
    output = capsys.readouterr().out
    assert "mailbox@example.com" not in output
    assert "secret-password" not in output
    assert "imap-secret" not in output
    assert ("No email was sent" if ok else "[redacted]") in output


def test_diagnose_reports_dns_and_ports_without_logging_in(monkeypatch, capsys):
    import socket
    from sellbird import smtp_diagnose

    env = _env()
    env.smtp_port = 587
    monkeypatch.setattr(config, "load_env", lambda: env)

    def resolve(host, *args, **kwargs):
        if host == env.imap_host:
            raise socket.gaierror("hidden host details")
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("192.0.2.1", 0))]

    class Socket:
        def __init__(self, *args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def settimeout(self, value):
            assert value == 5

        def connect(self, target):
            if target[1] == 587:
                raise TimeoutError()

    monkeypatch.setattr(smtp_diagnose.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(smtp_diagnose.socket, "socket", Socket)
    monkeypatch.setattr("sys.argv", ["sellbird", "smtp", "diagnose"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    output = capsys.readouterr().out
    assert "SMTP DNS: resolved" in output
    assert "SMTP TCP 587 (configured): connection timed out" in output
    assert "SMTP TCP 465 (alternative): reachable" in output
    assert "IMAP DNS: DNS lookup failed" in output
    assert "IMAP TCP 993 (configured): not checked" in output
    assert "No login was attempted" in output
    assert env.smtp_host not in output
    assert env.imap_host not in output
    assert env.smtp_username not in output
    assert env.smtp_password not in output
