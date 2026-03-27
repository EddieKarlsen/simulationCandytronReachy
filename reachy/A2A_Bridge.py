"""
A2A_Bridge.py - Kommunikation mellan Reachy och LLM (Anthropic Claude)

Bygger Agent Card med scen-kontext, skickar till Claude API,
och validerar svaret lokalt innan det vidarebefordras till NED2.
"""

import json
from dataclasses import dataclass
from typing import Optional
from config import ReachyConfig


@dataclass
class LLMDecision:
    """Validerat och verifierat beslut från LLM."""
    chosen_object: Optional[str]  # Exakt objektnamn från detected_objects, eller None om inget passade
    reasoning: str                # LLMs motivering (visas för användaren)
    confidence: str               # "high" | "medium" | "low"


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
        # Anthropic-klienten initieras lazy för att inte krascha om API-nyckeln saknas vid start
        self._client = None

    def decide(
        self,
        user_text: str,
        detected_objects: list[str],
    ) -> Optional[LLMDecision]:
        """
        Skickar användarens text och scen-kontext till LLM och returnerar
        ett validerat objektval.

        Drycken extraheras av LLM direkt ur user_text — ingen fördefinierad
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
            print("[A2A] Inga objekt i scenen — kan inte fråga LLM")
            return None

        agent_card = self._build_agent_card(detected_objects)

        for attempt in range(self._config.llm_max_retries + 1):
            raw = self._call_llm(user_text, agent_card)
            if raw is None:
                return None  # API-fel — avbryt direkt

            decision = self._parse_and_validate(raw, detected_objects)
            if decision is not None:
                return decision

            print(f"[A2A] Ogiltigt LLM-svar, försök {attempt + 1}/{self._config.llm_max_retries + 1}")

        print("[A2A] Max försök nådda — inget giltigt objektval")
        return None

    # ── Agent Card ──────────────────────────────────────────────────────────

    def _build_agent_card(self, detected_objects: list[str]) -> dict:
        """
        Bygger Agent Card enligt A2A-protokollet.

        Ingen fördefinierad dryck-lista — LLM extraherar drycken ur
        användarens eget yttrande (user_text). Det gör systemet flexibelt
        för valfri dryck utan konfiguration.
        """
        return {
            "role": (
                "Du är en assistent som hjälper till att välja rätt godis till en dryck. "
                "Användaren berättar vad de dricker i sin förfrågan — extrahera drycken "
                "därifrån och matcha mot tillgängliga godistyper baserat på smakprofil. "
                "Du får ENDAST välja objekt som finns i listan detected_objects. "
                "Om inget passar, returnera null för chosen_object och förklara varför."
            ),
            "detected_objects": detected_objects,
            "available_actions": ["pick_and_place(object_name)"],
            "constraints": [
                "Välj ALDRIG ett objekt som inte finns i detected_objects.",
                "Returnera exakt objektnamn som det stavas i detected_objects.",
                "Om du är osäker, välj inget och förklara varför.",
                "Svara alltid med giltig JSON utan markdown-kodblock.",
            ],
            "response_format": {
                "chosen_object": "string eller null",
                "reasoning": "string",
                "confidence": "high | medium | low",
            },
        }

    # ── API-anrop ───────────────────────────────────────────────────────────

    def _call_llm(self, user_text: str, agent_card: dict) -> Optional[str]:
        """Anropar Claude API och returnerar rå svarssträng."""
        try:
            client = self._get_client()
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
        except Exception as exc:
            print(f"[A2A] API-fel: {exc}")
            return None

    def _get_client(self):
        """Lazy-initierar Anthropic-klienten."""
        if self._client is None:
            try:
                import anthropic
                self._client = anthropic.Anthropic()
            except ImportError:
                raise RuntimeError("[A2A] anthropic-paketet saknas: pip install anthropic")
        return self._client

    # ── Validering ──────────────────────────────────────────────────────────

    def _parse_and_validate(
        self,
        raw_response: str,
        detected_objects: list[str],
    ) -> Optional[LLMDecision]:
        """
        Parsar LLM-svar och verifierar att valt objekt faktiskt finns i scenen.
        LLM-svaret behandlas alltid som opålitlig indata — validering sker lokalt.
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

        chosen = data.get("chosen_object")
        reasoning = str(data.get("reasoning", ""))
        confidence = str(data.get("confidence", "low"))

        if chosen is None:
            print(f"[A2A] LLM valde inget objekt. Motivering: {reasoning}")
            return LLMDecision(chosen_object=None, reasoning=reasoning, confidence=confidence)

        # Lokal validering — litar aldrig blindt på LLM
        if chosen not in detected_objects:
            print(f"[A2A] '{chosen}' finns inte i scenen {detected_objects}")
            return None

        return LLMDecision(
            chosen_object=chosen,
            reasoning=reasoning,
            confidence=confidence,
        )
