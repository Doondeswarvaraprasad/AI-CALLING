"""Place an outbound test call through Exotel.  Usage:  python make_call_exotel.py 08688922852
Exotel first rings the number, then (when answered) runs your flow (the Voicebot applet -> our agent)."""
import os
import sys

import requests
from dotenv import load_dotenv

load_dotenv()

need = ["EXOTEL_ACCOUNT_SID", "EXOTEL_API_KEY", "EXOTEL_API_TOKEN", "EXOTEL_EXOPHONE", "EXOTEL_APP_ID"]
missing = [k for k in need if not os.getenv(k)]
if missing:
    sys.exit("Missing in .env: " + ", ".join(missing))
if len(sys.argv) < 2:
    sys.exit("Usage: python make_call_exotel.py 08688922852")

sid = os.environ["EXOTEL_ACCOUNT_SID"]
host = os.getenv("EXOTEL_SUBDOMAIN", "api.exotel.com")
def e164(n):
    d = "".join(c for c in n if c.isdigit())
    return "+91" + d[-10:]


for number in sys.argv[1:]:
    r = requests.post(
        f"https://{host}/v1/Accounts/{sid}/Calls/connect.json",
        auth=(os.environ["EXOTEL_API_KEY"], os.environ["EXOTEL_API_TOKEN"]),
        data={
            "From": e164(number),
            "CallerId": os.environ["EXOTEL_EXOPHONE"],
            "Url": f"http://my.exotel.com/{sid}/exoml/start_voice/{os.environ['EXOTEL_APP_ID']}",
            "CallType": "trans",
        },
        timeout=30,
    )
    print(f"Calling {number} ... HTTP {r.status_code}")
    print(r.text[:600])
