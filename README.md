# Sisya voice agent (test)

Setup (once):
  1. Install Python 3.11-3.13 from python.org (tick "Add Python to PATH").
  2. Open Command Prompt in this folder and run:
       python -m venv venv
       venv\Scripts\activate
       pip install -r requirements.txt
  3. Fill in the keys in the file named .env

Every test:
  Window 1:  run_server.bat
  Window 2:  ngrok http 8765      -> copy the "Forwarding" address (https://xxxx.ngrok-free.app), put xxxx.ngrok-free.app in PUBLIC_HOST in .env, save
  Window 3:  venv\Scripts\activate  then  python make_call.py +91XXXXXXXXXX

Results: leads.csv (POSITIVE / NEGATIVE / NEUTRAL) and the transcripts folder.
Edit knowledge.md to change fees/facts. Edit .env for voice, language, call length.
