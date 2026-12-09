# Laya — Personal AI Tourist Guide & MCP Server

Laya is an interactive, authenticated **AI Tourist Guide** web application and **Model Context Protocol (MCP) Server** powered by **FastAPI**, **MongoDB Atlas**, **Three.js**, and live zero-key open travel APIs (**OpenStreetMap**, **Wikipedia**, **Open-Meteo**, and **Open ER-API / Frankfurter** live FX).

---

## Key Features

- **Authentication First**: Sign In / Create Account backed by salted `scrypt` password hashing and MongoDB Atlas session tokens.
- **2-Step Conversational Trip Planner**:
  1. **"Plan your trip to `_____`"** — supports both short place names and long 4,000-character trip descriptions, with **live place disambiguation autocomplete** (e.g., picking *Nandi Hills, Karnataka, India* vs *Nandi Hills, Kenya*, or *Mysuru, India*).
  2. **Travel Dates & Multi-Currency Budget** — supports **12 live currencies** (`USD`, `INR`, `EUR`, `GBP`, `JPY`, `AED`, `AUD`, `CAD`, `SGD`, `THB`, `CHF`, `KRW`) with real-time exchange rate conversion.
- **Expressive AI Tourist Guide**:
  - Greets users warmly with **regional greetings & local slang** (e.g., *Vanakkam* for Chennai, *Kya bhidu* for Mumbai, *Namaskara macha* for Bengaluru, *Bonjour* for Paris, *Konnichiwa* for Tokyo), name compliments, and internal name-based persona tone.
  - Builds a day-by-day tourist guide with morning/afternoon/evening stops, stays within budget, Google Maps & Wikipedia links, and a conversational **AI Guide Chat** (up to 8,000 characters) that can customize and re-save your itinerary.
- **Precise Live Weather**: Current conditions (`temp`, `feels like`, `humidity`, `wind`) plus daily forecast (`min/max`, `rain %`, `UV index`, `sunrise/sunset`) via Open-Meteo.
- **13 MCP Tools**: Full MCP Server (`main.py`) for AI clients and MCP Inspector.
- **Transport Fare Search**: Compare configured one-way flight fares and see explicit availability for flights, buses, and trains. This feature searches only; it does not book or reserve tickets.

---

## Step-by-Step Guide to Clone & Run

### Prerequisites

- **Python 3.11+** installed (`python --version`)
- **Git** installed (`git --version`)
- A free **MongoDB Atlas** cluster (or local MongoDB instance)

---

### Step 1: Clone the Repository

```bash
git clone https://github.com/Pshashanka19-afk/Travel-pilot.git Laya
cd Laya
```

---

### Step 2: Create a Virtual Environment & Install Dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

### Step 3: Set Up MongoDB Atlas & Environment Variables

1. Log in to [MongoDB Atlas](https://cloud.mongodb.com/).
2. Create or select your cluster → click **Connect** → **Drivers** → **Python**.
3. Create a database user with read/write permissions for the `laya` database.
4. Under **Network Access**, add your current IP address (or `0.0.0.0/0` for development).
5. Copy `.env.example` to `.env`:

   **Windows (PowerShell):**
   ```powershell
   Copy-Item .env.example .env
   ```

   **macOS / Linux:**
   ```bash
   cp .env.example .env
   ```

6. Open `.env` and replace `<username>`, `<password>`, and `<cluster-url>` in `MONGODB_URI`:

   ```env
   MONGODB_URI=mongodb+srv://<username>:<password>@<cluster-url>/?retryWrites=true&w=majority
   MONGODB_DATABASE=laya

   # Optional keys (OpenStreetMap, Wikipedia, Open-Meteo, and live FX work with zero API keys!)
   GOOGLE_PLACES_API_KEY=
   AMADEUS_CLIENT_ID=
   AMADEUS_CLIENT_SECRET=
   AMADEUS_BASE_URL=https://test.api.amadeus.com
   ```

> **Security Note**: `.env` is excluded by `.gitignore`. Never commit real credentials to Git.

---

### Step 4: Run the Website & FastAPI Backend

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\python.exe run_api.py
```

**macOS / Linux:**
```bash
.venv/bin/python run_api.py
```

Then open your browser to:
- **Laya Website UI:** `http://127.0.0.1:8000`
- **Interactive Swagger API Docs:** `http://127.0.0.1:8000/docs`
- **Health Check:** `http://127.0.0.1:8000/api/health`

*(To run on a different port, set `API_PORT=8001` before running `run_api.py`.)*

---

### Step 5: Run Automated Tests (No Live DB or Network Needed)

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

---

### Step 6 (Optional): Run as an MCP Server

To start the MCP server over `stdio`:
```powershell
.\.venv\Scripts\python.exe main.py
```

To inspect MCP tools in a browser using MCP Inspector:
```powershell
npx.cmd --yes @modelcontextprotocol/inspector ".\.venv\Scripts\python.exe" main.py
```

---

## MongoDB Collections (Auto-Initialized)

On startup, Laya creates and indexes these collections in `laya`:
`users`, `sessions`, `user_preferences`, `hotel_searches`, `place_searches`, `trips`, `itineraries`, and `bookings`.

## Transport Fare Search

## Local Voice Assistant (Optional Ollama) & Cloud Deployment

Laya uses an **optional** local Ollama model (`LOCAL_AI_URL`, `LOCAL_AI_MODEL`) for voice
transcript intent parsing when running on your local computer (`ENVIRONMENT=development`):

```powershell
ollama run qwen3:4b
```

- **Local Development:** With `ENVIRONMENT=development` (default), Laya uses
  `LOCAL_AI_URL=http://127.0.0.1:11434` and `LOCAL_AI_MODEL=qwen3:4b` (configurable in `.env`).
  If Ollama is stopped, Laya never crashes and shows a friendly status message while keeping
  all trip planning, AI Guide chat, budget optimization, hidden gems, and fare comparison active.
- **Production Deployment (Render):** Set `ENVIRONMENT=production` and `LOCAL_AI_ENABLED=false`
  (or use the included `render.yaml` Blueprint). In production, Laya skips localhost Ollama
  completely—never depending on your personal laptop—and reports voice status cleanly via
  `GET /api/agent/voice-status` without fabricating mock AI responses.
  Render builds with `pip install -r requirements.txt` and starts with
  `uvicorn laya.api.app:app --host 0.0.0.0 --port $PORT`.

The authenticated website includes a **Fare Search** page and the REST endpoint
`POST /api/fares/search`. Provide `origin`, `destination`, `travel_date` (`YYYY-MM-DD`),
and `mode` (`flights`, `buses`, `trains`, or `all`). Browser location is requested only
after you sign in so the home screen can show local time and weather; the browser asks
permission first. The one-time position is reverse-geocoded with OpenStreetMap
Nominatim to a nearby city and is not stored. Fare Search also has a separate **Use my
current location** action, and its displayed city can be edited before searching.

Flights use the documented Amadeus Airport & City Search and Flight Offers APIs when
`AMADEUS_CLIENT_ID` and `AMADEUS_CLIENT_SECRET` are configured. Set those credentials
in `.env` (the existing `AMADEUS_BASE_URL` defaults to Amadeus test environment).
Amadeus test-environment offers are labeled **estimated** because they are test data;
production live fare coverage requires an eligible production Amadeus account and
`AMADEUS_BASE_URL=https://api.amadeus.com`.
For Indian trains, create a key through the [RailCore developer portal](https://railcore.tech/developers/irctc-api) and set `RAILCORE_API_KEY` in `.env`. RailCore provides documented
station lookup and route fare APIs; its free plan has usage limits and you must obtain
your own key from its developer portal. RailCore is an independent provider, not
affiliated with IRCTC or Indian Railways, and states that reservation fare data is
aggregated from external sources and is not authoritative. Confirm details through
official railway channels. Search results include train, station, schedule, class,
fare, source, and retrieval time. No ticket is booked, sold, or reserved.
Free and Starter keys use the API key alone. Growth, Scale, and Enterprise keys require
their separately issued HMAC signing secret; set it as `RAILCORE_HMAC_SECRET`. The
backend signs requests and never sends that secret to the browser. A 401/403 response
in Fare Search explains whether to check the key, signature, plan, or API scopes.

Bus fares remain unavailable because no provider integration is configured. The API
and UI explain missing providers and never return invented fares. When offers from
multiple modes are returned, Laya picks a **best balanced option** using a
transparent 60% fare / 40% duration score, converting currencies with the existing FX
service when needed. It only compares modes with provider results, so it reports an
incomplete comparison while bus fares are unavailable; it will not call one mode the
overall best in that case.

The guide also includes curated local transit systems and regional dishes for major
Indian cities, such as Mysore pak in Mysuru. These are city-level tips, not live route,
service, restaurant, or opening-hour data. It links out to map searches for current
local transit. When a configured restaurant source supplies ratings, chat can surface
its highest-rated nearby result; otherwise it identifies restaurant listings without
claiming one is the best. The guide uses existing itinerary and weather data for day
and time-of-day suggestions. It does not train or fine-tune a language model.

Fare availability depends on provider access, route, and date; this feature does not
cache or invent fares.
