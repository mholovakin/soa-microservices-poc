# soa-microservices-poc

[![ci](https://github.com/mholovakin/soa-microservices-poc/actions/workflows/ci.yml/badge.svg)](https://github.com/mholovakin/soa-microservices-poc/actions/workflows/ci.yml)

Навчальний прототип мікросервісної системи: оцінка сонячного потенціалу даху за кліком на карту.
Мета – показати оркестрацію, хореографію та service discovery на мінімальному коді.

**Усі обчислення тут – заглушки.** Сервіси повертають детерміновані вигадані числа, які залежать лише від
координат запиту (`poc/shared/mocks.py`); кожна відповідь має поле `"mock": true`. Справжніх алгоритмів і
моделей у репозиторії немає. Єдині справжні дані – аерознімок одного кварталу й контури будівель у вебклієнті
(відкриті геодані Geobasis NRW, ліцензія dl-de/zero-2-0); розрахунок із ними не пов’язаний.

```mermaid
flowchart LR
    web["web<br/>сторінка-демо"] -->|"REST, X-API-Key"| gw["api-gateway"]
    gw --> ins["insights-api<br/>оркестратор"]
    ins --> roof["roof-service"]
    ins --> solar["solar-service"]
    roof --> geo["geodata-service"]
    solar --> geo
    roof --> pv["pv-detect-api"]
    pv -.->|"pv.detect.requested"| bus[["Redis Streams"]]
    bus -.-> worker["pv-detect-worker"]
    worker -.->|"pv.detect.completed / failed"| bus
    bus -.-> ins
```

| Що показано | Як |
|---|---|
| Оркестрація | `insights-api` веде запит покроково через REST: дах, потім розкладка панелей і виробіток |
| Хореографія | пошук уже встановлених панелей іде у фоні: сервіси обмінюються подіями через Redis Streams, ніхто нікого не викликає |
| Service discovery | сервіси знають лише імена одне одного; адреси всіх екземплярів дає DNS мережі Docker, виклики розподіляються по черзі (`poc/shared/discovery.py`) |
| Стійкість | без `pv-detect` відповідь приходить з позначкою `unchecked`; без воркера завдання чекає в черзі; без обов'язкового сервісу – `503` з його назвою |
| Специфікація API | OpenAPI 3.1 для кожного сервісу та AsyncAPI 3.0 для подій у [spec/](spec/), згенеровані з коду |

## Запуск

Потрібен Docker з Compose v2.

```bash
docker compose up -d --build --wait
```

Назовні відкрито вебклієнт <http://127.0.0.1:8081> (клік на будинку на знімку запускає всі три процеси) і шлюз
<http://127.0.0.1:8080/docs> (Swagger UI, ключ `demo-key`). Решта сервісів доступна лише всередині мережі Docker.

```bash
# процес 1: оцінка даху; у відповіді existingPv.status = "pending" і jobId
curl -H "X-API-Key: demo-key" "http://127.0.0.1:8080/v1/insights?lat=35.12&lon=20.5"
# процес 3: стан фонового завдання
curl -H "X-API-Key: demo-key" "http://127.0.0.1:8080/v1/jobs/<jobId>"
# процес 2: перерахунок після правок
curl -H "X-API-Key: demo-key" -H "Content-Type: application/json" \
     -d '{"buildingId": "<buildingId>", "panelId": "mock-450"}' "http://127.0.0.1:8080/v1/layout"
```

Масштабування без зміни налаштувань – нові екземпляри знаходяться за іменем сервісу:

```bash
docker compose up -d --wait --no-recreate --scale solar-service=3
curl -H "X-API-Key: demo-key" "http://127.0.0.1:8080/v1/system/discovery"
```

Поле `meta.servedBy` у кожній відповіді показує, які екземпляри її обслужили, а `meta.calls` – дерево викликів
між сервісами з кодами й часом (вебклієнт малює його в блоці «Хто кого викликав»). Журнали всіх сервісів мають
спільний `requestId`: `docker compose logs | grep <requestId>`.

## Тести

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt   # Windows: .venv\Scripts\pip
.venv/bin/python -m pytest -v                # 5 модульних, 11 наскрізних, 5 на масштабування й відмови
.venv/bin/python scripts/measure.py          # час відповіді процесів
docker compose run --rm spec-export          # оновити spec/ після зміни контрактів
docker compose down -v --rmi local           # прибрати все
```

Модульні тести не потребують Docker; решта працює із запущеним стеком і пропускається, якщо його немає.

## Спрощення

- Один образ для всіх сервісів (команда запуску обирає сервіс); у реальній системі кожен сервіс має свій образ.
- Вебклієнт – одна статична сторінка за nginx з одним аерознімком; будинкам на ньому відповідають умовні координати
  для заглушок, тому числа й результат перевірки наявних панелей зі знімком не пов’язані.
- Redis виконує дві ролі: шина подій (db 0) і сховища трьох сервісів (db 1–3, у кожного свого власника).
- Ключі API задано змінною середовища; немає TLS, метрик, черги невдалих повідомлень і збереження даних на диск.
- Растри не передаються: сервіси обмінюються лише посиланням `imageRef`.
