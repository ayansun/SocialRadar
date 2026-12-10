"""Conservative request detection v2: explicit hiring intent near a service.

No external model or private text transmission. Unsupported/ambiguous text is
rejected. This reduces noise; it is not a guarantee that a post is a real job.
"""
import re
from app.schemas.common import normalize_text

REQUEST = re.compile(
    r"\b(?:looking for|seeking|searching for|hiring|want to hire|need(?:s|ed)?|wanted|required|"
    r"recommend(?:ation)?(?:s)?(?: for)?|ищу|ищем|нужен|нужна|нужно|нужны|"
    r"требуется|требуются|посоветуйте|порекомендуйте)\b", re.I)
NEGATIVE = re.compile(
    r"\b(?:don['’]?t need|do not need|no longer (?:need|looking)|not looking for|not hiring|not seeking|"
    r"already (?:found|hired)|found (?:someone|a developer|a designer)|"
    r"не (?:нужен|нужна|нужно|нужны|ищу|ищем|требуется)|уже (?:наш[её]л|нашли)|"
    r"заказ закрыт|вакансия закрыта)\b", re.I)
SELLER = re.compile(
    r"\b(?:i (?:offer|build|create|design)|we (?:offer|build|create|design)|my services|"
    r"our services|do you need|are you looking for|we can help|i can help|"
    r"saw you(?:['’]re| are)? looking|that['’]s (?:exactly )?what i do|why me|"
    r"available for (?:hire|work)|open (?:for|to) (?:work|commissions)|"
    r"(?:looking for|seeking|searching for) (?:work|a job|clients|customers)|looking for .{0,70}\b(?:jobs|positions|employment)\b|hire me|my portfolio|"
    r"предлагаю|предлагаем|мои услуги|наши услуги|ищу (?:работу|заказы|клиентов)|"
    r"ищем (?:заказы|клиентов)|возьму заказ|принимаю заказы|мо[её] портфолио)\b", re.I)
NON_SERVICE = re.compile(
    r"\b(?:tutorial|course|homework|assignment|how (?:do|can) i|learn(?:ing)?|"
    r"учебник|курсы|домашн(?:ее|яя)|задание|изучаю|учусь)\b", re.I)
EMPLOYMENT = re.compile(
    r"\b(?:full[ -]?time|permanent position|salary|per month|job opening|apply here|"
    r"полный рабочий день|постоянную работу|зарплата|оклад)\b", re.I)


def phrase_pattern(phrase):
    return re.compile(r"(?<!\w)" + re.escape(normalize_text(phrase)) + r"(?!\w)", re.I)


def detect_request(text, keywords):
    text = normalize_text(text.replace("\n", ". "))
    reasons = []
    if SELLER.search(text):
        return False, ["Offering services or seeking work, not a client request"]
    if EMPLOYMENT.search(text):
        return False, ["Permanent employment advertisement rather than a freelance client request"]
    # Each sentence/clause is inspected independently; an unrelated hiring
    # sentence must not validate a distant keyword elsewhere in a long post.
    for sentence in re.split(r"[.!?;\n]+", text):
        if NEGATIVE.search(sentence) or NON_SERVICE.search(sentence):
            continue
        for keyword in keywords:
            for skill in phrase_pattern(keyword).finditer(sentence):
                for request in REQUEST.finditer(sentence):
                    if max(skill.start(), request.start()) - min(skill.end(), request.end()) <= 100:
                        reasons = [f'Client request near service phrase "{keyword}"']
                        return True, reasons
    return False, ["No explicit client request near the service phrase"]
