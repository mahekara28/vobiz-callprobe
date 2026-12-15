import httpx
import pytest

from callprobe import cli, tunnel
from callprobe.settings import Settings, load_dotenv, public_base

ENV = (
    "GRADIUM_API_KEY",
    "GEMINI_API_KEY",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "VOBIZ_AUTH_ID",
    "VOBIZ_AUTH_TOKEN",
    "VOBIZ_FROM_NUMBER",
    "PUBLIC_URL",
)


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))  # no `ant auth login` profile
    return monkeypatch


def test_nothing_set_lists_every_missing_piece(clean_env):
    settings = Settings.from_env()
    assert not settings.ready
    assert [m.name for m in settings.problems] == [
        "GRADIUM_API_KEY",
        "GEMINI_API_KEY or ANTHROPIC_API_KEY",
        "VOBIZ_AUTH_ID / VOBIZ_AUTH_TOKEN",
        "VOBIZ_FROM_NUMBER",
        "PUBLIC_URL",
    ]


def test_everything_set_is_ready(clean_env):
    for name, value in {
        "GRADIUM_API_KEY": "g",
        "ANTHROPIC_API_KEY": "a",
        "VOBIZ_AUTH_ID": "MA_X",
        "VOBIZ_AUTH_TOKEN": "t",
        "VOBIZ_FROM_NUMBER": "+91 80000 00000",
    }.items():
        clean_env.setenv(name, value)
    settings = Settings.from_env(public_url="abc.trycloudflare.com/")
    assert settings.ready
    assert settings.brain == "claude"
    assert settings.public_url == "https://abc.trycloudflare.com"
    assert settings.vobiz is not None and settings.vobiz.from_number == "+918000000000"


def test_a_bad_from_number_is_reported(clean_env):
    clean_env.setenv("VOBIZ_AUTH_ID", "MA_X")
    clean_env.setenv("VOBIZ_AUTH_TOKEN", "t")
    clean_env.setenv("VOBIZ_FROM_NUMBER", "my number")
    problems = {m.name: m.how for m in Settings.from_env().problems}
    assert "country code" in problems["VOBIZ_FROM_NUMBER"]


def test_ant_profile_counts_as_claude_credentials(clean_env, tmp_path):
    (tmp_path / "anthropic").mkdir()
    assert Settings.from_env().brain == "claude"


def test_a_gemini_key_picks_the_free_brain_even_with_claude(clean_env, tmp_path):
    (tmp_path / "anthropic").mkdir()
    clean_env.setenv("GEMINI_API_KEY", "g-key")
    settings = Settings.from_env()
    assert settings.brain == "gemini"
    assert not any("GEMINI" in m.name for m in settings.problems)


def test_dotenv_does_not_override_the_environment(clean_env, tmp_path):
    env = tmp_path / ".env"
    env.write_text("# comment\nGRADIUM_API_KEY='from-file'\nexport PUBLIC_URL=https://x\n")
    clean_env.setenv("PUBLIC_URL", "https://already")
    load_dotenv(env)
    import os

    assert os.environ["GRADIUM_API_KEY"] == "from-file"
    assert os.environ["PUBLIC_URL"] == "https://already"


def test_public_base():
    assert public_base("") == ""
    assert public_base(" https://a.example/ ") == "https://a.example"
    assert public_base("http://localhost:9000") == "http://localhost:9000"


def test_tunnel_address_is_read_from_cloudflared_output():
    line = "2026-12-15 INF |  https://brave-lion-42.trycloudflare.com                   |"
    assert tunnel.find_url(line) == "https://brave-lion-42.trycloudflare.com"
    assert tunnel.find_url("INF Starting tunnel") is None


def test_tunnel_needs_cloudflared(monkeypatch):
    monkeypatch.setattr(tunnel.shutil, "which", lambda name: None)
    with pytest.raises(tunnel.TunnelError, match="brew install cloudflared"):
        tunnel.start(8787)


def test_cli_reports_a_tunnel_failure(monkeypatch, capsys):
    def fail(port):
        raise tunnel.TunnelError("cloudflared is not installed")

    monkeypatch.setattr(cli, "start_tunnel", fail)
    assert cli.main(["--tunnel", "--no-browser"]) == 2
    assert "cloudflared is not installed" in capsys.readouterr().err


def test_cli_version(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert capsys.readouterr().out.startswith("vobiz-callprobe ")


def doh(status, answers):
    def handler(request):
        assert request.url.params["type"] == "A"
        return httpx.Response(200, json={"Status": status, "Answer": answers})

    return httpx.MockTransport(handler)


URL = "https://brave-lion-42.trycloudflare.com"
FOUND = [{"name": "brave-lion-42.trycloudflare.com", "type": 1, "data": "104.16.230.132"}]


def test_resolves_reads_the_dns_answer():
    assert tunnel.resolves(URL, client=httpx.Client(transport=doh(0, FOUND)))
    assert not tunnel.resolves(URL, client=httpx.Client(transport=doh(3, [])))  # NXDOMAIN


async def test_is_public_checks_only_quick_tunnels():
    gone = httpx.AsyncClient(transport=doh(3, []))
    assert await tunnel.is_public(URL, client=gone) is False
    assert await tunnel.is_public(URL, client=httpx.AsyncClient(transport=doh(0, FOUND)))
    assert await tunnel.is_public("https://my.example.com", client=gone)  # your own URL


async def test_is_public_does_not_block_when_dns_cannot_be_asked():
    def broken(request):
        raise httpx.ConnectError("offline")

    client = httpx.AsyncClient(transport=httpx.MockTransport(broken))
    assert await tunnel.is_public(URL, client=client)


class FakeProcess:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return 0 if self.terminated else None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0


def fake_tunnel(url):
    return tunnel.Tunnel(url, FakeProcess())


async def test_keeper_leaves_a_working_tunnel_alone():
    opened = []
    first = fake_tunnel("https://alive-one.trycloudflare.com")

    async def alive(url):
        return True

    keeper = tunnel.TunnelKeeper(
        8787, first, opener=lambda port: opened.append(port), checker=alive
    )
    assert await keeper.ensure() == "https://alive-one.trycloudflare.com"
    assert opened == [] and not first.process.terminated


async def test_keeper_reopens_a_tunnel_that_lost_its_name():
    first = fake_tunnel("https://gone-one.trycloudflare.com")
    fresh = fake_tunnel("https://fresh-two.trycloudflare.com")
    changed = []

    async def only_fresh(url):
        return url == fresh.url

    keeper = tunnel.TunnelKeeper(
        8787, first, opener=lambda port: fresh, checker=only_fresh, on_change=changed.append
    )
    assert await keeper.ensure() == fresh.url
    assert keeper.url == fresh.url and first.process.terminated
    assert changed == [fresh.url]
    assert await keeper.ensure() == fresh.url  # healthy now: no second reopen
    assert changed == [fresh.url]


async def test_keeper_reports_when_no_new_tunnel_can_be_opened():
    first = fake_tunnel("https://gone-one.trycloudflare.com")

    async def dead(url):
        return False

    def fail(port):
        raise tunnel.TunnelError("never appeared in public DNS")

    keeper = tunnel.TunnelKeeper(8787, first, opener=fail, checker=dead)
    with pytest.raises(tunnel.TunnelError):
        await keeper.ensure()
    assert keeper.url == first.url  # nothing replaced


def test_a_rate_limited_start_is_not_retried(monkeypatch):
    tries = []

    def once(exe, port, timeout_s):
        tries.append(port)
        raise tunnel.TunnelRateLimited("Cloudflare is limiting new quick tunnels")

    monkeypatch.setattr(tunnel.shutil, "which", lambda name: "/usr/bin/cloudflared")
    monkeypatch.setattr(tunnel, "_start_once", once)
    with pytest.raises(tunnel.TunnelRateLimited):
        tunnel.start(8787)
    assert len(tries) == 1


def test_cloudflare_429_is_recognised():
    line = "quick tunnel provisioning failed with status 429: [10000] Tunnelstore request failed"
    assert tunnel.RATE_LIMITED.search(line)
    assert not tunnel.RATE_LIMITED.search("INF Requesting new quick Tunnel on trycloudflare.com")


def test_start_tries_again_when_a_name_never_resolves(monkeypatch):
    tries = []

    def once(exe, port, timeout_s):
        tries.append(port)
        if len(tries) < 3:
            raise tunnel.TunnelError("never appeared in public DNS")
        return fake_tunnel("https://third-time.trycloudflare.com")

    monkeypatch.setattr(tunnel.shutil, "which", lambda name: "/usr/bin/cloudflared")
    monkeypatch.setattr(tunnel, "_start_once", once)
    assert tunnel.start(8787).url == "https://third-time.trycloudflare.com"
    assert len(tries) == 3
