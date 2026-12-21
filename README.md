# IPL Mega Auction Arena (v4 — 3D Ballroom POV + Circular-Dais Tabletop + Random Set Order)

A mobile-first, installable PWA for running live IPL 2027 Mega Auctions and Custom Auctions with friends — ready to export squads directly into **Cricket 26**.

## What's New in v4
- **Random Player Order Within Every Set:** Every auction now shuffles players randomly inside their own set while keeping the set progression fixed (`Marquee` → `Capped Batters` → `Wicketkeepers` → `All-Rounders` → `Capped Pacers` → `Capped Spinners` → `Uncapped Gems`). Works for Online rooms (`main.py`), Offline Solo & Tabletop (`index.html`), and uploaded custom CSV pools.
- **Save-Safe & Undo-Safe Shuffling:** Shuffling runs once at auction start, so resuming saved sessions keeps the exact remaining order and `Undo Last Sale` continues tracking the right player indexes.
- **Service Worker Cache Bumped (`v4`):** Installed Home Screen apps automatically purge older `v1`/`v2`/`v3` caches when reopened online.

## Full Feature Highlights
- **3D Architectural Ballroom POV (Online & Solo):**
  - Ceiling lighting rig, truss cables, volumetric spotlight cones, and suspended curved LED Jumbotron (Gold/Silver/Bronze holo cards, Bidding War glow, specialist-fair `OVR` ratings).
  - Elevated stepped marble **Auctioneer Podium Stage** with velvet drapes, spotlight cone, auctioneer silhouette, animated raising/slamming gavel + shockwave ring, walnut & brass lectern with live price ticker, and live callout speech bubble.
  - Dynamic sweeping spotlight beam tracking the leading desk, curved 2-tier rival amphitheater with rising mini-paddles, angled foreground franchise desk with brass-rimmed illuminated nameplate, tilted 3-tab **War Tablet (`MY SQUAD / SCOUT / FEED`)**, sculpted **3D handled bidding paddle** (tap or swipe up), and live `[📐]` Studio / Blueprint Wireframe toggle.
- **Overhead Ballroom Tabletop (2–4 Friends • 1 Phone • Offline):**
  - Circular central marble dais with SVG 360° countdown halo, sweeping floor spotlight beam, live `4-Corners` / `4-Sides` layout flip, multi-touch `pointerdown` inward-sliding paddles, rotated My Squad sheets, and Host Desk access.
- **All-Human Essentials (Online + Offline):**
  - Specialist-fair `OVR` & card tiers across 265 real IPL 2027 players (`Virat Kohli 96`, `Jasprit Bumrah 98`, `Abhishek Sharma 93`, `Shivam Dube 90`, `Tim David 87`).
  - Post-hammer **Undo Last Sale**, searchable **Pick / Recall Player** nomination picker, 1-tap **Recall All Unsold**, explicit **Fill empty seats with AI Bots** toggle (defaults OFF for all-human rooms), **Bid Increment Ladder** (`Fast` vs `Official IPL`), custom-CSV `min_base_price()` purse-lock completion fix, and 1-click **Cricket 26** Checklist copy & CSV export.

## Deploy Free on Render (GitHub + Render)
1. Extract `ipl_auction_arena_deploy-v4.zip` so all 6 core files sit flat inside one folder (`main.py`, `index.html`, `players.json`, `requirements.txt`, `manifest.json`, `sw.js`).
2. Open `github.com` in Chrome (turn on **Desktop site** on phone) → open/create your repo → **Add file → Upload files** → upload all extracted files → **Commit changes**.
3. Open `render.com` → **New → Web Service** → connect your GitHub repo:
   - **Language:** `Python 3`
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Instance Type:** `Free`
4. Share your `https://your-app.onrender.com` link in WhatsApp! Everyone opens it and taps **Add to Home Screen** for full-screen standalone mode.

*Note on Render's Free tier:* Free web services spin down after 15 minutes without inbound HTTP requests or WebSocket messages (taking about a minute to wake up) and do not persist local disk files across restarts. While an auction is open, this app sends WebSocket pings every 24 seconds to stay awake. Use **⚙ Host Desk → 💾 Download Backup** after marquee rounds in long online auctions for safety.

## Run Locally (Optional)
```bash
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```
Open `http://localhost:8000`.
