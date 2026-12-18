"""Place an outbound test call.  Usage:  python make_call.py +91XXXXXXXXXX [+91YYYYYYYYYY ...]"""
import os
import sys
import time
from urllib.parse import quote

from dotenv import load_dotenv
from twilio.rest import Client

load_dotenv()

host = os.environ.get("PUBLIC_HOST", "").replace("https://", "").replace("wss://", "").strip("/")
if not host:
    sys.exit("Set PUBLIC_HOST in .env to your ngrok address (e.g. abc123.ngrok-free.app) and try again.")
if len(sys.argv) < 2:
    sys.exit("Usage: python make_call.py +91XXXXXXXXXX")

client = Client(os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"])
sender = os.environ["TWILIO_PHONE_NUMBER"]

for number in sys.argv[1:]:
    url = f"https://{host}/twiml?to={quote(number)}"
    call = client.calls.create(to=number, from_=sender, url=url, method="POST")
    print(f"Calling {number} ... (call id {call.sid})")
    if len(sys.argv) > 2:
        time.sleep(150)  # wait for the call to finish before the next one
