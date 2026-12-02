# Hosting YugKrit

YugKrit is a Flask app with a database. It needs a host that runs Python all the time and
gives you a Postgres database. **Render** does both for free. Vercel and Netlify do not fit:
they run short-lived functions and cannot keep a SQLite file or uploaded files.

## Deploy on Render (about 10 minutes)

1. Push this folder to GitHub (the `.env` file is ignored, so no secrets go up).
2. On https://render.com choose **New + > Blueprint** and pick the repo. Render reads `render.yaml`
   and creates the web service and the Postgres database for you.
3. Wait for the build. Open the URL Render gives you. `/healthz` should show `{"status":"ok"}`.
4. Log in with a demo account (see below).

No Blueprint? Create a Web Service by hand with:
- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn --preload --workers 2 --bind 0.0.0.0:$PORT app:app`
- Env vars: `FLASK_ENV=production`, `SECRET_KEY=<long random text>`, `DATABASE_URL=<Postgres URL>`,
  `WHATSAPP_PROVIDER=console`, `AUTO_SEED=1`

## Demo mode vs real mode

| Setting | Demo (default in render.yaml) | Real use |
|---|---|---|
| `WHATSAPP_PROVIDER` | `console`: the OTP is shown on screen | `cloud_api` + the three `WHATSAPP_*` values |
| `AUTO_SEED` | `1`: creates the demo accounts in an empty database | remove it, then create real admins |

**Demo accounts have public passwords** (they are in `database/seed.py`). That is fine for a
hackathon demo. Do not keep them on a site with real users.

## Things to know on the free plan

- The free web service sleeps after a while with no visits. The first visit then takes ~30 seconds.
- The free Postgres database has a time limit. Check Render's current free-plan rules and
  export your data (or move to a paid plan) before it expires.
- **Uploaded files (evidence, documents) are saved on the server disk, which is wiped on every
  deploy.** For a demo this is OK. For real use, move uploads to object storage (S3, Cloudinary).
- Maps and charts load from public CDNs, so the browser needs internet.

## Run locally

```
python -m venv venv && venv\Scripts\activate        (Linux/Mac: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env                              (Linux/Mac: cp)
python database/seed.py
python app.py
```
Open http://127.0.0.1:5000. Run the tests with `pip install pytest` then `pytest`.
