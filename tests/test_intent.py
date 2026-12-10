"""Client-request precision remains protected after retiring the scheduler."""
import pytest
from app.services.intent_service import detect_request


@pytest.mark.parametrize('body,keywords', [
    ('Looking for a website developer. Budget $500', ['website']),
    ('We are hiring a graphic designer for a paid project', ['graphic designer']),
    ('Нужен сайт для магазина. Бюджет 200000 тенге', ['сайт']),
    ('Ищу разработчика сайта для кафе', ['разработчика']),
    ('Посоветуйте дизайнера для логотипа', ['дизайнера']),
    ('Website developer needed for a paid project', ['website developer']),
    ('Need help with a React project', ['react']),
    ('Looking for an illustrator; please send your portfolio', ['illustrator']),
])
def test_explicit_client_requests(body, keywords):
    assert detect_request(body, keywords)[0]


@pytest.mark.parametrize('body,keywords', [
    ('I build websites. Available for hire!', ['websites']),
    ('Looking for website developer jobs', ['website']),
    ('Looking for work as a website developer', ['website']),
    ('Ищу работу. Разработка сайтов', ['сайтов']),
    ('Предлагаю разработку сайтов под ключ', ['сайтов']),
    ('Учу React, нужен хороший учебник', ['react']),
    ('I need a React tutorial for my homework', ['react']),
    ('I do not need a website developer anymore', ['website']),
    ('Не нужен сайт, уже нашли разработчика', ['сайт']),
    ('Not hiring a website developer', ['website']),
    ('My website is live. Looking for a nice coffee shop', ['website']),
    ('Need a reaction gif', ['react']),
    ('Discussing website accessibility today', ['website']),
    ('I am seeking clients for my website services', ['website']),
])
def test_non_client_posts_are_rejected(body, keywords):
    assert not detect_request(body, keywords)[0]


@pytest.mark.parametrize("text", [
    "Do you need a graphic designer? CSB Design and Printing designs logos. Contact us.",
    "Are you looking for a graphic designer? We can help.",
    "Hiring a graphic designer (Full Time) in Remote Argentina",
    "Hiring graphic designer. Salary $7000 per month. Apply here.",
    "Saw you're looking for a graphic designer for a new project. That's exactly what I do. Why me: a great portfolio.",
])
def test_live_search_noise_is_rejected(text):
    assert detect_request(text, ["graphic designer"])[0] is False

