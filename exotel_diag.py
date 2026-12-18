"""Tries several request variants against Exotel to find which one is accepted. Prints no secrets.
Usage: python exotel_diag.py 08688922852   (it may place a REAL call if a variant works - answer it!)"""
import os, sys, requests
from dotenv import load_dotenv
load_dotenv()
sid = os.environ["EXOTEL_ACCOUNT_SID"]; app = os.environ["EXOTEL_APP_ID"]
auth = (os.environ["EXOTEL_API_KEY"], os.environ["EXOTEL_API_TOKEN"])
exo = os.environ["EXOTEL_EXOPHONE"]
num = sys.argv[1]
d = "".join(c for c in num if c.isdigit())[-10:]
for k in ("EXOTEL_API_KEY","EXOTEL_API_TOKEN"):
    v=os.environ[k]; print(k, "len", len(v), "looks like placeholder:", v.lower().startswith(("your","xxx")) or "_" in v and v.islower())
h0 = os.getenv("EXOTEL_SUBDOMAIN", "api.exotel.com")
try:
    r = requests.get(f"https://{h0}/v1/Accounts/{sid}/Calls.json?PageSize=1", auth=auth, timeout=15)
    print("credentials check (list calls):", r.status_code, r.text[:160].replace("\n"," "))
except Exception as e:
    print("credentials check failed:", e)
print("sid:", sid, "| app:", app, "| exophone:", exo, "| to:", num)
urls = {
 "http": f"http://my.exotel.com/{sid}/exoml/start_voice/{app}",
 "https": f"https://my.exotel.com/{sid}/exoml/start_voice/{app}",
}
variants = []
for un, u in urls.items():
    for fn, f in {"plus91": "+91"+d, "0": "0"+d, "10": d}.items():
        for cn, c in {"exo": exo}.items():
            variants.append((f"url={un} from={fn} caller={cn}", {"From": f, "CallerId": c, "Url": u}))
variants.append(("minimal + CallType", {"From": "0"+d, "CallerId": exo, "Url": urls["http"], "CallType": "trans"}))
hosts = [os.getenv("EXOTEL_SUBDOMAIN", "api.exotel.com")]
if "api.in.exotel.com" not in hosts: hosts.append("api.in.exotel.com")
for h in hosts:
    for name, data in variants:
        try:
            r = requests.post(f"https://{h}/v1/Accounts/{sid}/Calls/connect.json", auth=auth, data=data, timeout=15)
        except Exception as e:
            print(h, "|", name, "-> error", type(e).__name__); continue
        print(h, "|", name, "->", r.status_code, r.text[:140].replace("\n", " "))
        if r.status_code in (200, 202):
            print("\n*** WORKS: ", h, name, "\nStopping so only one call is placed."); sys.exit()
