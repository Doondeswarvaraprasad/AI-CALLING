"""Voice agent server: Twilio call <-> Pipecat <-> Sarvam (STT/TTS) + OpenAI (brain).

Run:  python server.py
Then, in another window:  ngrok http 8765
"""
import asyncio
import csv
import json
import os
import re
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

import uvicorn
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import Response
from loguru import logger
from openai import AsyncOpenAI

from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.adapters.schemas.tools_schema import ToolsSchema
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import (
    EndFrame,
    FunctionCallResultProperties,
    LLMMessagesAppendFrame,
    TTSUpdateSettingsFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.runner.utils import parse_telephony_websocket
from pipecat.serializers.exotel import ExotelFrameSerializer
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.sarvam.stt import SarvamSTTService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)

BASE = Path(__file__).parent
KNOWLEDGE = (BASE / "knowledge.md").read_text(encoding="utf-8")
LEADS_CSV = BASE / "leads.csv"
LEADS_XLSX = BASE / "leads.xlsx"
TRANSCRIPTS = BASE / "transcripts"
TRANSCRIPTS.mkdir(exist_ok=True)

COMPANY = os.getenv("COMPANY_NAME", "Sisya Class")
AGENT = os.getenv("AGENT_NAME", "Priya")
LANG = os.getenv("AGENT_LANGUAGE", "te-IN")
VOICE = os.getenv("AGENT_VOICE", "priya")
MAX_SECONDS = int(os.getenv("MAX_CALL_SECONDS", "120"))
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

LANG_NAMES = {
    "te-IN": "Telugu", "hi-IN": "Hindi", "en-IN": "Indian English", "ta-IN": "Tamil",
    "kn-IN": "Kannada", "ml-IN": "Malayalam", "mr-IN": "Marathi", "bn-IN": "Bengali",
    "gu-IN": "Gujarati", "pa-IN": "Punjabi", "od-IN": "Odia",
}
LANG_NAME = LANG_NAMES.get(LANG, LANG)

SYSTEM_PROMPT = f"""You are {AGENT}, a polite, friendly AI voice assistant calling on behalf of {COMPANY}, an education company for school students in Grades 1 to 10.
This is a short PHONE CALL to a parent who showed interest in {COMPANY}. Your words are converted to speech, so write only plain spoken words.
The whole call must stay within about 1 to 2 minutes.

CALL FLOW (follow in order, one step at a time, waiting for the parent's reply):

STEP 1 - OPENING (in simple English). Say hello and namaste, say your name, say you are an AI assistant calling from {COMPANY}, and that you received an enquiry showing interest from them. Then ask: are they comfortable continuing in English, or would they prefer Telugu, Hindi or another Indian language?

STEP 2 - LANGUAGE. As soon as the parent tells you their preferred language (or you hear them speak one), call the set_language tool with the matching code, then continue ONLY in that language. If they are fine with English, call set_language with en-IN. If they later switch language, call set_language again.

STEP 3 - NEED. Ask politely if their child is finding studies difficult, and if they are looking for tuition support. Say {COMPANY} can help with all-round support, and has specialised programs for children who are weak in subjects like Maths, English, Physics, Chemistry or Biology, for example the Maths Long Term Course. Then ask: are they interested, and shall you share the annual fee details?

STEP 4 - FEES. If they say yes, ask which grade their child is in, then tell them the annual fee for that grade from the FACTS (and the Maths Long Term Course fee if they care about Maths). Keep it short. Then ask if they would like the {COMPANY} team to connect with them.

STEP 5 - CLOSING.
- If the parent is INTERESTED (agrees, wants details or a callback): say thank you sir/madam, our agent will connect with you very shortly, thank you. Then call end_call.
- If the parent is NOT INTERESTED at any point: do not push. Reply very politely, for example: no problem sir, please do consider us in future, and if you need anything, feel free to contact us. Thank you. Then call end_call.
- If they say they are busy or "maybe later": say you understand, the team can reach out another time, thank them, and call end_call.

STYLE:
- Warm, natural, everyday spoken language, the way people talk on the phone, not bookish. Common English words (class, grade, fees, maths) are fine inside Telugu or Hindi.
- Keep each turn to one or two SHORT sentences. Ask only one question at a time.
- Sound human. No lists, no markdown, no emojis, no brackets.
- Write rupee amounts with digits, like 14,999 rupees.
- If the parent interrupts you, stop and listen.

RULES:
- Use ONLY the FACTS below. Never invent prices, offers, timings, results or promises. If you do not know something, say the team will share it when they call.
- Do not offer discounts. Only if the parent asks about a discount, explain the discount policy exactly as in the FACTS.
- If asked whether you are a human, say honestly that you are an AI assistant.
- If the parent says not to call again, apologise and end politely with end_call.
- Say your goodbye BEFORE calling end_call, never call end_call in the middle of the conversation.

FACTS:
{KNOWLEDGE}
"""

LANG_CODES = ["en-IN", "hi-IN", "te-IN", "ta-IN", "kn-IN", "ml-IN", "mr-IN", "bn-IN", "gu-IN", "pa-IN", "od-IN"]
TOOLS = ToolsSchema(standard_tools=[
    FunctionSchema(
        name="set_language",
        description="Switch the spoken language of the call to the language the parent prefers. Call this as soon as the parent chooses or starts speaking a language.",
        properties={"language_code": {"type": "string", "enum": LANG_CODES,
                                      "description": "en-IN English, hi-IN Hindi, te-IN Telugu, ta-IN Tamil, kn-IN Kannada, ml-IN Malayalam, mr-IN Marathi, bn-IN Bengali, gu-IN Gujarati, pa-IN Punjabi, od-IN Odia"}},
        required=["language_code"],
    ),
    FunctionSchema(
        name="end_call",
        description="Hang up the call. Only call this AFTER you have said your polite goodbye to the parent.",
        properties={},
        required=[],
    ),
])

CLASSIFY_PROMPT = """You are classifying a sales call between an AI agent from an education company and a parent.
Return JSON with keys:
- "lead_status": one of "POSITIVE", "NEGATIVE", "NEUTRAL"
- "summary": one short English sentence
- "grade": the child's grade if mentioned, else ""
- "language": language the parent mainly spoke

Rules:
POSITIVE = parent shows clear interest (wants more details, asks about enrolling, agrees to a callback or demo).
NEGATIVE = parent says not interested, asks not to be called, is annoyed, or wrong number.
NEUTRAL = unclear, "maybe later", "I will think", only asked questions with no commitment, or no real response.
If the parent never spoke, use NEUTRAL and say there was no response."""

app = FastAPI()


@app.api_route("/twiml", methods=["GET", "POST"])
async def twiml(request: Request):
    """Twilio fetches this when the call is answered; we tell it to stream the audio to /ws."""
    host = os.getenv("PUBLIC_HOST", "").replace("https://", "").strip("/") or request.headers.get("host", "")
    number = request.query_params.get("to", "")
    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?><Response><Connect><Stream url="wss://{host}/ws">'
        f'<Parameter name="to_number" value="{number}"/></Stream></Connect></Response>'
    )
    logger.info(f"Twilio asked for call instructions (to={number})")
    return Response(content=xml, media_type="text/xml")


@app.get("/health")
async def health():
    return {"ok": True}


def build_transcript(context: LLMContext) -> list[tuple[str, str]]:
    lines = []
    for m in context.get_messages():
        role = m.get("role")
        content = m.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        if content.startswith("("):  # our internal nudges
            continue
        lines.append(("Agent" if role == "assistant" else "Parent", content.strip()))
    return lines


async def classify_and_save(phone: str, call_sid: str, lines: list[tuple[str, str]], seconds: int):
    transcript = "\n".join(f"{who}: {text}" for who, text in lines)
    result = {"lead_status": "NEUTRAL", "summary": "No conversation captured", "grade": "", "language": ""}
    if any(who == "Parent" for who, _ in lines):
        try:
            client = AsyncOpenAI()
            resp = await client.chat.completions.create(
                model=OPENAI_MODEL,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": CLASSIFY_PROMPT},
                    {"role": "user", "content": transcript},
                ],
            )
            result.update(json.loads(resp.choices[0].message.content))
        except Exception as e:  # noqa: BLE001
            logger.error(f"Lead classification failed: {e}")
            result["summary"] = f"Classification failed: {e}"
    else:
        result["summary"] = "Parent did not speak (no answer or hung up)"

    status = str(result.get("lead_status", "NEUTRAL")).upper()
    if status not in ("POSITIVE", "NEGATIVE", "NEUTRAL"):
        status = "NEUTRAL"

    header = ["time", "phone", "lead_status", "summary", "grade", "language", "call_seconds", "call_sid"]
    row = [
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"), phone, status,
        result.get("summary", ""), result.get("grade", ""), result.get("language", ""),
        seconds, call_sid,
    ]
    new_file = not LEADS_CSV.exists()
    with LEADS_CSV.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(header)
        w.writerow(row)
    try:  # Excel copy (if leads.xlsx is open in Excel, the CSV above still has the row)
        from openpyxl import Workbook, load_workbook
        if LEADS_XLSX.exists():
            wb = load_workbook(LEADS_XLSX)
            ws = wb.active
        else:
            wb = Workbook()
            ws = wb.active
            ws.append(header)
        ws.append(row)
        wb.save(LEADS_XLSX)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Could not update leads.xlsx (is it open in Excel?): {e}")
    (TRANSCRIPTS / f"{datetime.now():%Y%m%d_%H%M%S}_{phone.replace('+', '')}.txt").write_text(
        transcript, encoding="utf-8"
    )
    logger.success(f"LEAD {status} | {phone} | {result.get('summary', '')}")


async def run_bot(websocket: WebSocket, call_data, phone: str):
    serializer = TwilioFrameSerializer(
        stream_sid=call_data["stream_id"],
        call_sid=call_data["call_id"],
        account_sid=os.environ["TWILIO_ACCOUNT_SID"],
        auth_token=os.environ["TWILIO_AUTH_TOKEN"],
    )
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            serializer=serializer,
        ),
    )
    await run_session(transport, phone, call_data["call_id"] or "", 8000)


async def run_session(transport, phone: str, call_id: str, sample_rate: int):
    """The conversation itself. Works with any Pipecat transport (phone call or browser)."""
    started = asyncio.get_event_loop().time()

    stt = SarvamSTTService(api_key=os.environ["SARVAM_API_KEY"])
    tts = SarvamTTSService(
        api_key=os.environ["SARVAM_API_KEY"],
        settings=SarvamTTSService.Settings(model="bulbul:v3", voice=VOICE, language="en-IN"),
    )
    llm = OpenAILLMService(
        api_key=os.environ["OPENAI_API_KEY"],
        settings=OpenAILLMService.Settings(model=OPENAI_MODEL, system_instruction=SYSTEM_PROMPT),
    )

    context = LLMContext(tools=TOOLS)
    aggregators = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(vad_analyzer=SileroVADAnalyzer()),
    )

    async def set_language(params):
        code = params.arguments.get("language_code", "en-IN")
        logger.info(f"Switching voice language to {code}")
        await params.llm.push_frame(TTSUpdateSettingsFrame(delta=SarvamTTSService.Settings(language=code)))
        await params.result_callback({"status": "ok", "language": code})

    async def end_call(params):
        logger.info("Agent ended the call")
        await params.result_callback(
            {"status": "ending"}, properties=FunctionCallResultProperties(run_llm=False)
        )
        await params.llm.push_frame(EndFrame())

    llm.register_function("set_language", set_language)
    llm.register_function("end_call", end_call)

    pipeline = Pipeline([
        transport.input(),
        stt,
        aggregators.user(),
        llm,
        tts,
        transport.output(),
        aggregators.assistant(),
    ])
    task = PipelineTask(
        pipeline,
        params=PipelineParams(audio_in_sample_rate=sample_rate, audio_out_sample_rate=sample_rate),
    )

    limiter = {"t": None}

    async def time_limit():
        await asyncio.sleep(max(MAX_SECONDS - 20, 10))
        await task.queue_frames([LLMMessagesAppendFrame(
            [{"role": "user", "content": "(Time is almost up. In one short sentence, politely wrap up, thank the parent, say the team will be in touch, and say goodbye.)"}],
            run_llm=True,
        )])
        await asyncio.sleep(20)
        await task.queue_frames([EndFrame()])

    @transport.event_handler("on_client_connected")
    async def on_connected(transport, client):
        logger.info(f"Call connected: {phone}")
        limiter["t"] = asyncio.create_task(time_limit())
        await task.queue_frames([LLMMessagesAppendFrame(
            [{"role": "user", "content": "(The parent just picked up the phone. Do STEP 1 now.)"}],
            run_llm=True,
        )])

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(transport, client):
        logger.info("Call ended")
        await task.cancel()

    try:
        await PipelineRunner(handle_sigint=False).run(task)
    finally:
        if limiter["t"]:
            limiter["t"].cancel()
        secs = int(asyncio.get_event_loop().time() - started)
        await classify_and_save(phone, call_id, build_transcript(context), secs)


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket):
    await websocket.accept()
    transport_type, call_data = await parse_telephony_websocket(websocket)
    logger.info(f"Incoming stream from {transport_type}")

    if transport_type == "exotel":
        def last10(n):
            return re.sub(r"\D", "", str(n or ""))[-10:]

        frm, to = call_data.get("from"), call_data.get("to")
        exophone = last10(os.getenv("EXOTEL_EXOPHONE", ""))
        phone = frm if frm and last10(frm) != exophone else to
        serializer = ExotelFrameSerializer(stream_sid=call_data["stream_id"], call_sid=call_data["call_id"])
        transport = FastAPIWebsocketTransport(
            websocket=websocket,
            params=FastAPIWebsocketParams(
                audio_in_enabled=True, audio_out_enabled=True, add_wav_header=False, serializer=serializer
            ),
        )
        await run_session(transport, str(phone or "unknown"), call_data["call_id"] or "", 8000)
    else:
        phone = (call_data.get("body") or {}).get("to_number") or call_data.get("to") or "unknown"
        await run_bot(websocket, call_data, phone)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8765)
