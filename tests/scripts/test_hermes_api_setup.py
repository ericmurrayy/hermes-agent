"""Tests for scripts/hermes_api_setup.py and scripts/hermes-api-setup.sh."""

from __future__ import annotations

import os
import stat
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
