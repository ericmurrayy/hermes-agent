"""Tests for scripts/hermes_api_setup.py and scripts/hermes-api-setup.sh."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import hermes_api_setup as setup_mod  # noqa: E402


def _parse_skill_frontmatter(skill_path: Path) -> tuple[dict, str]:
    text = skill_path.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    end_idx = text.find("\n---\n", 4)
    assert end_idx != -1, "SKILL.md frontmatter must be closed"
    fm = yaml.safe_load(text[4:end_idx])
    assert isinstance(fm, dict)
    return fm, text


class TestDotenvAliasesAndImport:
    def test_alias_normalization_and_import_preserves_existing(self, tmp_path: Path) -> None:
        hermes_home = tmp_path / "hermes"
        hermes_home.mkdir()
        dotenv_path = hermes_home / ".env"
        dotenv_path.write_text(
            "BRAVE_API_KEY=brave-existing-123\n"
            "HUGGINGFACE_TOKEN=hf-existing-456\n"
            "OPENAI_API_KEY=sk-proj-openai-789\n"
            "SEMRUSH_API_KEY=semrush-original-keep\n",
            encoding="utf-8",
        )

        extra_env = tmp_path / "project.env"
        extra_env.write_text(
            "SEMRUSH_API_KEY=semrush-should-not-overwrite\n"
            "GOOGLE_PLACES_API_KEY=AIzaPlaces123\n"
            "SUPABASE_URL=https://demo.supabase.co\n",
            encoding="utf-8",
        )

        res = setup_mod.sync_and_normalize_dotenv(
            dotenv_path,
            import_env_paths=[extra_env],
            import_shell_env=False,
        )

        assert res.env_map["BRAVE_SEARCH_API_KEY"] == "brave-existing-123"
        assert res.env_map["HF_TOKEN"] == "hf-existing-456"
        assert res.env_map["VOICE_TOOLS_OPENAI_KEY"] == "sk-proj-openai-789"
        assert res.env_map["SEMRUSH_API_KEY"] == "semrush-original-keep"
        assert res.env_map["GOOGLE_PLACES_API_KEY"] == "AIzaPlaces123"
        assert res.env_map["SUPABASE_URL"] == "https://demo.supabase.co"

        # Apply through main() with --no-probe to verify file permissions 0600
        rc = setup_mod.main(
            [
                "--hermes-home",
                str(hermes_home),
                "--import-env",
                str(extra_env),
                "--no-import-shell-env",
                "--no-probe",
            ]
        )
        assert rc == 0
        if os.name == "posix":
            mode = stat.S_IMODE(dotenv_path.stat().st_mode)
            assert mode == 0o600

    def test_openrouter_shaped_openai_key_does_not_set_voice_key(self, tmp_path: Path) -> None:
        dotenv_path = tmp_path / ".env"
        dotenv_path.write_text("OPENAI_API_KEY=sk-or-v1-openrouter-key\n", encoding="utf-8")

        res = setup_mod.sync_and_normalize_dotenv(dotenv_path, import_shell_env=False)
        assert "VOICE_TOOLS_OPENAI_KEY" not in res.env_map
        assert res.env_map["OPENROUTER_API_KEY"] == "sk-or-v1-openrouter-key"


class TestEnvPassthroughSecurityAndCompleteness:
    def test_custom_keys_included_and_hermes_or_messaging_keys_blocked(self, tmp_path: Path) -> None:
        hermes_home = tmp_path / "hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text(
            "\n".join(
                [
                    "OPENROUTER_API_KEY=sk-or-v1-test",
                    "ANTHROPIC_API_KEY=sk-ant-test",
                    "OPENAI_API_KEY=sk-proj-test",
                    "GEMINI_API_KEY=AIzaGemTest",
                    "GROQ_API_KEY=gsk_test",
                    "NVIDIA_API_KEY=nvapi-test",
                    "HF_TOKEN=hf_test",
                    "GITHUB_TOKEN=ghp_testtoken",
                    "TAVILY_API_KEY=tvly-test",
                    "FIRECRAWL_API_KEY=fc-test",
                    "EXA_API_KEY=exa-test",
                    "BRAVE_SEARCH_API_KEY=BSA-test",
                    "ELEVENLABS_API_KEY=el-test",
                    "FAL_KEY=fal-test",
                    "SUDO_PASSWORD=super-secret-sudo",
                    "TELEGRAM_BOT_TOKEN=12345:tg-bot-secret",
                    "SLACK_BOT_TOKEN=xoxb-slack-secret",
                    "BWS_ACCESS_TOKEN=bws-secret-token",
                    "SEMRUSH_API_KEY=semrush-secret",
                    "GOOGLE_PLACES_API_KEY=AIzaPlacesKey",
                    "PUBLIC_GOOGLE_MAPS_API_KEY=AIzaMapsKey",
                    "SUPABASE_URL=https://abc.supabase.co",
                    "SUPABASE_SERVICE_ROLE_KEY=sb-service-role",
                    "JOBBER_CLIENT_SECRET=jobber-secret",
                    "PUBLIC_BOOKING_WEBHOOK_URL=https://hooks.example.com/book",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        rc = setup_mod.main(
            [
                "--hermes-home",
                str(hermes_home),
                "--no-import-shell-env",
                "--no-probe",
            ]
        )
        assert rc == 0

        cfg = yaml.safe_load((hermes_home / "config.yaml").read_text(encoding="utf-8"))
        pt = set(cfg["terminal"]["env_passthrough"])
        client_pt = set(cfg["terminal"]["client_env_passthrough"])

        expected_custom = {
            "SEMRUSH_API_KEY",
            "GOOGLE_PLACES_API_KEY",
            "PUBLIC_GOOGLE_MAPS_API_KEY",
            "SUPABASE_URL",
            "SUPABASE_SERVICE_ROLE_KEY",
            "JOBBER_CLIENT_SECRET",
            "PUBLIC_BOOKING_WEBHOOK_URL",
        }
        assert expected_custom.issubset(pt)

        # Non-secret custom URL enters client_env_passthrough; secret custom vars must NOT
        assert "SUPABASE_URL" in client_pt
        assert "SEMRUSH_API_KEY" not in client_pt
        assert "SUPABASE_SERVICE_ROLE_KEY" not in client_pt
        assert "PUBLIC_BOOKING_WEBHOOK_URL" not in client_pt
        assert "JOBBER_CLIENT_SECRET" not in client_pt

        # Zero blocked Hermes/messaging/sudo/vault keys may enter terminal.env_passthrough
        blocked = {
            "OPENROUTER_API_KEY",
            "ANTHROPIC_API_KEY",
            "OPENAI_API_KEY",
            "GEMINI_API_KEY",
            "GROQ_API_KEY",
            "NVIDIA_API_KEY",
            "HF_TOKEN",
            "GITHUB_TOKEN",
            "TAVILY_API_KEY",
            "FIRECRAWL_API_KEY",
            "EXA_API_KEY",
            "BRAVE_SEARCH_API_KEY",
            "ELEVENLABS_API_KEY",
            "FAL_KEY",
            "SUDO_PASSWORD",
            "TELEGRAM_BOT_TOKEN",
            "SLACK_BOT_TOKEN",
            "BWS_ACCESS_TOKEN",
            "VOICE_TOOLS_OPENAI_KEY",
        }
        assert pt.isdisjoint(blocked), f"Blocked keys leaked into env_passthrough: {pt & blocked}"


class TestFallbackChainAndProviders:
    def test_providers_fallback_ordering_and_tool_defaults(self, tmp_path: Path) -> None:
        hermes_home = tmp_path / "hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text(
            "\n".join(
                [
                    "OPENROUTER_API_KEY=sk-or-v1-test",
                    "OPENAI_API_KEY=sk-proj-test",
                    "GROQ_API_KEY=gsk_test",
                    "GEMINI_API_KEY=AIzaGemTest",
                    "GITHUB_TOKEN=ghp_test",
                    "GITHUB_MODELS_TOKEN=github_pat_models",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (hermes_home / "config.yaml").write_text(
            "model:\n  provider: openrouter\n  default: anthropic/claude-opus-4.6\n",
            encoding="utf-8",
        )

        mock_probe = setup_mod.ProbeReport(
            openrouter_free_models=[
                "nvidia/nemotron-3-ultra-550b-a55b:free",
                "google/gemma-4-31b-it:free",
                "openrouter/free",
            ],
            ollama_models=["qwen3:8b"],
            ollama_base_url="http://127.0.0.1:11434/v1",
            github_models_verified=True,
            statuses={
                "ollama-local": {"ok": True, "recommended_model": "qwen3:8b"},
                "groq": {"ok": True, "recommended_model": "llama-3.3-70b-versatile"},
            },
        )

        with patch.object(setup_mod, "probe_endpoints", return_value=mock_probe):
            rc = setup_mod.main(
                [
                    "--hermes-home",
                    str(hermes_home),
                    "--no-import-shell-env",
                ]
            )
        assert rc == 0

        cfg = yaml.safe_load((hermes_home / "config.yaml").read_text(encoding="utf-8"))
        providers = cfg["providers"]
        assert providers["groq"]["key_env"] == "GROQ_API_KEY"
        assert providers["openai-direct"]["key_env"] == "OPENAI_API_KEY"
        assert providers["github-models"]["key_env"] == "GITHUB_MODELS_TOKEN"
        assert providers["ollama-local"]["base_url"] == "http://127.0.0.1:11434/v1"
        assert providers["ollama-local"]["request_timeout_seconds"] == 300

        # Never write inline api_key
        for prov_entry in providers.values():
            assert "api_key" not in prov_entry

        chain = cfg["fallback_providers"]
        pairs = [(e["provider"], e["model"]) for e in chain]
        # Primary excluded, zero duplicates
        assert ("openrouter", "anthropic/claude-opus-4.6") not in pairs
        assert len(pairs) == len(set(pairs))

        # Tier ordering: frontier -> free clouds -> openrouter :free -> local ollama
        idx_openai = pairs.index(("openai-direct", "gpt-4.1"))
        idx_gemini = pairs.index(("gemini", "gemini-2.5-flash"))
        idx_groq = pairs.index(("groq", "llama-3.3-70b-versatile"))
        idx_gh = pairs.index(("github-models", "openai/gpt-4.1"))
        idx_or_free = pairs.index(("openrouter", "openrouter/free"))
        idx_ollama = pairs.index(("ollama-local", "qwen3:8b"))
        assert idx_openai < idx_gemini < idx_or_free < idx_ollama
        assert idx_openai < idx_groq < idx_or_free
        assert idx_openai < idx_gh < idx_or_free

        # TTS defaults to edge when ElevenLabs absent; STT to groq when GROQ_API_KEY present
        assert cfg["tts"]["provider"] == "edge"
        assert cfg["stt"]["provider"] == "groq"
        assert cfg["stt"]["enabled"] is True
        assert cfg["web"]["backend"] == ""
        assert cfg["web"]["keyless_fallback"] is True
        assert cfg["web"]["keyless_rescue"] is True


class TestSkillComplianceAndZeroSecretLeak:
    def test_canary_secrets_never_leak_and_skill_validates(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        canary = "sk-canary-9988776655-DO-NOT-LEAK"
        hermes_home = tmp_path / "hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text(
            "\n".join(
                [
                    f"OPENROUTER_API_KEY=sk-or-{canary}",
                    f"ANTHROPIC_API_KEY={canary}",
                    f"GROQ_API_KEY={canary}",
                    f"SEMRUSH_API_KEY={canary}",
                    f"GOOGLE_PLACES_API_KEY={canary}",
                    f"TELEGRAM_BOT_TOKEN={canary}",
                    f"SUDO_PASSWORD={canary}",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        rc = setup_mod.main(
            [
                "--hermes-home",
                str(hermes_home),
                "--no-import-shell-env",
                "--no-probe",
            ]
        )
        assert rc == 0

        captured = capsys.readouterr()
        assert canary not in captured.out
        assert canary not in captured.err

        config_text = (hermes_home / "config.yaml").read_text(encoding="utf-8")
        assert canary not in config_text

        skill_path = hermes_home / "skills" / "env-and-free-apis" / "SKILL.md"
        assert skill_path.exists()
        fm, skill_text = _parse_skill_frontmatter(skill_path)
        assert canary not in skill_text

        desc = fm["description"]
        assert len(desc) <= 60
        assert desc.endswith(".")

        cfg = yaml.safe_load(config_text)
        req_vars = [entry["name"] for entry in fm["required_environment_variables"]]
        assert req_vars == cfg["terminal"]["env_passthrough"]
        assert set(req_vars) == {"GOOGLE_PLACES_API_KEY", "SEMRUSH_API_KEY"}


class TestIdempotencyAndCommentPreservation:
    def test_second_run_idempotent_and_preserves_comments(self, tmp_path: Path) -> None:
        hermes_home = tmp_path / "hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text(
            "OPENROUTER_API_KEY=sk-or-v1-test\n"
            "SEMRUSH_API_KEY=semrush-test\n",
            encoding="utf-8",
        )
        (hermes_home / "config.yaml").write_text(
            "# user custom comment\n"
            "model:\n"
            "  provider: openrouter\n"
            "  default: anthropic/claude-opus-4.6\n",
            encoding="utf-8",
        )

        args = [
            "--hermes-home",
            str(hermes_home),
            "--no-import-shell-env",
            "--no-probe",
        ]
        assert setup_mod.main(args) == 0
        first_cfg_text = (hermes_home / "config.yaml").read_text(encoding="utf-8")
        first_env_text = (hermes_home / ".env").read_text(encoding="utf-8")

        assert "# user custom comment" in first_cfg_text

        assert setup_mod.main(args) == 0
        second_cfg_text = (hermes_home / "config.yaml").read_text(encoding="utf-8")
        second_env_text = (hermes_home / ".env").read_text(encoding="utf-8")

        assert "# user custom comment" in second_cfg_text
        assert second_cfg_text == first_cfg_text
        assert second_env_text == first_env_text
        assert second_env_text.count(setup_mod.CHECKLIST_START) == 1
        assert second_env_text.count(setup_mod.CHECKLIST_END) == 1


class TestVerifiedKeyGating:
    def test_auth_failed_401_403_excluded_while_transient_503_kept(self, tmp_path: Path) -> None:
        hermes_home = tmp_path / "hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text(
            "\n".join(
                [
                    "ANTHROPIC_API_KEY=sk-ant-expired",
                    "GROQ_API_KEY=gsk-valid-key",
                    "DEEPSEEK_API_KEY=sk-ds-transient",
                    "ELEVENLABS_API_KEY=el-expired",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        mock_probe = setup_mod.ProbeReport(
            statuses={
                "anthropic": {"ok": False, "status_code": 401, "error": "HTTP 401"},
                "groq": {"ok": True, "status_code": 200, "recommended_model": "llama-3.3-70b-versatile"},
                "deepseek": {"ok": False, "status_code": 503, "error": "HTTP 503"},
                "elevenlabs": {"ok": False, "status_code": 403, "error": "HTTP 403"},
            }
        )

        with patch.object(setup_mod, "probe_endpoints", return_value=mock_probe):
            rc = setup_mod.main(
                ["--hermes-home", str(hermes_home), "--no-import-shell-env", "--json"]
            )
        assert rc == 0

        cfg = yaml.safe_load((hermes_home / "config.yaml").read_text(encoding="utf-8"))
        # Primary should NOT be anthropic (401); deepseek (503) is kept over groq by priority order
        assert cfg["model"]["provider"] != "anthropic"
        fb_providers = [entry["provider"] for entry in cfg["fallback_providers"]]
        assert "anthropic" not in fb_providers
        assert "groq" in fb_providers or cfg["model"]["provider"] == "groq"
        assert "deepseek" in fb_providers or cfg["model"]["provider"] == "deepseek"
        # ElevenLabs failed 403 -> TTS stays on free edge
        assert cfg["tts"]["provider"] == "edge"

        # Now verify --allow-unverified overrides the 401/403 gate
        (hermes_home / "config.yaml").unlink()
        with patch.object(setup_mod, "probe_endpoints", return_value=mock_probe):
            rc2 = setup_mod.main(
                ["--hermes-home", str(hermes_home), "--no-import-shell-env", "--allow-unverified"]
            )
        assert rc2 == 0
        cfg2 = yaml.safe_load((hermes_home / "config.yaml").read_text(encoding="utf-8"))
        assert cfg2["model"]["provider"] == "anthropic"
        assert cfg2["tts"]["provider"] == "elevenlabs"

    def test_skipped_unverified_reported_in_summary(self, tmp_path: Path) -> None:
        hermes_home = tmp_path / "hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text(
            "ANTHROPIC_API_KEY=sk-ant-expired\nGROQ_API_KEY=gsk-valid-key\n",
            encoding="utf-8",
        )
        mock_probe = setup_mod.ProbeReport(
            statuses={
                "anthropic": {"ok": False, "status_code": 401, "error": "HTTP 401"},
                "groq": {"ok": True, "status_code": 200, "recommended_model": "llama-3.3-70b-versatile"},
            }
        )
        cfg_res = setup_mod.configure_hermes_yaml(
            {},
            {"ANTHROPIC_API_KEY": "sk-ant-expired", "GROQ_API_KEY": "gsk-valid-key"},
            mock_probe,
            hermes_home=hermes_home,
        )
        assert cfg_res.primary_provider == "groq"
        assert cfg_res.skipped_unverified == ["anthropic"]


class TestWsl2Support:
    def test_wsl2_windows_host_discovery_and_bom_crlf_dotenv(self, tmp_path: Path) -> None:
        dotenv_path = tmp_path / ".env"
        # Write UTF-8 BOM + CRLF as Windows editors often produce
        dotenv_bytes = b"\xef\xbb\xbfGROQ_API_KEY=gsk-bom-test\r\nSEMRUSH_API_KEY=semrush-crlf\r\n"
        dotenv_path.write_bytes(dotenv_bytes)

        parsed, _ = setup_mod.parse_dotenv_file(dotenv_path)
        assert "GROQ_API_KEY" in parsed
        assert "\ufeffGROQ_API_KEY" not in parsed
        assert parsed["GROQ_API_KEY"] == "gsk-bom-test"
        assert parsed["SEMRUSH_API_KEY"] == "semrush-crlf"

        def _fake_get(url: str, headers: dict | None = None, timeout: float = 4.0):
            if url == "http://172.20.0.1:11434/api/tags":
                return 200, {"models": [{"name": "qwen3:8b"}]}, ""
            if url == "http://172.20.0.1:1234/v1/models":
                return 200, {"data": [{"id": "local-coder-7b"}]}, ""
            return 0, None, "ConnectionRefusedError"

        with (
            patch.object(setup_mod, "is_wsl", return_value=True),
            patch.object(setup_mod, "get_wsl_windows_host_ip", return_value="172.20.0.1"),
            patch.object(setup_mod, "_http_get_json", side_effect=_fake_get),
        ):
            probe = setup_mod.probe_endpoints({}, enabled=True)
            cfg_res = setup_mod.configure_hermes_yaml({}, {}, probe, hermes_home=tmp_path)

            with patch.object(setup_mod.subprocess, "run", side_effect=OSError("no wslpath")):
                win_path = setup_mod.resolve_import_path(r"C:\Users\eric\project\.env")
            assert str(win_path) == "/mnt/c/Users/eric/project/.env"

        assert probe.ollama_base_url == "http://172.20.0.1:11434/v1"
        assert probe.lmstudio_base_url == "http://172.20.0.1:1234/v1"
        assert cfg_res.config["providers"]["ollama-local"]["base_url"] == "http://172.20.0.1:11434/v1"
        assert cfg_res.config["providers"]["lmstudio"]["base_url"] == "http://172.20.0.1:1234/v1"


class TestExpandedProbes:
    def test_expanded_tool_and_business_probes_record_status_without_leaking_secrets(self) -> None:
        canary = "sk-canary-secret-never-appear-999"
        env_map = {
            "XAI_API_KEY": f"xai-{canary}",
            "ELEVENLABS_API_KEY": f"el-{canary}",
            "SUPABASE_URL": "https://demo.supabase.co",
            "SUPABASE_SERVICE_ROLE_KEY": f"sb-{canary}",
            "STRIPE_SECRET_KEY": f"rk-{canary}",
            "GOOGLE_PLACES_API_KEY": f"gp-{canary}",
            "GOOGLE_PLACE_ID": "ChIJDemoPlaceId",
        }

        def _fake_get(url: str, headers: dict | None = None, timeout: float = 4.0):
            if url == "https://openrouter.ai/api/v1/models":
                return 200, {"data": []}, ""
            if url == "https://api.x.ai/v1/models":
                return 200, {"data": [{"id": "grok-3"}]}, ""
            if url == "https://api.elevenlabs.io/v1/user":
                return 200, {"subscription": {}}, ""
            if url == "https://demo.supabase.co/rest/v1/":
                return 200, {}, ""
            if url == "https://api.stripe.com/v1/balance":
                return 200, {"available": []}, ""
            if url == "https://places.googleapis.com/v1/places/ChIJDemoPlaceId":
                return 200, {"id": "ChIJDemoPlaceId"}, ""
            return 0, None, "UnexpectedURL"

        with patch.object(setup_mod, "_http_get_json", side_effect=_fake_get):
            probe = setup_mod.probe_endpoints(env_map, enabled=True)

        for key in ("xai", "elevenlabs", "supabase", "stripe", "google-places"):
            assert probe.statuses[key]["ok"] is True
            assert probe.statuses[key]["status_code"] == 200

        assert canary not in repr(probe.statuses)


class TestAutoDiscoverEnv:
    def test_discovers_wsl_and_windows_envs_while_filtering_dev_noise(self, tmp_path: Path) -> None:
        hermes_home = tmp_path / "hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text("GROQ_API_KEY=gsk-keep-existing\n", encoding="utf-8")

        linux_home = tmp_path / "linux_home"
        site_dir = linux_home / "projects" / "my-site"
        site_dir.mkdir(parents=True)
        (site_dir / ".env").write_text(
            "GOOGLE_PLACES_API_KEY=AIzaPlaces\n"
            "GROQ_API_KEY=gsk-should-not-overwrite\n"
            "PORT=4321\n"
            "NODE_ENV=development\n",
            encoding="utf-8",
        )
        (site_dir / ".env.example").write_text("SHOULD_IGNORE=1\n", encoding="utf-8")
        nm_dir = linux_home / "projects" / "my-site" / "node_modules" / "pkg"
        nm_dir.mkdir(parents=True)
        (nm_dir / ".env").write_text("IGNORED_NM_API_KEY=abc\n", encoding="utf-8")

        users_dir = tmp_path / "mnt_c" / "Users"
        (users_dir / "Public").mkdir(parents=True)
        win_home = users_dir / "Eric"
        win_proj = win_home / "Projects" / "hq"
        win_proj.mkdir(parents=True)
        (win_proj / ".env").write_text(
            "SEMRUSH_API_KEY=semrush-from-win\n"
            "SUPABASE_URL=https://hq.supabase.co\n"
            "PORT=3000\n",
            encoding="utf-8",
        )
        appdata_dir = win_home / "AppData" / "Local"
        appdata_dir.mkdir(parents=True)
        (appdata_dir / ".env").write_text("IGNORED_APPDATA_API_KEY=xyz\n", encoding="utf-8")

        with patch.object(setup_mod, "is_wsl", return_value=True):
            with patch.object(setup_mod.subprocess, "run", side_effect=OSError("no cmd.exe")):
                detected_win = setup_mod.get_wsl_windows_user_home(mnt_users_dir=users_dir)
            assert detected_win == win_home

            discovered = setup_mod.discover_local_env_files(
                hermes_home, linux_home=linux_home, windows_home=win_home
            )

        assert discovered == sorted([
            (site_dir / ".env").resolve(),
            (win_proj / ".env").resolve(),
        ])

        res = setup_mod.sync_and_normalize_dotenv(
            hermes_home / ".env",
            auto_import_env_paths=discovered,
            import_shell_env=False,
        )

        assert res.env_map["GROQ_API_KEY"] == "gsk-keep-existing"
        assert res.env_map["GOOGLE_PLACES_API_KEY"] == "AIzaPlaces"
        assert res.env_map["SEMRUSH_API_KEY"] == "semrush-from-win"
        assert res.env_map["SUPABASE_URL"] == "https://hq.supabase.co"
        assert "PORT" not in res.env_map
        assert "NODE_ENV" not in res.env_map
        assert "IGNORED_NM_API_KEY" not in res.env_map
        assert "IGNORED_APPDATA_API_KEY" not in res.env_map


class TestInternalEnvBlocklist:
    def test_blocks_copilot_browser_terminal_and_debug_vars(self, tmp_path: Path) -> None:
        env_map = {
            "OPENROUTER_API_KEY": "sk-or-v1-test-openrouter",
            "COPILOT_GITHUB_TOKEN": "gho_copilot_internal",
            "BROWSERBASE_PROXIES": "true",
            "BROWSERBASE_ADVANCED_STEALTH": "true",
            "BROWSER_INACTIVITY_TIMEOUT": "120",
            "BROWSER_SESSION_TIMEOUT": "600",
            "TERMINAL_TIMEOUT": "90",
            "TERMINAL_LIFETIME_SECONDS": "300",
            "TERMINAL_MODAL_IMAGE": "ubuntu:24.04",
            "WEB_TOOLS_DEBUG": "1",
            "VISION_TOOLS_DEBUG": "1",
            "MOA_TOOLS_DEBUG": "1",
            "IMAGE_TOOLS_DEBUG": "1",
            "RL_API_URL": "https://rl.internal.local",
            "CONTEXT_COMPRESSION_MODEL": "openrouter/free",
            "STT_MODEL": "base",
            "YOUTUBE_API_KEY": "AIzaYoutubeReal",
            "SUPABASE_SERVICE_ROLE_KEY": "sb-service-role-real",
            "APP_FEATURE_FLAG": "enabled",
        }
        res = setup_mod.configure_hermes_yaml(
            {},
            env_map,
            setup_mod.ProbeReport(),
            hermes_home=tmp_path,
            repo_root=REPO_ROOT,
        )

        blocked_keys = {
            "COPILOT_GITHUB_TOKEN",
            "BROWSERBASE_PROXIES",
            "BROWSERBASE_ADVANCED_STEALTH",
            "BROWSER_INACTIVITY_TIMEOUT",
            "BROWSER_SESSION_TIMEOUT",
            "TERMINAL_TIMEOUT",
            "TERMINAL_LIFETIME_SECONDS",
            "TERMINAL_MODAL_IMAGE",
            "WEB_TOOLS_DEBUG",
            "VISION_TOOLS_DEBUG",
            "MOA_TOOLS_DEBUG",
            "IMAGE_TOOLS_DEBUG",
            "RL_API_URL",
            "CONTEXT_COMPRESSION_MODEL",
            "STT_MODEL",
        }
        assert blocked_keys.isdisjoint(set(res.passthrough_vars))
        assert blocked_keys.isdisjoint(set(res.client_passthrough_vars))
        assert "YOUTUBE_API_KEY" in res.passthrough_vars
        assert "SUPABASE_SERVICE_ROLE_KEY" in res.passthrough_vars
        assert "APP_FEATURE_FLAG" in res.client_passthrough_vars


class TestNvidiaNonChatModelFiltering:
    def test_skips_starcoder_and_prefers_nemotron_ultra(self) -> None:
        assert setup_mod._is_non_chat_model("bigcode/starcoder2-15b") is True
        assert setup_mod._is_non_chat_model("nvidia/nemotron-3-ultra-550b-a55b") is False

        picked = setup_mod._pick_preferred_model(
            [
                "bigcode/starcoder2-15b",
                "codellama/CodeLlama-7b-hf",
                "meta/llama-3.3-70b-instruct",
                "nvidia/nemotron-3-ultra-550b-a55b",
            ],
            ("nvidia/nemotron-3-ultra-550b-a55b", "meta/llama-3.3-70b-instruct"),
        )
        assert picked == "nvidia/nemotron-3-ultra-550b-a55b"

        fallback_picked = setup_mod._pick_preferred_model(
            ["bigcode/starcoder2-15b", "nvidia/guard-4b", "nvidia/custom-chat-70b"],
            ("missing/model",),
        )
        assert fallback_picked == "nvidia/custom-chat-70b"

    def test_nvidia_default_fallback_uses_nemotron_ultra(self, tmp_path: Path) -> None:
        solo_res = setup_mod.configure_hermes_yaml(
            {},
            {"NVIDIA_API_KEY": "nvapi-test-key"},
            setup_mod.ProbeReport(),
            hermes_home=tmp_path,
            repo_root=REPO_ROOT,
        )
        assert solo_res.primary_provider == "nvidia"
        assert solo_res.primary_model == "nvidia/nemotron-3-ultra-550b-a55b"

        res = setup_mod.configure_hermes_yaml(
            {},
            {"ANTHROPIC_API_KEY": "sk-ant-test-key", "NVIDIA_API_KEY": "nvapi-test-key"},
            setup_mod.ProbeReport(),
            hermes_home=tmp_path,
            repo_root=REPO_ROOT,
        )
        assert {"provider": "nvidia", "model": "nvidia/nemotron-3-ultra-550b-a55b"} in res.fallback_chain


class TestLiveFallbackPruning:
    def test_prune_parses_noisy_stdout_nonzero_exit_and_keeps_valid_mismatches(self, tmp_path: Path) -> None:
        cfg = {
            "fallback_providers": [
                {"provider": "openai-direct", "model": "gpt-4.1"},
                {"provider": "deepseek", "model": "deepseek-flash"},
                {"provider": "gemini", "model": "gemini-2.5-flash"},
                {"provider": "nvidia", "model": "bigcode/starcoder2-15b"},
                {"provider": "openrouter", "model": "openrouter/free"},
                {"provider": "nvidia", "model": "nvidia/nemotron-3.5-super-vl-120b-a12b"},
                {"provider": "venice", "model": "deepseek-v4-pro"},
                {"provider": "ollama-local", "model": "qwen3.5-4b-64k:latest"},
            ]
        }
        payload = {
            "live": True,
            "ready": False,
            "results": [
                {"provider": "openai-direct", "model": "gpt-4.1", "ready": False, "status": "live_billing"},
                {"provider": "deepseek", "model": "deepseek-flash", "ready": False, "status": "live_billing"},
                {"provider": "gemini", "model": "gemini-2.5-flash", "ready": False, "status": "live_rate_limit"},
                {"provider": "nvidia", "model": "bigcode/starcoder2-15b", "ready": False, "status": "live_unknown"},
                {
                    "provider": "openrouter",
                    "model": "openrouter/free",
                    "ready": False,
                    "status": "model_mismatch",
                    "model_returned": "nvidia/nemotron-3.5-super-vl:free",
                },
                {
                    "provider": "nvidia",
                    "model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
                    "ready": False,
                    "status": "model_mismatch",
                    "model_returned": "private/nvidia/nemotron-3.5-super-120b-a12b",
                },
                {"provider": "venice", "model": "deepseek-v4-pro", "ready": True, "status": "ready"},
                {"provider": "ollama-local", "model": "qwen3.5-4b-64k:latest", "ready": True, "status": "ready"},
            ],
        }
        noisy_stdout = (
            "hermes: source-update completion failed: an update is still running\n"
            "⚠ install out of sync (venv: out of sync with uv.lock) — run `hermes pm install`\n"
            + json.dumps(payload)
        )

        def fake_runner(cmd: list[str], env: dict[str, str], timeout: int) -> subprocess.CompletedProcess[str]:
            assert cmd == ["hermes", "fallback", "check", "--live", "--json"]
            assert env["HERMES_HOME"] == str(tmp_path)
            return subprocess.CompletedProcess(args=cmd, returncode=1, stdout=noisy_stdout, stderr="")

        pruned, warn = setup_mod.prune_fallbacks_with_live_check(
            cfg,
            hermes_home=tmp_path,
            hermes_bin="hermes",
            runner=fake_runner,
        )

        assert warn is None
        assert pruned == [
            {"provider": "openai-direct", "model": "gpt-4.1", "status": "live_billing"},
            {"provider": "deepseek", "model": "deepseek-flash", "status": "live_billing"},
            {"provider": "gemini", "model": "gemini-2.5-flash", "status": "live_rate_limit"},
            {"provider": "nvidia", "model": "bigcode/starcoder2-15b", "status": "live_unknown"},
        ]
        assert cfg["fallback_providers"] == [
            {"provider": "openrouter", "model": "openrouter/free"},
            {"provider": "nvidia", "model": "nvidia/nemotron-3.5-super-vl-120b-a12b"},
            {"provider": "venice", "model": "deepseek-v4-pro"},
            {"provider": "ollama-local", "model": "qwen3.5-4b-64k:latest"},
        ]

    def test_cli_prune_live_rewrites_saved_config_and_json_summary(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        hermes_home = tmp_path / "hermes"
        hermes_home.mkdir()
        (hermes_home / ".env").write_text(
            "ANTHROPIC_API_KEY=sk-ant-test-123\n"
            "DEEPSEEK_API_KEY=sk-ds-test-456\n"
            "NVIDIA_API_KEY=nvapi-test-789\n",
            encoding="utf-8",
        )
        live_payload = {
            "live": True,
            "ready": False,
            "results": [
                {"provider": "deepseek", "model": "deepseek-chat", "ready": False, "status": "live_billing"},
                {
                    "provider": "nvidia",
                    "model": "nvidia/nemotron-3-ultra-550b-a55b",
                    "ready": True,
                    "status": "ready",
                },
            ],
        }

        def fake_subprocess_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=1,
                stdout="startup warning\n" + json.dumps(live_payload),
                stderr="",
            )

        with (
            patch.object(setup_mod.shutil, "which", return_value="/usr/local/bin/hermes"),
            patch.object(setup_mod.subprocess, "run", side_effect=fake_subprocess_run),
        ):
            rc = setup_mod.main([
                "--hermes-home",
                str(hermes_home),
                "--no-probe",
                "--no-import-shell-env",
                "--prune-live",
                "--json",
            ])

        assert rc == 0
        summary = json.loads(capsys.readouterr().out)
        assert summary["pruned_live_fallbacks"] == [
            {"provider": "deepseek", "model": "deepseek-chat", "status": "live_billing"}
        ]
        assert summary["fallback_chain"] == [
            {"provider": "nvidia", "model": "nvidia/nemotron-3-ultra-550b-a55b"}
        ]
        saved_cfg = yaml.safe_load((hermes_home / "config.yaml").read_text(encoding="utf-8"))
        assert saved_cfg["fallback_providers"] == [
            {"provider": "nvidia", "model": "nvidia/nemotron-3-ultra-550b-a55b"}
        ]



