# SocialRadar — Assignment 8

SocialRadar помогает фрилансерам находить потенциальных клиентов: сопоставляет посты с ключевыми словами трекеров, создаёт лиды и уведомления. Существующий проект сохранён: HTML/CSS/JavaScript в `static/`, FastAPI, SQLAlchemy, PostgreSQL и Alembic. Во вкладке **Feed → Live Bluesky search** доступен поиск реальных публичных постов через официальный Bluesky AppView API. Поиск показывает автора, текст, дату, счётчики и ссылку на оригинал; отдельный поиск остаётся предпросмотром. В **Trackers → Find opportunities** доступен импорт подходящих реальных постов с созданием лидов и уведомлений. Демонстрационные посты помечены явно. Threads API не подключён.

### Реальный поиск Bluesky — демонстрация

1. Откройте сайт, зарегистрируйтесь или войдите в существующий аккаунт.
2. Выберите **Feed**, в **Live Bluesky search** введите `Python`, `OpenAI` или `Kazakhstan` и нажмите **Search Bluesky**.
3. Откройте **Original post on Bluesky** у результата: это настоящая публикация.

Frontend отправляет JWT только своему FastAPI: `GET /api/bluesky/search?q=Python&limit=20`. Сервис вызывает `https://api.bsky.app/xrpc/app.bsky.feed.searchPosts` с `sort=latest`; секреты и JWT SocialRadar туда не передаются. Официальные AppView-хосты описаны в [документации Bluesky](https://github.com/bluesky-social/bsky-docs/blob/main/docs/advanced-guides/rate-limits.md), схема поиска — в [официальной OpenAPI](https://endpoints.bsky.app/openapi.bluesky-app.json). Проверка 4 декабря 2026: прямой AppView отвечает 200 без ключа, `public.api.bsky.app` для поиска возвращает 403, поэтому используется `api.bsky.app`.

Без JWT поиск отвечает 401; пустой/слишком длинный запрос — 422; лимит Bluesky — 429; ошибка внешнего API — 502; таймаут — 504. Соединение ограничено 4 секундами, ожидание ответа — 10. При недоступности API интерфейс показывает ошибку без подмены данных. Доступность публичного поиска зависит от Bluesky.

Реальная HTTP-проверка (создаёт одну обычную тестовую учётную запись, не выводит пароль или токен):

```bash
python scripts/bluesky_smoke_test.py https://socialradar-app-912h.onrender.com
```

## Публикация и сдача

**Приложение онлайн:** [https://socialradar-app-912h.onrender.com/](https://socialradar-app-912h.onrender.com/)

Публикация подтверждена 3 декабря 2026 года: Render **Live**, `/ready` проверил PostgreSQL, онлайн прошли регистрация/login/JWT, workflow трекер → пост → лид → уведомление и проверки прав второго пользователя. Интерфейс и FastAPI опубликованы вместе, база — отдельный Render PostgreSQL. Секреты генерируются и хранятся в окружении Render.

Бесплатная база действует **до 2 января 2027 года**. Web service может засыпать; первый запрос после простоя бывает медленным. Платные ресурсы не подключались.

- [Полный перевод Assignment 8 и список требований](docs/ASSIGNMENT_8_RU.md).
- [Развёртывание и проверка перед сдачей](docs/DEPLOYMENT_RU.md).
- Сдаётся **одна ссылка на общий репозиторий команды**: https://github.com/ayansun/SocialRadar.
- Перед сдачей откройте ссылку на приложение, зарегистрируйте собственную учётную запись и выполните демонстрационный сценарий из инструкции.

## Быстрый запуск

Нужны Python 3.13 и Docker с PostgreSQL 16 (либо свой PostgreSQL).

```sh
docker compose up -d --wait
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
cp .env.example .env
# В .env укажите DATABASE_URL и случайный SECRET_KEY.
python -m alembic upgrade head
python -m uvicorn app.main:app --reload
```

Откройте http://127.0.0.1:8000/. Swagger: http://127.0.0.1:8000/docs. Проверка процесса: `/health`; проверка соединения с PostgreSQL: `/ready` (при недоступной базе — 503).

Frontend и backend обслуживаются одним FastAPI на одном домене. Запросы используют относительные URL: отдельная сборка frontend и настройка CORS не нужны. На Render публикуются интерфейс и API вместе, PostgreSQL — отдельным управляемым сервисом.

## Регистрация, JWT и права Assignment 7

За основу взята существующая ветка `auth-jwt` (`d5d4019`), а не новая схема прав.

1. Зарегистрируйтесь через интерфейс (`email`, `username`, пароль от 8 символов, не более 72 байт UTF-8). Новая учётная запись всегда получает роль `user`.
2. Войдите по email или username. JWT отправляется в `Authorization: Bearer <token>` при запросах к API. Токен хранится в пределах вкладки (`sessionStorage`, с резервным хранением в памяти).
3. Выход или ответ 401 удаляет токен и приватные данные из интерфейса. После истечения токена нужно войти снова.

| Ресурс | Пользователь | Администратор |
|---|---|---|
| Трекеры | Просмотр/изменение/удаление собственных | Все |
| Лиды и уведомления | Только связанные с собственными трекерами | Все |
| Статистика и счётчики совпадений | Только доступные пользователю лиды | Все |
| Общие посты | Просмотр и добавление | Также удаление |
| Импорт demo | Запрещён (403) | Разрешён |

Без JWT защищённые запросы возвращают 401; обращение к существующему чужому приватному объекту — 403. Скрытие кнопок в UI дополняет серверную проверку прав. Счётчики `match_count` и фильтр `has_matches` не раскрывают чужие лиды. Имена трекеров уникальны без учёта регистра в пределах владельца.

Назначение администратора доступно только оператору с доступом к backend и базе:

```sh
python -m app.create_admin registered-user@example.com
```

Не публикуйте пароли администратора и JWT в README. В API: `POST /auth/register` принимает JSON; `POST /auth/login` принимает form-поля `username` и `password`; `GET /auth/me` возвращает текущую учётную запись. В Swagger используйте **Authorize**.

## Основные workflows

1. **Трекеры:** создать название, ключевые/исключённые фразы и платформы; редактировать, приостанавливать, удалять. При изменении проверяются уже сохранённые посты. Лиды saved/contacted сохраняются как история, даже если перестали соответствовать новым условиям.
2. **Посты и совпадения:** добавить пост; активные трекеры всех пользователей проверяются без учёта регистра. Исключённые фразы блокируют совпадение. Повтор `(platform, external_id)` возвращает 409. Создаются лид и уведомление, но ответ содержит только доступные вызывающему пользователю данные.
3. **Лиды:** `new → saved/dismissed`, `saved → contacted/dismissed`, `contacted → dismissed`, `dismissed → new`. Недопустимый переход возвращает 409. Уведомления можно отметить прочитанными и удалить. Удаление трекера или поста каскадно удаляет связанные лиды и уведомления.

Ошибки 401/403/409/422/503 и сетевые ошибки выводятся в интерфейсе; пароль хранится только как bcrypt-хеш. Ввод пользователя экранируется при отображении.

## Данные и миграции

Таблицы: `users`, `trackers`, `posts`, `matches`, `notifications`. Данные сохраняются в PostgreSQL; локальный Docker использует именованный том. Перезапуск приложения не удаляет данные. Не используйте `docker compose down -v`, если хотите сохранить локальную базу.

Миграции применяются командой `python -m alembic upgrade head`; исторические миграции сохранены. Новая миграция добавляет уникальные индексы email/username без учёта регистра и ограничение роли `user/admin`. Если в существующей базе уже есть аккаунты, различающиеся только регистром, миграция остановится: владельцу нужно разрешить конфликт вручную после резервного копирования. Автоматического удаления данных нет. Старые трекеры без `owner_id` остаются доступны администратору.

## Переменные окружения

| Переменная | Назначение |
|---|---|
| `DATABASE_URL` | PostgreSQL URL. Поддерживаются `postgres://`, `postgresql://`, `postgresql+psycopg2://`; параметры SSL сохраняются |
| `SECRET_KEY` | Случайный секрет для подписи JWT; в production минимум 32 байта |
| `ENVIRONMENT` | `development` локально; `production` на хостинге |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Срок JWT, по умолчанию 60 минут |
| `BCRYPT_ROUNDS` | По умолчанию 12; в production минимум 12; в тестах 4 |
| `PORT` | Порт HTTP для `scripts/start.sh`, по умолчанию 8000 |
| `TEST_DATABASE_URL` | Необязательная отдельная PostgreSQL-база с суффиксом `_test` |

Секреты задаются в `.env` локально и в настройках окружения хостинга. `.env` исключён из Git и образа Docker. Если когда-либо публиковались реальные секреты, их нужно заменить: удаление файла из текущего коммита не удаляет историю.

## Проверки

```sh
python -m pytest -q
python -m alembic check
node --check static/app.js
docker build -t socialradar:assignment8 .
```

Тесты используют отдельную базу `<имя>_test`, создаваемую автоматически локально. При `TEST_DATABASE_URL` база должна уже существовать. Перед очисткой проверяется, что имя отличается от основной базы и заканчивается на `_test`. Не направляйте тесты на рабочие данные.

GitHub Actions запускает тесты с PostgreSQL 16, проверяет миграции и JavaScript. Проверенные версии зависимостей зафиксированы в `requirements.lock`, исходные диапазоны оставлены в `requirements.txt`.

Результаты проверки и оставшиеся ограничения описаны в [docs/VERIFICATION_RU.md](docs/VERIFICATION_RU.md).

## Структура

- `app/api/` — маршруты, `app/services/` — бизнес-логика и проверка владельца.
- `app/models/`, `app/database.py`, `alembic/` — PostgreSQL и миграции.
- `app/security.py`, `app/dependencies.py` — bcrypt, JWT, аутентификация и роли.
- `static/` — существующий frontend с формами регистрации/входа и основными действиями.
- `tests/` — API, интеграционные сценарии, права и настройки запуска.
- `Dockerfile`, `render.yaml`, `scripts/start.sh` — сборка, бесплатный план Render и миграции перед запуском.

## Opportunity Radar — версия 0.5

В **Trackers** создайте активный Bluesky-трекер и нажмите **Find opportunities**.
Один запуск ищет первые 3 ключевые фразы (до 20 результатов на каждую), применяет все
локальные ключевые и исключённые фразы, сохраняет подходящие посты, создаёт приватные
лиды и уведомления только для выбранного трекера. Остальные владельцы получат свои
лиды при сканировании или пересчёте своих трекеров. Общие посты, как и раньше, видны всем.
Полный AT URI идентифицирует оригинал; повторный запуск не создаёт повторных лидов
или уведомлений. После успешного запуска действует пауза 60 секунд на трекер.
Это ограниченный поиск по кнопке, а не непрерывный мониторинг всей сети. Пустой результат
показывается честно; при ошибке внешнего API прошлые результаты остаются.

В **Feed** доступны сортировка **Highest priority**, фильтр **Requests detected** и
раскрываемое объяснение оценки. Правила v1: совпадение ключевых слов +40, явный запрос
на английском или русском +35, упоминание бюджета +15, публикация за последние 48 часов
+10, явное предложение собственных услуг −35. Диапазон 0–100. Это эвристика приоритета,
не вероятность сделки; возможны ложные совпадения, отрицания и неподдерживаемые языки.
Дата публикации хранится отдельно от даты импорта; для старых ручных постов свежесть
не предполагается. Оценки пересчитываются при чтении, поэтому стареют вместе с постом.
Saved/contacted-лиды, переставшие соответствовать трекеру, сохраняются с оценкой 0
и пометкой Retained history.

Перед запуском версии примените `python -m alembic upgrade head` (новая миграция
`c91a6f2012de`). Она сохраняет старые Threads/manual/demo-данные. Threads остаётся
**manual only** до одобрения Meta на публичный поиск и проверки токена; интерфейс не
выдаёт эти записи за работающую интеграцию. Секреты Meta в Git добавлять нельзя.

Проверка разработки: Python 3.13, PostgreSQL 16, `pytest`, `alembic check`,
`node --check static/app.js`. Для защиты покажите создание трекера, живой scan,
объяснение оценки, saved → contacted, отсутствие дублей после повторного запуска,
изоляцию второго аккаунта и сохранность данных. Заранее подготовьте подписанные
примеры запросов и предложений услуг: реальная поисковая выдача меняется.

## Automatic client-request monitoring — version 0.6

Enable **Automatically find new client requests** on an active Bluesky tracker.
Use up to three service phrases. Existing trackers stay opted out until enabled.
Monitoring starts from the enable time; it does not turn historical keyword matches
into new-order alerts. Pausing the tracker stops checks; changing service settings or
re-enabling starts a new monitoring period. Saved/contacted history is retained.

The detector requires explicit hiring/request language close to a whole service
phrase in the same sentence. It rejects service advertisements, job seekers,
learning/homework posts and explicit negations. It currently covers Russian and
English patterns. This is a conservative, explained heuristic: ambiguous posts
may be missed and false positives remain possible. It cannot verify a buyer's
identity or guarantee a paid order. Manual-only trackers retain keyword matching.

Notifications are stored privately in PostgreSQL even while the browser is closed.
An open, visible tab checks its notification counter every 30 seconds. There is
no email, Telegram message or operating-system push notification in this version.

Automatic scans persist the completed time window and pagination cursors. Each
scheduler tick handles up to three due trackers and one page (up to 100 posts) per
service phrase. Additional pages resume in a later tick without advancing the
watermark early. A two-minute overlap and database uniqueness prevent gaps from
normal indexing delay and repeated alerts. Provider search/index limitations can
still omit posts. Scheduler delays and a busy tracker queue can increase latency.
Failures preserve the last successful checkpoint and retry after about 10 minutes.
A shared PostgreSQL advisory lock prevents overlapping workers.

### Scheduler setup

On the existing free Render service use the GitHub Actions workflow
`.github/workflows/monitor.yml`; it wakes the server and calls the protected tick
endpoint approximately every 10 minutes. GitHub schedules can be delayed, run
only from the default branch, and may disable after extended repository inactivity.
Do not describe this as instant or guaranteed continuous monitoring.

1. Deploy version 0.6 with migration `d04ba92e531c` applied.
2. Set a cryptographically random `MONITOR_JOB_TOKEN` of at least 32 bytes in Render.
3. Set the same value in the GitHub repository Actions secret `MONITOR_JOB_TOKEN`.
4. Set repository variable `SOCIALRADAR_URL` to the application's HTTPS origin.
5. Merge the workflow to the default branch and run **Find new client requests**
   once manually; verify the workflow and tracker last-check/error status.

The scheduler credential only permits the bounded monitoring tick; it cannot log
in as a user or read private leads. Keep it out of Git and logs. Normal user JWTs
cannot invoke the internal endpoint. The status API indicates credential setup,
not proof that an external scheduler is running; last-check time is the evidence.
No new paid Render service is required by this workflow. Existing free-tier
limits still apply.

For an independently managed server with database access, an alternative is
`python -m app.monitoring_worker --once` from cron, or
`python -m app.monitoring_worker` as a supervised worker. Configure only the intended
scheduler; the database lock protects against accidental overlap. The worker
handles SIGTERM by finishing its current bounded tick before stopping.
