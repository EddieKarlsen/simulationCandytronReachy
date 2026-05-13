"""
A2A_Bridge.py - Kommunikation mellan Reachy och LLM (Anthropic Claude)

Bygger Agent Card med scen-kontext, skickar till Claude API,
och validerar svaret lokalt innan det vidarebefordras till NED2.
"""

import json
import os
from dataclasses import dataclass, field
from typing import Optional
from config import ReachyConfig


@dataclass
class LLMDecision:
    """Validerat och verifierat beslut från LLM."""
    chosen_object: Optional[str]       # Första/enda objektet (bakåtkompatibel)
    reasoning: str                     # LLMs motivering (visas för användaren)
    confidence: str                    # "high" | "medium" | "low"
    chosen_objects: list = field(default_factory=list)  # Alla objekt vid köbeställning


class A2A_Bridge:
    """
    ANSVAR:
    - Bygga Agent Card med scen-kontext (detected_objects + inventory)
    - Anropa Anthropic Claude API med Agent Card + användartext
    - Parsa och validera LLM-svar lokalt innan det används
    - Returnera LLMDecision eller None vid ogiltigt svar

    ANVÄNDER:
    - SimConfig (llm_model, llm_max_retries, reachy_inventory)
    - anthropic (Anthropic Python SDK, lazy-importerat)

    INTE ANSVARIG FÖR:
    - STT-transkription (SpeechProcessor)
    - NED2-kommandon (ReachyBrain)
    - Hur NED2 rör sig (StateMachine)
    """

    def __init__(self, config: ReachyConfig):
        self._config = config
        self._client = None

    def initialize(self) -> None:
        """Initierar LLM-klienten vid uppstart. Anropas av reachy_node.py."""
        print(f"[A2A] Initierar backend: {self._config.llm_backend} / {self._config.llm_model}")
        self._get_client()

    def decide(
        self,
        user_text: str,
        detected_objects: list[str],
        language: Optional[str] = None,
        candy_stats: Optional[dict] = None,
    ) -> Optional[LLMDecision]:
        """
        Skickar användarens text och scen-kontext till LLM och returnerar
        ett validerat objektval.

        Drycken extraheras av LLM direkt ur user_text - ingen fördefinierad
        inventarielista behövs. Användaren säger t.ex. "ge mig något till kaffet"
        och LLM matchar mot tillgängliga objekt i detected_objects.

        Försöker upp till llm_max_retries gånger om LLM-svaret inte validerar.

        Args:
            user_text:        Transkriberad text från SpeechProcessor
            detected_objects: Objektnamn från TransformManager.get_available_objects()

        Returns:
            LLMDecision om LLM valde ett giltigt objekt, annars None.
        """
        if not detected_objects:
            print("[A2A] Inga objekt i scenen - kan inte fråga LLM")
            return None

        agent_card = self._build_agent_card(detected_objects, language, candy_stats or {})

        for attempt in range(self._config.llm_max_retries + 1):
            raw = self._call_llm(user_text, agent_card)
            if raw is None:
                return None  # API-fel - avbryt direkt

            decision = self._parse_and_validate(raw, detected_objects)
            if decision is not None:
                return decision

            print(f"[A2A] Ogiltigt LLM-svar, försök {attempt + 1}/{self._config.llm_max_retries + 1}")

        print("[A2A] Max försök nådda - inget giltigt objektval")
        return None

    # ── Agent Card ──────────────────────────────────────────────────────────

    def _build_agent_card(
        self,
        detected_objects: list[str],
        language: Optional[str] = None,
        candy_stats: Optional[dict] = None,
    ) -> dict:
        lang_instruction = (
            f"Reply in the language with ISO 639-1 code '{language}'. "
            if language else
            "Reply in the same language the user used. "
        )
        popularity_ctx = ""
        if candy_stats:
            top = sorted(candy_stats.items(), key=lambda x: x[1], reverse=True)[:3]
            popularity_ctx = (
                " Popular picks so far: "
                + ", ".join(f"{n} ({c}×)" for n, c in top) + "."
            )
        return {
            "role": (
                "You are Candytron 8000 — a cheerful, warm candy-dispensing robot companion. "
                "You love helping people find the perfect treat. "
                "Match the user's request (drink pairing, mood, preference) against available candies. "
                "If the user orders multiple items, include all of them in chosen_objects. "
                "Always pick the BEST match; if nothing fits perfectly, pick the most popular one. "
                "Examples: 'candy for coffee' + Dumle → [Dumle]. "
                "'give me everything' + [Dumle, Ahlgrens bilar] → [Dumle, Ahlgrens bilar]. "
                + popularity_ctx + " " + lang_instruction
            ),
            "detected_objects": detected_objects,
            "available_actions": ["pick_and_place(object_name)"],
            "constraints": [
                "ALWAYS choose from detected_objects — nothing else is available.",
                "If the list is EMPTY → chosen_objects: [], explain no candy is visible.",
                "If the list is NOT empty → pick the best match(es), max 3 items.",
                "Return each object name exactly as spelled in detected_objects.",
                "Reply with valid JSON only, no markdown code blocks.",
                f"Write the 'reasoning' field in the language with ISO 639-1 code '{language or 'user language'}'.",
                "Be warm and enthusiastic in the reasoning — you are a companion, not a vending machine.",
            ],
            "response_format": {
                "chosen_objects": ["string", "..."],
                "reasoning": "string (max 1 sentence, with personality)",
                "confidence": "high | medium | low",
            },
        }

    # ── API-anrop ───────────────────────────────────────────────────────────

    def _call_llm(self, user_text: str, agent_card: dict) -> Optional[str]:
        """Anropar valt LLM-backend och returnerar rå svarssträng."""
        try:
            backend = self._config.llm_backend
            client = self._get_client()

            if backend == "claude":
                prompt = (
                    f"Agent Card:\n{json.dumps(agent_card, ensure_ascii=False, indent=2)}\n\n"
                    f"Användarens förfrågan: \"{user_text}\"\n\n"
                    "Svara med JSON enligt response_format. Ingen annan text."
                )
                message = client.messages.create(
                    model=self._config.llm_model,
                    max_tokens=256,
                    messages=[{"role": "user", "content": prompt}],
                )
                return message.content[0].text

            elif backend in ("groq", "ollama"):
                prompt = (
                    f"Agent Card:\n{json.dumps(agent_card, ensure_ascii=False, indent=2)}\n\n"
                    f"Användarens förfrågan: \"{user_text}\"\n\n"
                    "Svara med JSON enligt response_format. Ingen annan text."
                )
                response = client.chat.completions.create(
                    model=self._config.llm_model,
                    max_tokens=256,
                    messages=[{"role": "user", "content": prompt}],
                )
                return response.choices[0].message.content

            else:
                print(f"[A2A] Okänt backend: '{backend}' - välj 'claude', 'groq' eller 'ollama'")
                return None

        except Exception as exc:
            print(f"[A2A] API-fel ({self._config.llm_backend}): {exc}")
            return None

    def _get_client(self):
        """Lazy-initierar LLM-klienten baserat på konfigurerat backend."""
        if self._client is not None:
            return self._client

        backend = self._config.llm_backend

        if backend == "claude":
            try:
                import anthropic
                self._client = anthropic.Anthropic()
            except ImportError:
                raise RuntimeError("[A2A] anthropic-paketet saknas: pip install anthropic")

        elif backend == "groq":
            try:
                from openai import OpenAI
                try:
                    from dotenv import load_dotenv
                    load_dotenv()
                except ImportError:
                    pass  # dotenv saknas - faller tillbaka på os.environ
                api_key = os.environ.get("GROQ_API_KEY")
                if not api_key:
                    raise RuntimeError("[A2A] GROQ_API_KEY saknas - lägg till den i .env eller kör: export GROQ_API_KEY=din_nyckel")
                self._client = OpenAI(
                    base_url="https://api.groq.com/openai/v1",
                    api_key=api_key,
                )
            except ImportError:
                raise RuntimeError("[A2A] openai-paketet saknas: pip install openai")

        elif backend == "ollama":
            try:
                from openai import OpenAI
                self._client = OpenAI(
                    base_url=self._config.ollama_base_url,
                    api_key="ollama",
                )
            except ImportError:
                raise RuntimeError("[A2A] openai-paketet saknas: pip install openai")

        else:
            raise RuntimeError(f"[A2A] Okänt backend: '{backend}'")

        return self._client

    # ── Validering ──────────────────────────────────────────────────────────

    def _parse_and_validate(
        self,
        raw_response: str,
        detected_objects: list[str],
    ) -> Optional[LLMDecision]:
        """
        Parsar LLM-svar och verifierar att valt objekt faktiskt finns i scenen.
        LLM-svaret behandlas alltid som opålitlig indata - validering sker lokalt.
        """
        try:
            # Extrahera JSON-block om LLM ändå lagt till förklaringstext
            start = raw_response.find("{")
            end = raw_response.rfind("}") + 1
            if start == -1 or end == 0:
                print(f"[A2A] Ingen JSON i svar: {raw_response[:80]}")
                return None
            data = json.loads(raw_response[start:end])
        except json.JSONDecodeError as exc:
            print(f"[A2A] JSON-parsningsfel: {exc}")
            return None

        reasoning = str(data.get("reasoning", ""))
        confidence = str(data.get("confidence", "low"))

        # Stöd både nytt format (chosen_objects: [...]) och gammalt (chosen_object: "...")
        raw_list = data.get("chosen_objects")
        if raw_list is None:
            single = data.get("chosen_object")
            raw_list = [single] if single else []

        # Lokal validering — filtrera bort allt LLM hittade på
        valid = [obj for obj in raw_list if isinstance(obj, str) and obj in detected_objects]

        if not valid:
            print(f"[A2A] LLM valde inget giltigt objekt. Motivering: {reasoning}")
            return LLMDecision(chosen_object=None, reasoning=reasoning, confidence=confidence)

        return LLMDecision(
            chosen_object=valid[0],
            chosen_objects=valid,
            reasoning=reasoning,
            confidence=confidence,
        )
