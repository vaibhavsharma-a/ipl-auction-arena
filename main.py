import asyncio
import copy
import json
import os
import random
import string
import time
from typing import Dict, List, Optional, Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PLAYERS_FILE = os.path.join(BASE_DIR, "players.json")
BACKUP_FILE = os.path.join("/tmp", "ipl_auction_rooms_backup.json")

app = FastAPI(title="IPL Mega Auction Arena")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 10 Official IPL Franchises
DEFAULT_FRANCHISES = [
    {"id": "CSK", "code": "CSK", "name": "Chennai Super Kings", "color": "#f9cd05", "accent": "#1c4da1"},
    {"id": "MI",  "code": "MI",  "name": "Mumbai Indians",      "color": "#006cb7", "accent": "#d1ab3e"},
    {"id": "RCB", "code": "RCB", "name": "Royal Challengers",   "color": "#ec1c24", "accent": "#d4af37"},
    {"id": "KKR", "code": "KKR", "name": "Kolkata Knight Riders","color": "#7b3fe4", "accent": "#f3c64f"},
    {"id": "SRH", "code": "SRH", "name": "Sunrisers Hyderabad", "color": "#ff6a00", "accent": "#222222"},
    {"id": "RR",  "code": "RR",  "name": "Rajasthan Royals",    "color": "#e91e8c", "accent": "#254aa5"},
    {"id": "DC",  "code": "DC",  "name": "Delhi Capitals",      "color": "#1769ff", "accent": "#ef1b23"},
    {"id": "PBKS","code": "PBKS","name": "Punjab Kings",        "color": "#ed1b24", "accent": "#d8b467"},
    {"id": "GT",  "code": "GT",  "name": "Gujarat Titans",      "color": "#38bdf8", "accent": "#d4af37"},
    {"id": "LSG", "code": "LSG", "name": "Lucknow Super Giants","color": "#06b6d4", "accent": "#f97316"},
]

def load_default_players() -> List[dict]:
    with open(PLAYERS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

DEFAULT_PLAYERS = load_default_players()

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#05070c"/>
    </linearGradient>
    <linearGradient id="gold" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#fde68a"/>
      <stop offset="50%" stop-color="#f59e0b"/>
      <stop offset="100%" stop-color="#b45309"/>
    </linearGradient>
  </defs>
  <rect width="512" height="512" rx="112" fill="url(#bg)"/>
  <rect x="24" y="24" width="464" height="464" rx="92" fill="none" stroke="url(#gold)" stroke-width="10" opacity="0.7"/>
  <g transform="translate(256 235) rotate(-35)">
    <rect x="-88" y="-36" width="176" height="72" rx="18" fill="url(#gold)"/>
    <rect x="-102" y="-44" width="24" height="88" rx="10" fill="#fef3c7"/>
    <rect x="78" y="-44" width="24" height="88" rx="10" fill="#fef3c7"/>
    <rect x="-14" y="34" width="28" height="150" rx="14" fill="#d97706"/>
  </g>
  <rect x="120" y="370" width="272" height="32" rx="16" fill="url(#gold)" opacity="0.95"/>
  <text x="256" y="454" text-anchor="middle" font-family="system-ui,sans-serif" font-weight="900" font-size="44" fill="#fef3c7" letter-spacing="6">AUCTION</text>
</svg>"""


def bid_increment(current_lakhs: int, mode: str = "fast") -> int:
    if mode == "ipl":
        if current_lakhs < 100:
            return 5
        if current_lakhs < 200:
            return 10
        if current_lakhs < 500:
            return 20
        return 25
    # Fast game mode
    if current_lakhs < 200:
        return 20
    if current_lakhs < 500:
        return 25
    return 50


def shuffle_within_sets(player_list: List[dict]) -> List[dict]:
    groups: Dict[str, List[dict]] = {}
    for p in player_list:
        groups.setdefault(p.get("set", "General"), []).append(p)
    out: List[dict] = []
    for grp in groups.values():
        random.shuffle(grp)
        out.extend(grp)
    return out


def preset_defaults(preset: str) -> dict:
    presets = {
        "5":     {"min_squad": 5,  "max_squad": 5,  "purse": 4500,  "max_os": 2},
        "7":     {"min_squad": 7,  "max_squad": 7,  "purse": 6000,  "max_os": 3},
        "11":    {"min_squad": 11, "max_squad": 11, "purse": 8500,  "max_os": 4},
        "18-25": {"min_squad": 18, "max_squad": 25, "purse": 13000, "max_os": 8},
    }
    return presets.get(preset, presets["18-25"])


class AuctionRoom:
    def __init__(self, code: str, host_client_id: str, host_name: str):
        self.code = code
        self.host_client_id = host_client_id
        self.created_at = time.time()
        self.lock = asyncio.Lock()
        self.connections: Dict[str, WebSocket] = {}
        self.client_names: Dict[str, str] = {host_client_id: host_name}
        self.client_teams: Dict[str, Optional[str]] = {}
        self.timer_task: Optional[asyncio.Task] = None

        self.settings = {
            "rule_mode": "ipl",       # "ipl" or "custom"
            "team_count": 10,
            "squad_preset": "18-25",  # "5", "7", "11", "18-25"
            "min_squad": 18,
            "max_squad": 25,
            "purse": 13000,           # lakhs (130 Cr)
            "max_os": 8,
            "timer_sec": 12,
            "accelerated": False,
            "increment_mode": "fast", # "fast" (+20L/+25L/+50L) or "ipl" (+5L/+10L/+20L/+25L)
            "fill_bots": False,       # Explicit opt-in so all-human rooms never silently spawn bots
        }
        self.selected_ids: List[str] = [f["id"] for f in DEFAULT_FRANCHISES]
        self.teams: List[dict] = self._build_teams(self.selected_ids)
        self.players: List[dict] = copy.deepcopy(DEFAULT_PLAYERS)

        # Auction live state
        self.status = "lobby"  # lobby, live, paused, complete
        self.current_idx = -1
        self.current_bid = 0
        self.highest_bidder: Optional[str] = None
        self.bid_count_on_lot = 0
        self.passed_teams: List[str] = []
        self.timer_remaining = 0.0
        self.timer_total = 12.0
        self.lot_history: List[dict] = []  # Undo stack for current lot
        self.sale_history: List[dict] = [] # Undo stack for completed lots (SOLD / UNSOLD)
        self.feed: List[dict] = []
        self.sold_count = 0
        self.unsold_count = 0
        self.last_event: Optional[dict] = None
        self.biggest_war = {"player": None, "bids": 0, "price": 0, "team": None}
        self.most_expensive = {"player": None, "price": 0, "team": None}
        self.bot_cooldown = 0.0

    def _build_teams(self, ids: List[str]) -> List[dict]:
        by_id = {f["id"]: f for f in DEFAULT_FRANCHISES}
        existing = {t["id"]: t for t in getattr(self, "teams", [])}
        out = []
        for fid in ids:
            base = by_id.get(fid, DEFAULT_FRANCHISES[0])
            prev = existing.get(fid)
            out.append({
                "id": fid,
                "code": prev["code"] if prev else base["code"],
                "name": prev["name"] if prev else base["name"],
                "color": base["color"],
                "accent": base["accent"],
                "purse": self.settings["purse"],
                "squad": [],
                "overseas": 0,
                "owner_id": prev["owner_id"] if prev else None,
                "owner_name": prev["owner_name"] if prev else None,
                "is_bot": prev["is_bot"] if prev else False,
            })
        return out

    def get_team(self, team_id: Optional[str]) -> Optional[dict]:
        if not team_id:
            return None
        for t in self.teams:
            if t["id"] == team_id:
                return t
        return None

    def current_player(self) -> Optional[dict]:
        if 0 <= self.current_idx < len(self.players):
            return self.players[self.current_idx]
        return None

    def min_base_price(self) -> int:
        avail = [p["base_price"] for p in self.players if p.get("status", "pending") == "pending"]
        return min(avail) if avail else 30

    def max_allowed_bid(self, team: dict) -> int:
        slots_after = max(0, self.settings["min_squad"] - len(team["squad"]) - 1)
        reserve = slots_after * self.min_base_price()
        return max(0, team["purse"] - reserve)

    def next_bid_amount(self, player: dict) -> int:
        if self.highest_bidder is None:
            return player["base_price"]
        return self.current_bid + bid_increment(self.current_bid, self.settings.get("increment_mode", "fast"))

    def can_team_bid(self, team: dict, player: Optional[dict], amount: Optional[int] = None) -> tuple:
        if not player:
            return False, "No active player"
        if len(team["squad"]) >= self.settings["max_squad"]:
            return False, "Squad full"
        if player["is_overseas"] and team["overseas"] >= self.settings["max_os"]:
            return False, "Overseas limit reached"
        if self.highest_bidder == team["id"]:
            return False, "Already leading"
        if team["id"] in self.passed_teams:
            return False, "Passed on this lot"
        req = amount if amount is not None else self.next_bid_amount(player)
        if req > self.max_allowed_bid(team):
            return False, "Purse lock (reserve for min squad)"
        return True, "OK"

    def eligible_other_teams(self, player: dict) -> List[dict]:
        res = []
        for t in self.teams:
            ok, _ = self.can_team_bid(t, player)
            if ok:
                res.append(t)
        return res

    def check_auction_completion(self) -> bool:
        all_full = all(len(t["squad"]) >= self.settings["max_squad"] for t in self.teams)
        if all_full:
            self.finish_auction("All franchises have filled their squads!")
            return True
        # Check if any pending player can be legally bought by any team
        pending = [p for p in self.players if p.get("status", "pending") == "pending"]
        if not pending:
            self.finish_auction("All players in the auction pool have been processed!")
            return True
        min_bp = self.min_base_price()
        any_valid = False
        for p in pending:
            for t in self.teams:
                if len(t["squad"]) < self.settings["max_squad"]:
                    if not (p["is_overseas"] and t["overseas"] >= self.settings["max_os"]):
                        slots_after = max(0, self.settings["min_squad"] - len(t["squad"]) - 1)
                        reserve = slots_after * min_bp
                        if p["base_price"] <= max(0, t["purse"] - reserve):
                            any_valid = True
                            break
            if any_valid:
                break
        if not any_valid:
            self.finish_auction("No eligible bids remain for any team!")
            return True
        return False

    def finish_auction(self, reason: str):
        self.status = "complete"
        self.current_idx = -1
        self.timer_remaining = 0
        self.highest_bidder = None
        self.last_event = {"type": "complete", "reason": reason, "ts": time.time()}
        self.add_feed("🏆", f"AUCTION COMPLETE — {reason}")

    def add_feed(self, icon: str, text: str, color: str = "#f59e0b"):
        self.feed.insert(0, {"icon": icon, "text": text, "color": color, "ts": time.time()})
        self.feed = self.feed[:40]

    def advance_lot(self) -> bool:
        if self.check_auction_completion():
            return False
        # Find next pending player that at least one team can legally bid on
        for i in range(len(self.players)):
            p = self.players[i]
            if p.get("status", "pending") != "pending":
                continue
            can_any = False
            for t in self.teams:
                if len(t["squad"]) < self.settings["max_squad"] and not (p["is_overseas"] and t["overseas"] >= self.settings["max_os"]):
                    if p["base_price"] <= self.max_allowed_bid(t):
                        can_any = True
                        break
            if not can_any:
                p["status"] = "unsold"
                self.unsold_count += 1
                continue
            self.current_idx = i
            self.current_bid = p["base_price"]
            self.highest_bidder = None
            self.bid_count_on_lot = 0
            self.passed_teams = []
            self.lot_history = []
            dur = 5.0 if self.settings["accelerated"] else float(self.settings["timer_sec"])
            self.timer_total = dur
            self.timer_remaining = dur
            self.bot_cooldown = 1.4
            self.last_event = {"type": "new_lot", "player": p["name"], "set": p["set"], "ts": time.time()}
            self.add_feed("🎯", f"On stage: {p['name']} ({p['role']}) • Base ₹{p['base_price']}L")
            return True
        self.check_auction_completion()
        return False

    def place_bid(self, team_id: str) -> tuple:
        if self.status != "live":
            return False, "Auction not live"
        player = self.current_player()
        team = self.get_team(team_id)
        if not team or not player:
            return False, "Invalid team or player"
        ok, reason = self.can_team_bid(team, player)
        if not ok:
            return False, reason

        amt = self.next_bid_amount(player)
        self.lot_history.append({
            "current_bid": self.current_bid,
            "highest_bidder": self.highest_bidder,
            "bid_count_on_lot": self.bid_count_on_lot,
            "passed_teams": list(self.passed_teams),
        })
        self.current_bid = amt
        self.highest_bidder = team["id"]
        self.bid_count_on_lot += 1
        # Reset timer (anti-sniping)
        dur = 5.0 if self.settings["accelerated"] else float(self.settings["timer_sec"])
        self.timer_total = dur
        self.timer_remaining = dur
        self.bot_cooldown = random.uniform(0.9, 1.8)

        is_war = self.bid_count_on_lot >= 5
        self.last_event = {
            "type": "bid",
            "team_id": team["id"],
            "team_code": team["code"],
            "team_name": team["name"],
            "color": team["color"],
            "amount": amt,
            "war": is_war,
            "bid_count": self.bid_count_on_lot,
            "ts": time.time(),
        }
        self.add_feed(
            "🔥" if is_war else "✋",
            f"{team['name']} bids ₹{amt/100:.2f} Cr" if amt >= 100 else f"{team['name']} bids ₹{amt}L",
            team["color"],
        )

        # Fast-hammer check: if nobody else can legally bid
        if not self.eligible_other_teams(player):
            self.hammer_lot()
        return True, "OK"

    def pass_team(self, team_id: str) -> tuple:
        if self.status != "live":
            return False, "Auction not live"
        player = self.current_player()
        if not player:
            return False, "No lot"
        if self.highest_bidder == team_id:
            return False, "Cannot pass while leading"
        if team_id not in self.passed_teams:
            self.passed_teams.append(team_id)
            t = self.get_team(team_id)
            if t:
                self.add_feed("⏭️", f"{t['code']} passed on {player['name']}", "#94a3b8")
        if not self.eligible_other_teams(player):
            self.hammer_lot()
        return True, "OK"

    def undo_last_bid(self) -> tuple:
        if not self.lot_history or self.status not in ("live", "paused"):
            return False, "Nothing to undo on current lot"
        prev = self.lot_history.pop()
        self.current_bid = prev["current_bid"]
        self.highest_bidder = prev["highest_bidder"]
        self.bid_count_on_lot = prev["bid_count_on_lot"]
        self.passed_teams = prev["passed_teams"]
        dur = 5.0 if self.settings["accelerated"] else float(self.settings["timer_sec"])
        self.timer_remaining = dur
        self.last_event = {"type": "undo", "ts": time.time()}
        self.add_feed("↩️", "Host undid the last bid", "#fbbf24")
        return True, "OK"

    def undo_last_sale(self) -> tuple:
        if not self.sale_history:
            return False, "No completed sale or unsold lot to undo"
        entry = self.sale_history.pop()
        idx = entry["player_idx"]
        if not (0 <= idx < len(self.players)) or self.players[idx]["id"] != entry["player_id"]:
            idx = next((i for i, x in enumerate(self.players) if x["id"] == entry["player_id"]), -1)
        if idx < 0:
            return False, "Player not found in pool"
        player = self.players[idx]

        if entry["outcome"] == "sold" and entry["team_id"]:
            team = self.get_team(entry["team_id"])
            if team:
                for si in range(len(team["squad"]) - 1, -1, -1):
                    if team["squad"][si]["id"] == player["id"]:
                        team["squad"].pop(si)
                        break
                team["purse"] += entry["price"]
                if entry["is_overseas"]:
                    team["overseas"] = max(0, team["overseas"] - 1)
            self.sold_count = max(0, entry["prev_sold_count"])
            lbl = f"Reversed SOLD: {player['name']} (refunded {entry['team_code']})"
        else:
            self.unsold_count = max(0, entry["prev_unsold_count"])
            lbl = f"Reversed UNSOLD: {player['name']}"

        player["status"] = "pending"
        player.pop("sold_to", None)
        player.pop("sold_price", None)
        self.most_expensive = entry["prev_most_expensive"]
        self.biggest_war = entry["prev_biggest_war"]

        self.current_idx = idx
        self.current_bid = player["base_price"]
        self.highest_bidder = None
        self.bid_count_on_lot = 0
        self.passed_teams = []
        self.lot_history = []
        dur = 5.0 if self.settings["accelerated"] else float(self.settings["timer_sec"])
        self.timer_total = dur
        self.timer_remaining = dur
        self.status = "paused"  # Pause safely so nobody accidentally bids immediately
        self.last_event = {"type": "undo_sale", "player": player["name"], "ts": time.time()}
        self.add_feed("↩️", lbl + " (Clock paused)", "#fbbf24")
        save_rooms_backup()
        return True, lbl

    def pick_player(self, player_id: int) -> tuple:
        idx = next((i for i, x in enumerate(self.players) if x["id"] == player_id), -1)
        if idx < 0:
            return False, "Player not found"
        p = self.players[idx]
        if p.get("status") == "sold":
            return False, "Player is already sold — undo sale first"
        if p.get("status") == "unsold":
            p["status"] = "pending"
            self.unsold_count = max(0, self.unsold_count - 1)
        self.current_idx = idx
        self.current_bid = p["base_price"]
        self.highest_bidder = None
        self.bid_count_on_lot = 0
        self.passed_teams = []
        self.lot_history = []
        dur = 5.0 if self.settings["accelerated"] else float(self.settings["timer_sec"])
        self.timer_total = dur
        self.timer_remaining = dur
        self.bot_cooldown = 1.4
        self.status = "live"
        self.last_event = {"type": "new_lot", "player": p["name"], "set": p["set"], "ts": time.time()}
        self.add_feed("📌", f"Host nominated: {p['name']} ({p['role']}) • Base ₹{p['base_price']}L", "#38bdf8")
        save_rooms_backup()
        return True, "OK"

    def recall_all_unsold(self) -> tuple:
        cnt = 0
        first_idx = -1
        for i, p in enumerate(self.players):
            if p.get("status") == "unsold":
                p["status"] = "pending"
                if first_idx < 0:
                    first_idx = i
                cnt += 1
        if cnt == 0:
            return False, "No unsold players to recall"
        self.unsold_count = 0
        self.add_feed("♻️", f"Recalled {cnt} unsold player(s) back to pool", "#22c55e")
        if self.status == "complete" or self.current_player() is None:
            self.current_idx = first_idx
            fp = self.players[first_idx]
            self.current_bid = fp["base_price"]
            self.highest_bidder = None
            self.bid_count_on_lot = 0
            self.passed_teams = []
            self.lot_history = []
            dur = 5.0 if self.settings["accelerated"] else float(self.settings["timer_sec"])
            self.timer_total = dur
            self.timer_remaining = dur
            self.status = "paused"
            self.last_event = {"type": "new_lot", "player": fp["name"], "set": fp["set"], "ts": time.time()}
        save_rooms_backup()
        return True, f"Recalled {cnt} unsold player(s)"

    def compact_pool(self) -> List[dict]:
        return [
            {
                "id": p["id"],
                "name": p["name"],
                "role": p["role"],
                "base_price": p["base_price"],
                "ovr": p["ovr"],
                "is_overseas": bool(p["is_overseas"]),
                "set": p["set"],
                "status": p.get("status", "pending"),
            }
            for p in self.players
            if p.get("status", "pending") in ("pending", "unsold")
        ]

    def hammer_lot(self):
        player = self.current_player()
        if not player:
            return
        prev_most = dict(self.most_expensive)
        prev_war = dict(self.biggest_war)
        prev_sold = self.sold_count
        prev_unsold = self.unsold_count
        if self.highest_bidder:
            team = self.get_team(self.highest_bidder)
            if team:
                player["status"] = "sold"
                player["sold_to"] = team["id"]
                player["sold_price"] = self.current_bid
                team["purse"] -= self.current_bid
                if player["is_overseas"]:
                    team["overseas"] += 1
                team["squad"].append({
                    "id": player["id"],
                    "name": player["name"],
                    "role": player["role"],
                    "country": player["country"],
                    "is_overseas": player["is_overseas"],
                    "ovr": player["ovr"],
                    "price": self.current_bid,
                })
                self.sold_count += 1
                if self.current_bid > self.most_expensive["price"]:
                    self.most_expensive = {
                        "player": player["name"],
                        "price": self.current_bid,
                        "team": team["name"],
                    }
                if self.bid_count_on_lot > self.biggest_war["bids"]:
                    self.biggest_war = {
                        "player": player["name"],
                        "bids": self.bid_count_on_lot,
                        "price": self.current_bid,
                        "team": team["name"],
                    }
                price_str = f"₹{self.current_bid/100:.2f} Cr" if self.current_bid >= 100 else f"₹{self.current_bid}L"
                self.add_feed("🔨", f"SOLD! {player['name']} → {team['name']} ({price_str})", team["color"])
                self.sale_history.append({
                    "player_idx": self.current_idx,
                    "player_id": player["id"],
                    "player_name": player["name"],
                    "outcome": "sold",
                    "team_id": team["id"],
                    "team_code": team["code"],
                    "price": self.current_bid,
                    "is_overseas": bool(player["is_overseas"]),
                    "prev_most_expensive": prev_most,
                    "prev_biggest_war": prev_war,
                    "prev_sold_count": prev_sold,
                    "prev_unsold_count": prev_unsold,
                })
                self.sale_history = self.sale_history[-25:]
                self.last_event = {
                    "type": "sold",
                    "player": player["name"],
                    "team_id": team["id"],
                    "team_code": team["code"],
                    "team_name": team["name"],
                    "color": team["color"],
                    "price": self.current_bid,
                    "marquee": self.current_bid >= 1500,
                    "ts": time.time(),
                }
        else:
            player["status"] = "unsold"
            self.unsold_count += 1
            self.sale_history.append({
                "player_idx": self.current_idx,
                "player_id": player["id"],
                "player_name": player["name"],
                "outcome": "unsold",
                "team_id": None,
                "team_code": None,
                "price": 0,
                "is_overseas": bool(player["is_overseas"]),
                "prev_most_expensive": prev_most,
                "prev_biggest_war": prev_war,
                "prev_sold_count": prev_sold,
                "prev_unsold_count": prev_unsold,
            })
            self.sale_history = self.sale_history[-25:]
            self.add_feed("❌", f"UNSOLD — {player['name']}", "#ef4444")
            self.last_event = {
                "type": "unsold",
                "player": player["name"],
                "ts": time.time(),
            }

        save_rooms_backup()
        # Brief pause before next lot is handled in UI or immediate advance after 2.2s
        if not self.check_auction_completion():
            self.current_idx = -1
            self.timer_remaining = -2.2  # negative signals inter-lot celebration countdown

    def autofill_remaining(self):
        pending = [p for p in self.players if p.get("status", "pending") == "pending"]
        # Sort cheaper first for balanced fill
        pending.sort(key=lambda x: x["base_price"])
        for t in self.teams:
            while len(t["squad"]) < self.settings["min_squad"]:
                picked = None
                for p in pending:
                    if p.get("status", "pending") != "pending":
                        continue
                    if p["is_overseas"] and t["overseas"] >= self.settings["max_os"]:
                        continue
                    if p["base_price"] <= t["purse"]:
                        picked = p
                        break
                if not picked:
                    break
                picked["status"] = "sold"
                picked["sold_to"] = t["id"]
                picked["sold_price"] = picked["base_price"]
                t["purse"] -= picked["base_price"]
                if picked["is_overseas"]:
                    t["overseas"] += 1
                t["squad"].append({
                    "id": picked["id"],
                    "name": picked["name"],
                    "role": picked["role"],
                    "country": picked["country"],
                    "is_overseas": picked["is_overseas"],
                    "ovr": picked["ovr"],
                    "price": picked["base_price"],
                })
                self.sold_count += 1
        self.add_feed("⚡", "Host auto-filled remaining minimum squad slots", "#38bdf8")
        cur = self.current_player()
        if cur and cur.get("status", "pending") != "pending":
            self.current_idx = -1
        save_rooms_backup()
        if not self.check_auction_completion():
            if self.current_player() is None:
                self.advance_lot()

    def bot_evaluate(self):
        player = self.current_player()
        if not player or self.status != "live":
            return
        candidates = []
        for t in self.teams:
            if not t["is_bot"]:
                continue
            ok, _ = self.can_team_bid(t, player)
            if not ok:
                continue
            # Smart valuation based on OVR, role balance, and purse ratio
            purse_scale = max(0.35, self.settings["purse"] / 13000.0)
            ovr = player["ovr"]
            if ovr >= 95:
                fair = random.randint(1400, 2350)
            elif ovr >= 91:
                fair = random.randint(900, 1650)
            elif ovr >= 86:
                fair = random.randint(450, 1050)
            elif ovr >= 81:
                fair = random.randint(180, 520)
            else:
                fair = random.randint(30, 180)
            fair = int(fair * purse_scale)
            # Role need boost
            role_cnt = sum(1 for s in t["squad"] if s["role"] == player["role"])
            if player["role"] == "WK" and role_cnt == 0:
                fair = int(fair * 1.25)
            elif player["role"] == "WK" and role_cnt >= 2:
                fair = int(fair * 0.55)
            nxt = self.next_bid_amount(player)
            if nxt <= min(fair, self.max_allowed_bid(t)):
                candidates.append(t)
        if candidates:
            chosen = random.choice(candidates)
            self.place_bid(chosen["id"])

    def serialize(self) -> dict:
        p = self.current_player()
        return {
            "code": self.code,
            "host_client_id": self.host_client_id,
            "status": self.status,
            "settings": self.settings,
            "selected_ids": self.selected_ids,
            "teams": [
                {
                    **t,
                    "max_bid": self.max_allowed_bid(t),
                    "full": len(t["squad"]) >= self.settings["max_squad"],
                    "passed": t["id"] in self.passed_teams,
                }
                for t in self.teams
            ],
            "current_player": p,
            "current_bid": self.current_bid,
            "next_bid": self.next_bid_amount(p) if p else 0,
            "highest_bidder": self.highest_bidder,
            "bid_count_on_lot": self.bid_count_on_lot,
            "is_bidding_war": self.bid_count_on_lot >= 5,
            "timer_remaining": max(0.0, round(self.timer_remaining, 1)),
            "timer_total": self.timer_total,
            "sold_count": self.sold_count,
            "unsold_count": self.unsold_count,
            "pending_count": sum(1 for x in self.players if x.get("status", "pending") == "pending"),
            "total_players": len(self.players),
            "can_undo": len(self.lot_history) > 0,
            "can_undo_sale": len(self.sale_history) > 0,
            "last_sale_label": (
                f"{self.sale_history[-1]['player_name']} ({'SOLD ' + self.sale_history[-1]['team_code'] if self.sale_history[-1]['outcome']=='sold' else 'UNSOLD'})"
                if self.sale_history else ""
            ),
            "feed": self.feed[:20],
            "last_event": self.last_event,
            "most_expensive": self.most_expensive,
            "biggest_war": self.biggest_war,
            "online_count": len(self.connections),
        }

    def export_snapshot(self) -> dict:
        return {
            "code": self.code,
            "settings": self.settings,
            "selected_ids": self.selected_ids,
            "teams": self.teams,
            "players": self.players,
            "status": "paused" if self.status == "live" else self.status,
            "current_idx": self.current_idx,
            "current_bid": self.current_bid,
            "highest_bidder": self.highest_bidder,
            "bid_count_on_lot": self.bid_count_on_lot,
            "passed_teams": self.passed_teams,
            "sold_count": self.sold_count,
            "unsold_count": self.unsold_count,
            "most_expensive": self.most_expensive,
            "biggest_war": self.biggest_war,
            "sale_history": self.sale_history,
        }

    def restore_snapshot(self, snap: dict):
        self.settings = snap.get("settings", self.settings)
        self.selected_ids = snap.get("selected_ids", self.selected_ids)
        self.teams = snap.get("teams", self.teams)
        self.players = snap.get("players", self.players)
        self.status = snap.get("status", "paused")
        self.current_idx = snap.get("current_idx", -1)
        self.current_bid = snap.get("current_bid", 0)
        self.highest_bidder = snap.get("highest_bidder")
        self.bid_count_on_lot = snap.get("bid_count_on_lot", 0)
        self.passed_teams = snap.get("passed_teams", [])
        self.sold_count = snap.get("sold_count", 0)
        self.unsold_count = snap.get("unsold_count", 0)
        self.most_expensive = snap.get("most_expensive", self.most_expensive)
        self.biggest_war = snap.get("biggest_war", self.biggest_war)
        self.sale_history = snap.get("sale_history", [])
        dur = 5.0 if self.settings.get("accelerated") else float(self.settings.get("timer_sec", 12))
        self.timer_total = dur
        self.timer_remaining = dur
        self.add_feed("♻️", "Host restored room from backup!", "#22c55e")

    async def broadcast(self, payload: Optional[dict] = None):
        msg = json.dumps(payload or {"type": "state", "data": self.serialize()})
        dead = []
        for cid, ws in list(self.connections.items()):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(cid)
        for cid in dead:
            self.connections.pop(cid, None)

    async def tick_loop(self):
        try:
            while True:
                await asyncio.sleep(0.25)
                should_broadcast = False
                async with self.lock:
                    if self.status != "live":
                        continue
                    if self.timer_remaining < 0:
                        # Inter-lot SOLD/UNSOLD display delay
                        self.timer_remaining += 0.25
                        if self.timer_remaining >= 0:
                            self.advance_lot()
                            should_broadcast = True
                    else:
                        self.timer_remaining -= 0.25
                        self.bot_cooldown -= 0.25
                        if self.bot_cooldown <= 0 and self.timer_remaining > 1.0:
                            self.bot_cooldown = random.uniform(1.1, 2.2)
                            self.bot_evaluate()
                            should_broadcast = True
                        if self.timer_remaining <= 0:
                            self.hammer_lot()
                            should_broadcast = True
                        else:
                            # Broadcast smooth timer updates every ~0.5s
                            if abs((self.timer_remaining * 4) % 2) < 0.01:
                                should_broadcast = True
                if should_broadcast:
                    await self.broadcast()
        except asyncio.CancelledError:
            pass


ROOMS: Dict[str, AuctionRoom] = {}


def save_rooms_backup():
    try:
        data = {code: r.export_snapshot() for code, r in ROOMS.items()}
        with open(BACKUP_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass


def gen_room_code() -> str:
    chars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    for _ in range(50):
        code = "".join(random.choices(chars, k=4))
        if code not in ROOMS:
            return code
    return "".join(random.choices(chars, k=5))


# ==============================================================================
# HTTP ROUTES
# ==============================================================================
@app.get("/")
async def serve_index():
    return FileResponse(os.path.join(BASE_DIR, "index.html"))


@app.get("/players.json")
async def serve_players():
    return FileResponse(PLAYERS_FILE, media_type="application/json")


@app.get("/manifest.json")
async def serve_manifest():
    return FileResponse(os.path.join(BASE_DIR, "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
async def serve_sw():
    return FileResponse(os.path.join(BASE_DIR, "sw.js"), media_type="application/javascript")


@app.get("/icon.svg")
async def serve_icon():
    return Response(content=ICON_SVG, media_type="image/svg+xml")


@app.get("/health")
async def health():
    return {"status": "ok", "rooms": len(ROOMS), "players": len(DEFAULT_PLAYERS)}


@app.post("/api/rooms")
async def create_room_api(payload: dict):
    host_id = payload.get("client_id") or ("host_" + gen_room_code())
    host_name = (payload.get("name") or "Host")[:20]
    code = gen_room_code()
    room = AuctionRoom(code, host_id, host_name)
    ROOMS[code] = room
    room.timer_task = asyncio.create_task(room.tick_loop())
    return {"code": code, "client_id": host_id, "state": room.serialize()}


@app.get("/api/rooms/{code}")
async def check_room_api(code: str):
    code = code.upper().strip()
    if code not in ROOMS:
        raise HTTPException(status_code=404, detail="Room not found")
    return {"exists": True, "code": code, "status": ROOMS[code].status, "online": len(ROOMS[code].connections)}


# ==============================================================================
# WEBSOCKET ENDPOINT
# ==============================================================================
@app.websocket("/ws/{code}/{client_id}")
async def auction_ws(websocket: WebSocket, code: str, client_id: str):
    code = code.upper().strip()
    await websocket.accept()
    if code not in ROOMS:
        await websocket.send_text(json.dumps({"type": "error", "message": f"Room {code} not found"}))
        await websocket.close()
        return

    room = ROOMS[code]
    room.connections[client_id] = websocket
    await room.broadcast()

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            action = msg.get("action")
            is_host = (client_id == room.host_client_id)

            async with room.lock:
                if action == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
                    continue

                elif action == "hello":
                    name = (msg.get("name") or "Player")[:20]
                    room.client_names[client_id] = name
                    if msg.get("claim_host") and room.host_client_id not in room.connections:
                        room.host_client_id = client_id

                elif action == "claim_team":
                    tid = msg.get("team_id")
                    t = room.get_team(tid)
                    if t and (not t["owner_id"] or t["owner_id"] == client_id or is_host):
                        # Release previous team held by this client
                        for other in room.teams:
                            if other["owner_id"] == client_id and other["id"] != tid:
                                other["owner_id"] = None
                                other["owner_name"] = None
                        t["owner_id"] = client_id
                        t["owner_name"] = room.client_names.get(client_id, "Player")
                        t["is_bot"] = False
                        room.client_teams[client_id] = tid

                elif action == "update_settings" and is_host and room.status == "lobby":
                    s = msg.get("settings", {})
                    mode = s.get("rule_mode", room.settings["rule_mode"])
                    room.settings["rule_mode"] = mode
                    if mode == "ipl":
                        room.settings["team_count"] = 10
                        room.settings["squad_preset"] = "18-25"
                        room.settings.update(preset_defaults("18-25"))
                        room.selected_ids = [f["id"] for f in DEFAULT_FRANCHISES]
                    else:
                        preset = str(s.get("squad_preset", room.settings["squad_preset"]))
                        if preset != room.settings["squad_preset"]:
                            room.settings["squad_preset"] = preset
                            room.settings.update(preset_defaults(preset))
                        if "purse" in s:
                            room.settings["purse"] = max(1000, min(50000, int(s["purse"])))
                        if "max_os" in s:
                            room.settings["max_os"] = max(0, min(15, int(s["max_os"])))
                        if "selected_ids" in s and isinstance(s["selected_ids"], list) and len(s["selected_ids"]) >= 1:
                            room.selected_ids = s["selected_ids"][:10]
                            room.settings["team_count"] = len(room.selected_ids)
                    if "timer_sec" in s:
                        room.settings["timer_sec"] = max(5, min(30, int(s["timer_sec"])))
                    if "increment_mode" in s and s["increment_mode"] in ("fast", "ipl"):
                        room.settings["increment_mode"] = s["increment_mode"]
                    if "fill_bots" in s:
                        room.settings["fill_bots"] = bool(s["fill_bots"])
                    room.teams = room._build_teams(room.selected_ids)
                    for t in room.teams:
                        t["purse"] = room.settings["purse"]

                elif action == "update_team" and is_host and room.status == "lobby":
                    t = room.get_team(msg.get("team_id"))
                    if t:
                        if "name" in msg and msg["name"].strip():
                            t["name"] = msg["name"].strip()[:24]
                        if "code" in msg and msg["code"].strip():
                            t["code"] = msg["code"].strip().upper()[:5]
                        if "is_bot" in msg:
                            t["is_bot"] = bool(msg["is_bot"])
                            if t["is_bot"]:
                                t["owner_id"] = None
                                t["owner_name"] = "AI Bot"

                elif action == "upload_players" and is_host and room.status == "lobby":
                    plist = msg.get("players", [])
                    if isinstance(plist, list) and len(plist) >= 5:
                        room.players = plist
                        room.add_feed("📄", f"Custom pool loaded ({len(plist)} players)", "#38bdf8")

                elif action == "start_auction" and is_host and room.status == "lobby":
                    fill_bots = bool(msg.get("fill_bots", room.settings.get("fill_bots", False)))
                    room.settings["fill_bots"] = fill_bots
                    for t in room.teams:
                        if not t["owner_id"]:
                            if fill_bots:
                                t["is_bot"] = True
                                t["owner_name"] = "AI Bot"
                            elif not t["is_bot"]:
                                t["owner_name"] = "Open Seat"
                        t["purse"] = room.settings["purse"]
                        t["squad"] = []
                        t["overseas"] = 0
                    room.sale_history = []
                    room.players = shuffle_within_sets(room.players)
                    room.status = "live"
                    room.advance_lot()
                    save_rooms_backup()

                elif action == "bid":
                    tid = msg.get("team_id") or room.client_teams.get(client_id)
                    t = room.get_team(tid)
                    if t and (t["owner_id"] == client_id or is_host):
                        ok, err = room.place_bid(t["id"])
                        if not ok:
                            await websocket.send_text(json.dumps({"type": "toast", "message": err}))
                            continue

                elif action == "pass":
                    tid = msg.get("team_id") or room.client_teams.get(client_id)
                    t = room.get_team(tid)
                    if t and (t["owner_id"] == client_id or is_host):
                        room.pass_team(t["id"])

                elif action == "taunt":
                    tid = msg.get("team_id") or room.client_teams.get(client_id)
                    t = room.get_team(tid)
                    emoji = str(msg.get("emoji", "🔥"))[:4]
                    label = str(msg.get("label", ""))[:16]
                    await room.broadcast({
                        "type": "taunt",
                        "team_code": t["code"] if t else "FAN",
                        "color": t["color"] if t else "#f59e0b",
                        "emoji": emoji,
                        "label": label,
                    })
                    continue

                elif action == "host_pause" and is_host:
                    if room.status == "live":
                        room.status = "paused"
                        room.add_feed("⏸️", "Auction paused by Host", "#94a3b8")
                    elif room.status == "paused":
                        room.status = "live"
                        room.add_feed("▶️", "Auction resumed by Host", "#22c55e")

                elif action == "host_undo" and is_host:
                    ok, err = room.undo_last_bid()
                    if not ok:
                        await websocket.send_text(json.dumps({"type": "toast", "message": err}))
                        continue

                elif action == "host_undo_sale" and is_host:
                    ok, info = room.undo_last_sale()
                    await websocket.send_text(json.dumps({"type": "toast", "message": info}))
                    if not ok:
                        continue

                elif action == "host_get_pool" and is_host:
                    await websocket.send_text(json.dumps({"type": "pool", "players": room.compact_pool()}))
                    continue

                elif action == "host_pick_player" and is_host:
                    pid = int(msg.get("player_id", -1))
                    ok, err = room.pick_player(pid)
                    if not ok:
                        await websocket.send_text(json.dumps({"type": "toast", "message": err}))
                        continue

                elif action == "host_recall_unsold" and is_host:
                    ok, info = room.recall_all_unsold()
                    await websocket.send_text(json.dumps({"type": "toast", "message": info}))
                    if not ok:
                        continue

                elif action == "host_skip" and is_host and room.status in ("live", "paused"):
                    room.hammer_lot()
                    if room.status in ("live", "paused") and room.timer_remaining < 0:
                        room.advance_lot()

                elif action == "host_accelerated" and is_host:
                    room.settings["accelerated"] = not room.settings["accelerated"]
                    lbl = "ON (5s clock)" if room.settings["accelerated"] else "OFF"
                    room.add_feed("⚡", f"Accelerated Mode {lbl}", "#f59e0b")

                elif action == "host_autofill" and is_host and room.status in ("live", "paused"):
                    room.autofill_remaining()

                elif action == "host_export_backup" and is_host:
                    await websocket.send_text(json.dumps({"type": "backup", "data": room.export_snapshot()}))
                    continue

                elif action == "host_restore_backup" and is_host:
                    snap = msg.get("data")
                    if isinstance(snap, dict):
                        room.restore_snapshot(snap)

            await room.broadcast()

    except WebSocketDisconnect:
        room.connections.pop(client_id, None)
        await room.broadcast()
    except Exception:
        room.connections.pop(client_id, None)
