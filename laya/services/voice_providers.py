"""Modular STT, Multilingual AI, and Female Cloud TTS provider adapters."""

from __future__ import annotations

import base64
import logging
import os
from typing import Any

import httpx

from laya.config import get_local_ai_config, get_openai_config
from laya.services.voice_languages import LANGUAGE_BY_CODE, LANGUAGE_CATALOG

logger = logging.getLogger(__name__)


def get_cloud_tts_provider_status() -> dict[str, Any]:
    """Inspect configured server-side Cloud TTS & STT credentials honestly."""
    oa = get_openai_config()
    azure_key = os.getenv("AZURE_SPEECH_KEY", "").strip()
    azure_region = os.getenv("AZURE_SPEECH_REGION", "").strip()
    google_tts_key = os.getenv("GOOGLE_TTS_API_KEY", "").strip()

    if azure_key and azure_region:
        tts_provider = "azure_neural_female"
        tts_configured = True
    elif oa.enabled and oa.api_key:
        tts_provider = "openai_tts_nova"
        tts_configured = True
    elif google_tts_key:
        tts_provider = "google_cloud_tts_female"
        tts_configured = True
    else:
        tts_provider = "none"
        tts_configured = False

    return {
        "cloud_tts_configured": tts_configured,
        "cloud_tts_provider": tts_provider,
        "cloud_stt_configured": bool(oa.enabled and oa.api_key),
        "cloud_stt_provider": "openai_whisper" if (oa.enabled and oa.api_key) else "browser_web_speech_only",
        "cloud_ai_configured": bool(oa.enabled and oa.api_key),
        "required_env_vars": [
            "OPENAI_API_KEY (Cloud Whisper STT, multilingual GPT NLU & female 'nova' TTS)",
            "AZURE_SPEECH_KEY + AZURE_SPEECH_REGION (Neural female voices across 50+ Indian/global languages)",
            "GOOGLE_TTS_API_KEY (Google WaveNet female multilingual TTS)",
        ],
    }


def get_multilingual_capabilities_catalog() -> dict[str, Any]:
    """Return honest STT, AI understanding, and female TTS support per language."""
    prov = get_cloud_tts_provider_status()
    local_cfg = get_local_ai_config()

    native_nlu_bases = {"en", "hi", "kn", "ta", "te", "es", "fr", "ja", "ar", "de", "it", "pt"}
    items: list[dict[str, Any]] = []
    for entry in LANGUAGE_CATALOG:
        code = entry["code"]
        base = code.split("-")[0].lower()
        has_native_nlu = base in native_nlu_bases
        ai_supported = bool(prov["cloud_ai_configured"] or has_native_nlu or local_cfg.enabled)
        stt_available = bool(entry["stt_browser"] or prov["cloud_stt_configured"])
        cloud_female_voice = entry.get("cloud_tts_female")
        cloud_female_ready = bool(
            (prov["cloud_tts_provider"] == "azure_neural_female" and cloud_female_voice)
            or prov["cloud_tts_provider"] in {"openai_tts_nova", "google_cloud_tts_female"}
        )

        items.append({
            **entry,
            "stt_available": stt_available,
            "stt_source": "browser_or_whisper" if prov["cloud_stt_configured"] else ("browser_web_speech" if entry["stt_browser"] else "requires_cloud_stt"),
            "ai_understanding_available": ai_supported,
            "ai_source": "openai_cloud" if prov["cloud_ai_configured"] else ("native_multilingual_nlu" if has_native_nlu else "local_ai_or_text_fallback"),
            "cloud_female_tts_ready": cloud_female_ready,
            # Final browser+device full_support is intersected in JS with window.speechSynthesis.getVoices()
            "needs_device_female_tts_check": not cloud_female_ready,
        })

    return {
        "providers": prov,
        "languages": items,
        "total_languages": len(items),
        "indian_count": sum(1 for i in items if i["region"] == "india"),
        "international_count": sum(1 for i in items if i["region"] == "international"),
    }


async def synthesize_cloud_female_tts(
    *,
    text: str,
    language: str = "en-IN",
    speed: float = 1.0,
    voice_preference: str | None = None,
) -> dict[str, Any]:
    """Synthesize natural female audio via configured cloud provider, or return honest fallback."""
    clean_text = (text or "").strip()[:1200]
    if not clean_text:
        return {"available": False, "reason": "empty_text"}

    safe_speed = max(0.75, min(1.35, float(speed or 1.0)))
    status = get_cloud_tts_provider_status()
    provider = status["cloud_tts_provider"]
    if not status["cloud_tts_configured"]:
        return {
            "available": False,
            "provider": "none",
            "fallback": "browser_speech_synthesis",
            "reason": "No cloud TTS provider key is configured; using device Web SpeechSynthesis female voice selector.",
        }

    # 1. Azure Cognitive Neural Female Voices (supports all Indian & global Neural Female voices)
    azure_key = os.getenv("AZURE_SPEECH_KEY", "").strip()
    azure_region = os.getenv("AZURE_SPEECH_REGION", "").strip()
    lang_meta = LANGUAGE_BY_CODE.get(language, {})
    azure_voice = voice_preference if (voice_preference and "Neural" in voice_preference) else (lang_meta.get("cloud_tts_female") or "en-IN-NeerjaNeural")

    if provider == "azure_neural_female" and azure_key and azure_region:
        rate_pct = int(round((safe_speed - 1.0) * 100))
        ssml = (
            f"<speak version='1.0' xml:lang='{language}'>"
            f"<voice name='{azure_voice}'><prosody rate='{rate_pct:+d}%'>{clean_text}</prosody></voice>"
            "</speak>"
        )
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(12.0)) as client:
                resp = await client.post(
                    f"https://{azure_region}.tts.speech.microsoft.com/cognitiveservices/v1",
                    headers={
                        "Ocp-Apim-Subscription-Key": azure_key,
                        "Content-Type": "application/ssml+xml",
                        "X-Microsoft-OutputFormat": "audio-16khz-128kbitrate-mono-mp3",
                    },
                    content=ssml.encode("utf-8"),
                )
                resp.raise_for_status()
                b64 = base64.b64encode(resp.content).decode("ascii")
            return {
                "available": True,
                "provider": "azure_neural_female",
                "gender": "female",
                "voice_name": azure_voice,
                "language": language,
                "audio_data_url": f"data:audio/mpeg;base64,{b64}",
            }
        except Exception as exc:
            logger.warning("Azure Neural TTS failed (%s); falling back.", exc)

    # 2. OpenAI TTS (`tts-1`, female voices: `nova` or `shimmer`)
    oa = get_openai_config()
    if oa.enabled and oa.api_key:
        oa_voice = voice_preference if voice_preference in {"nova", "shimmer"} else "nova"
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(15.0)) as client:
                resp = await client.post(
                    f"{oa.base_url}/audio/speech",
                    headers={"Authorization": f"Bearer {oa.api_key}"},
                    json={
                        "model": "tts-1",
                        "voice": oa_voice,
                        "input": clean_text,
                        "speed": safe_speed,
                        "response_format": "mp3",
                    },
                )
                resp.raise_for_status()
                b64 = base64.b64encode(resp.content).decode("ascii")
            return {
                "available": True,
                "provider": "openai_tts_nova",
                "gender": "female",
                "voice_name": oa_voice,
                "language": language,
                "audio_data_url": f"data:audio/mpeg;base64,{b64}",
            }
        except Exception as exc:
            logger.warning("OpenAI Cloud TTS failed (%s); falling back.", exc)

    # 3. Google Cloud TTS (Female WaveNet/Standard)
    google_key = os.getenv("GOOGLE_TTS_API_KEY", "").strip()
    if google_key:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(12.0)) as client:
                resp = await client.post(
                    f"https://texttospeech.googleapis.com/v1/text:synthesize?key={google_key}",
                    json={
                        "input": {"text": clean_text},
                        "voice": {"languageCode": language, "ssmlGender": "FEMALE"},
                        "audioConfig": {"audioEncoding": "MP3", "speakingRate": safe_speed},
                    },
                )
                resp.raise_for_status()
                b64 = resp.json().get("audioContent", "")
            if b64:
                return {
                    "available": True,
                    "provider": "google_cloud_tts_female",
                    "gender": "female",
                    "voice_name": f"{language}-FEMALE",
                    "language": language,
                    "audio_data_url": f"data:audio/mpeg;base64,{b64}",
                }
        except Exception as exc:
            logger.warning("Google Cloud TTS failed (%s); falling back.", exc)

    return {
        "available": False,
        "provider": provider,
        "fallback": "browser_speech_synthesis",
        "reason": "Configured Cloud TTS request failed; falling back to device SpeechSynthesis.",
    }
