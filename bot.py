"""Browser test version: talk to the agent with your laptop microphone (no phone call needed).

Run:  python bot.py
Open: http://localhost:7860/client  (use Chrome, allow the microphone)
"""
import os

from dotenv import load_dotenv

load_dotenv()

from loguru import logger

from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.transports.base_transport import TransportParams

from server import run_session

transport_params = {
    "webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True),
}


async def bot(runner_args: RunnerArguments):
    transport = await create_transport(runner_args, transport_params)
    logger.info("Browser test session started")
    await run_session(transport, os.getenv("TEST_PHONE_LABEL", "BROWSER-TEST"), "browser", 16000)


if __name__ == "__main__":
    from pipecat.runner.run import main

    main()
