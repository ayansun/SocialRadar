"""Transparent, deterministic priority rules. Scores are not probabilities."""
import re
from datetime import timedelta, timezone
from app.models.mixins import utcnow

INTENT = re.compile(r"\b(looking for|need|hiring|seeking|нужен|нужна|нужны|ищу|ищем|требуется)\b", re.I)
BUDGET = re.compile(r"(?:[$€£₸]\s*\d|\d[\d ,.]*\s*(?:usd|eur|kzt|тенге|руб|доллар)|\b(?:budget|бюджет)\b)", re.I)
SELLER = re.compile(r"\b(i offer|my services|available for hire|предлагаю услуги|мои услуги)\b", re.I)

def score_post(post, still_matches=True, now=None, keywords=None):
    score, reasons = (40, ["Matches tracker keywords"]) if still_matches else (0, ["Retained history: no longer matches tracker"])
    from app.services.intent_service import detect_request
    demand_detected = detect_request(post.text, keywords)[0] if keywords else bool(INTENT.search(post.text)) and not bool(SELLER.search(post.text))
    if still_matches:
        if demand_detected:
            score += 35
            reasons.append("Request for help or an executor (+35)")
        else:
            reasons.append("No explicit request detected; review this keyword match")
        if BUDGET.search(post.text):
            score += 15
            reasons.append("Budget mentioned (+15)")
        # Import time must never make an old post appear fresh.
        if post.published_at:
            published = post.published_at
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
            age = (now or utcnow()) - published
            if timedelta(0) <= age <= timedelta(hours=48):
                score += 10
                reasons.append("Published within 48 hours (+10)")
        if SELLER.search(post.text):
            score -= 35
            reasons.append("Offering services rather than requesting them (-35)")
    return {"priority_score": max(0, min(100, score)), "priority_reasons": reasons, "still_matches": still_matches, "demand_detected": demand_detected}
