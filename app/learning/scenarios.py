"""Built-in scenario cards. Each one sets the scene, the tutor's role and my goal."""
from __future__ import annotations

SCENARIOS: list[dict] = [
    {
        "id": "free", "emoji": "💬", "title": "Free chat", "level": "Any",
        "setting": "A relaxed chat with a friendly German friend about anything.",
        "role": "a friendly German friend in their late twenties",
        "goal": "Keep the conversation going for a few minutes",
        "chunks": ["Wie war dein Tag?", "Erzähl mal!", "Ich finde, dass …", "Echt? Wieso?"],
    },
    {
        "id": "bakery", "emoji": "🥐", "title": "At the bakery", "level": "A1–A2",
        "setting": "A small bakery in Berlin in the morning. There is a short queue.",
        "role": "the baker behind the counter, friendly but a bit busy",
        "goal": "Buy 2 bread rolls and a coffee to go, then ask how much it costs",
        "chunks": ["Ich hätte gern …", "Zum Mitnehmen, bitte.", "Was macht das?", "Mit Karte, bitte."],
    },
    {
        "id": "cafe", "emoji": "☕", "title": "Ordering at a café", "level": "A1–A2",
        "setting": "A café with table service. You sit down and the waiter comes.",
        "role": "a waiter at the café",
        "goal": "Order a drink and a cake, ask if they have oat milk, and pay",
        "chunks": ["Ich nehme …", "Habt ihr / Haben Sie …?", "Die Rechnung, bitte.", "Stimmt so."],
    },
    {
        "id": "directions", "emoji": "🗺️", "title": "Asking for directions", "level": "A1–A2",
        "setting": "A street in Munich. You are looking for the main train station.",
        "role": "a local passer-by who is happy to help",
        "goal": "Find out how to get to the main station and how long it takes",
        "chunks": ["Entschuldigung, wie komme ich zum …?", "Ist das weit?", "Geradeaus, dann links?", "Vielen Dank!"],
    },
    {
        "id": "supermarket", "emoji": "🛒", "title": "In the supermarket", "level": "A1–A2",
        "setting": "A supermarket. You can't find something and ask an employee.",
        "role": "a supermarket employee stacking shelves",
        "goal": "Find where the eggs and the oat milk are, and ask if there is a deposit on bottles",
        "chunks": ["Wo finde ich …?", "Gibt es hier …?", "Ist da Pfand drauf?", "Alles klar, danke!"],
    },
    {
        "id": "train", "emoji": "🚆", "title": "Buying a train ticket", "level": "A2",
        "setting": "The service counter at a German train station.",
        "role": "a Deutsche Bahn employee at the ticket counter",
        "goal": "Buy a return ticket to Hamburg for tomorrow morning and ask about the platform",
        "chunks": ["Eine Fahrkarte nach … bitte.", "Hin und zurück.", "Muss ich umsteigen?", "Von welchem Gleis fährt der Zug?"],
    },
    {
        "id": "doctor_appt", "emoji": "📞", "title": "Booking a doctor's appointment", "level": "A2",
        "setting": "A phone call to a general practitioner's practice.",
        "role": "the receptionist at the doctor's practice",
        "goal": "Explain you feel sick and get an appointment this week",
        "chunks": ["Ich hätte gern einen Termin.", "Mir geht's nicht so gut.", "Geht es auch früher?", "Das passt mir gut."],
    },
    {
        "id": "landlord", "emoji": "🔧", "title": "Broken heating", "level": "A2–B1",
        "setting": "You call your landlord because the heating in your flat has stopped working. It is cold.",
        "role": "the landlord, polite but not in a hurry",
        "goal": "Explain the problem and get a repair date within 2 days",
        "chunks": ["Die Heizung funktioniert nicht.", "Seit gestern …", "Könnten Sie bitte …?", "Wann kann jemand vorbeikommen?"],
    },
    {
        "id": "flat_viewing", "emoji": "🏠", "title": "Flat viewing", "level": "A2–B1",
        "setting": "You are viewing a room in a shared flat (WG) in Leipzig.",
        "role": "a flatmate showing the room",
        "goal": "Ask about the rent, what's included, and when you could move in; introduce yourself",
        "chunks": ["Wie hoch ist die Miete?", "Sind die Nebenkosten inklusive?", "Ab wann ist das Zimmer frei?", "Ich studiere …"],
    },
    {
        "id": "colleagues", "emoji": "🤝", "title": "Meeting new colleagues", "level": "A2–B1",
        "setting": "Your first day at a new job in a tech company. Coffee break in the kitchen.",
        "role": "a friendly new colleague",
        "goal": "Introduce yourself, say what you do and where you're from, and ask them a question back",
        "chunks": ["Ich bin neu hier.", "Ich arbeite als …", "Ursprünglich komme ich aus …", "Und du, wie lange bist du schon hier?"],
    },
    {
        "id": "restaurant_complaint", "emoji": "🍝", "title": "Complaint at a restaurant", "level": "B1",
        "setting": "A restaurant. Your food is cold and it's not what you ordered.",
        "role": "the waiter, apologetic",
        "goal": "Politely explain both problems and agree on a solution",
        "chunks": ["Entschuldigung, aber …", "Das habe ich nicht bestellt.", "Das Essen ist leider kalt.", "Wäre es möglich, dass …?"],
    },
    {
        "id": "party", "emoji": "🎉", "title": "Small talk at a party", "level": "B1",
        "setting": "A friend's birthday party. You don't know many people.",
        "role": "another guest who is curious and chatty",
        "goal": "Make small talk: how you know the host, your hobbies, and plans for the weekend",
        "chunks": ["Woher kennst du …?", "Was machst du so in deiner Freizeit?", "Hast du am Wochenende was vor?", "Ach, echt? Cool!"],
    },
]

# Hidden scenario used for the level check (not shown as a card).
PLACEMENT = {
    "id": "placement", "emoji": "🎯", "title": "Level check", "level": "",
    "setting": "A relaxed 5-minute chat to estimate the learner's speaking level.",
    "role": "a friendly, patient examiner",
    "goal": "Answer 6 questions so the tutor can estimate your level",
    "chunks": [],
}
PLACEMENT_QUESTIONS = 6

BY_ID = {s["id"]: s for s in SCENARIOS + [PLACEMENT]}


def get(scenario_id: str | None) -> dict:
    return BY_ID.get(scenario_id or "free", BY_ID["free"])


CARD_KEYS = ("id", "emoji", "title", "level", "goal")


def card(scenario: dict) -> dict:
    """The fields the UI shows for a scenario."""
    return {k: scenario[k] for k in CARD_KEYS}


def public_list() -> list[dict]:
    return [card(s) for s in SCENARIOS]
