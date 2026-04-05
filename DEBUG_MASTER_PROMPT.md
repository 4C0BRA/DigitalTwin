# MASTER DEBUG PROMPT — Digital Twin Locomotive Dashboard
## Full-System Audit Against Engineering Whitepaper v2.0 + Supplement A

---

> **Инструкция по применению:**  
> Вставь этот промт в начало сессии с AI-ассистентом, у которого есть доступ к твоей кодовой базе (Cursor, Copilot Chat, Claude с прикреплёнными файлами).  
> Затем прикрепи все файлы проекта ИЛИ добавь команду: *"Прочитай структуру проекта начиная с корневой папки и проверь каждый файл."*  
> Промт содержит **конкретные числа, алгоритмы и контракты** из официальной спецификации — ассистент будет сверять код именно с ними, а не с общими best practices.

---

## РАЗДЕЛ 0 — КОНТЕКСТ И РОЛЬ АССИСТЕНТА

Ты — ведущий инженер по аудиту fullstack-систем реального времени. Тебе предстоит провести **полный технический аудит** прототипа «Цифровой двойник локомотива». Система обслуживает машинистов и диспетчеров КТЖ (Казахстанские железные дороги) и работает с локомотивами KZ8A (Alstom Prima T8) и ТЭ33А (GE Evolution Series).

**Источник истины:** Engineering Whitepaper v2.0 + Supplement A (далее «Спецификация»). Всё, что противоречит Спецификации — баг. Всё, чего нет в коде, но есть в Спецификации — пропуск.

**Принцип проверки:** Не давай общих советов. Для каждого найденного несоответствия выводи:
```
[ФАЙЛ] путь/к/файлу.py (строка N)
[СПЕКА] что требует Спецификация (с указанием раздела)
[КОД]   что реально написано
[РИСК]  что сломается на демо / потеря каких баллов
[ФИКСМинимальный патч для исправления (код или псевдокод)
```

Работай методично — файл за файлом, взаимодействие за взаимодействием. Начни с `services/simulator/`, затем `services/broker/`, затем `services/api/`, затем `frontend/`, затем Docker-слой, затем сквозные интеграционные проверки.

---

## РАЗДЕЛ 1 — АУДИТ: СИМУЛЯТОР ТЕЛЕМЕТРИИ

### 1.1 Проверка JSON-схемы (Whitepaper §5.1–5.2)

Найди файл симулятора (вероятно `simulator.py`, `generator.py`, `mock_telemetry.py` или аналог). Проверь, что каждое генерируемое сообщение содержит **все** следующие поля в точном формате:

```json
{
  "header": {
    "seq_no": <uint64, монотонно растёт>,
    "event_time_ms": <int64, Unix epoch ms>,
    "source_id": "<LocoModel>-<UnitID>-<Subsystem>-<SensorGroup>",
    "quality_state": "valid",
    "schema_version": "2.0.0"
  },
  "locomotive": {
    "model": "KZ8A" | "ТЭ33А",
    "unit_id": "<string>",
    "position": { "lat": <float>, "lon": <float>, "speed_kmh": <float>, "heading_deg": <int> }
  },
  "traction": { ... },
  "brakes": {
    "brake_trip_event": <boolean>,
    "brake_pipe_pressure_kgf": <float>,
    "main_reservoir_pressure_kgf": <float>,
    "brake_cylinder_pressures_kgf": [<8 floats для KZ8A, 6 для ТЭ33А>],
    "feed_pipe_pressure_kgf": <float>,
    "pipe_dp_rate_kgf_per_s": <float>
  },
  "electrical": { ... },
  "health_index": {
    "hi_value": <float 0.000–1.000>,
    "grade": "A"|"B"|"C"|"D"|"E",
    "trend_penalty": <float>,
    "kill_switch_active": <boolean>,
    "subsystem_scores": {
      "brake": <float>, "traction": <float>,
      "cooling": <float>, "electrical": <float>
    },
    "computed_at_ms": <int64>
  },
  "active_faults": [<array, может быть пустым>],
  "trend": {
    "parameter": <string>,
    "slope_per_min": <float>,
    "predicted_5min": <float>,
    "ttw_min": <float | null>,
    "window_size_pts": 600
  }
}
```

**Критические проверки:**

- [ ] `seq_no` реально инкрементируется — не сбрасывается при каждом сообщении
- [ ] `event_time_ms` — Unix epoch в **миллисекундах**, не секундах (частая ошибка)
- [ ] `quality_state` принимает только: `"valid"` / `"stale"` / `"missing"` / `"degraded"`
- [ ] `brake_trip_event` — тип **boolean**, не string `"true"`/`"false"`, не int 0/1
- [ ] `hi_value` — float с тремя знаками (0.921), не int (92)
- [ ] `window_size_pts` всегда равен 600 (Whitepaper §3.6)

### 1.2 Проверка трёх режимов симулятора (Supplement §7.4)

Симулятор должен поддерживать три CLI-режима. Проверь наличие и корректность каждого:

**Режим `normal`:**
- Скорость: синусоида в диапазоне 60–110 км/ч (не константа, не чистый рандом)
- T° охлаждения: базовая 82–89°C, слабый шум ±1°C
- Давление ТМ: 5.05 ± 0.1 kgf/cm²
- `brake_trip_event`: всегда `false`
- `grade`: должен быть `A` или `B` при нормальных значениях

**Режим `spike` / `highload`:**
- Частота эмиссии: в 10 раз выше нормальной (если normal = 1Hz, spike = 10Hz)
- Значения параметров НЕ должны меняться — только частота
- Проверь: UI при spike не должен зависать. Если симулятор ускоряется, а broker не батчит — это баг

**Режим `brake_fail`:**
- Через 20–30 секунд после старта: `brake_trip_event` становится `true`
- `brakes.brake_pipe_pressure_kgf` падает ниже 3.5 (KZ8A) или 3.6 (ТЭ33А)
- `pipe_dp_rate_kgf_per_s` > 0.4 (Whitepaper §2.1.2, параметр №5)
- После активации: `health_index.hi_value` ДОЛЖЕН стать 0.000, `grade` = `"E"`
- `kill_switch_active` ДОЛЖЕН стать `true`
- `recommended_action` в active_faults: **"Тормозная система неисправна. СТОП. Не начинать движение."**

### 1.3 Проверка физической реалистичности данных

Все генерируемые значения должны оставаться в физически допустимых диапазонах:

| Параметр | Допустимый диапазон | Источник |
|----------|-------------------|---------|
| Скорость | 0 – 160 км/ч | физика |
| T° статора ТЭД (KZ8A) | 20 – 160 °C | Whitepaper §2.1.1 |
| T° охл. жидкости (ТЭ33А) | 20 – 110 °C | Whitepaper §2.2.1 |
| Давление масла GEVO (ТЭ33А) | 0 – 10 bar | Whitepaper §2.2.1 |
| Давление ТМ | 0 – 6 kgf/cm² | Whitepaper §2.1.2 |
| Напряжение КС (KZ8A) | 15 – 33 kV | Whitepaper §2.1.3 |
| Частота вращения GEVO | 200 – 1100 RPM | Whitepaper §2.2.1 |

Проверь: нет ли выбросов за эти границы при долгом запуске (race condition в генераторе рандома).

---

## РАЗДЕЛ 2 — АУДИТ: HEALTH INDEX ENGINE (Broker / Backend)

Это самый критичный модуль. Ошибка здесь = неправильный HI = провал на защите.

### 2.1 Функция paramScore(v) — Whitepaper §3.2

Найди реализацию функции нормализации. Должна быть **точно такая** кусочно-линейная функция:

```
v < 0.20  → s = 0.000                            [Critical trip]
v < 0.50  → s = (v − 0.20) / 0.30 × 0.500        [Critical approach]
v < 0.70  → s = 0.500 + (v − 0.50) / 0.20 × 0.500 [Warning zone]
v ≥ 0.70  → s = 1.000                             [Normal]
```

**Проверь граничные значения (unit test в уме):**
```
paramScore(0.00) → 0.000  ← критическое отключение
paramScore(0.20) → 0.000  ← граница критической зоны
paramScore(0.20001) → ~0.0003  ← начало зоны critical-approach
paramScore(0.35) → 0.250  ← середина critical-approach
paramScore(0.50) → 0.500  ← граница warning
paramScore(0.60) → 0.750  ← середина warning
paramScore(0.70) → 1.000  ← граница нормы
paramScore(1.00) → 1.000  ← норма
```

**Частые баги:**
- Используется `v > 0.20` вместо `v >= 0.20` — смещение на один отсчёт
- Перепутаны порядок условий в if-elif — wrong branch выбирается
- `v` не нормализуется к [0,1] перед вызовом (если сырое значение, например 118°C, подаётся напрямую)

### 2.2 Функция compute_penalty(β) — КРИТИЧЕСКАЯ ОШИБКА НАКОПЛЕНИЯ (Whitepaper §3.5)

Это самая частая логическая ошибка. Проверь реализацию тренд-штрафа:

**ПРАВИЛЬНО — if-else, взаимоисключающие ветки:**
```python
def compute_penalty(beta, T_current, T_warn, T_crit):
    T_pred_5  = T_current + beta * 5
    T_pred_15 = T_current + beta * 15

    if T_pred_5 >= T_crit:
        return 0.12          # ← RETURN немедленно
    elif T_pred_5 >= T_warn and T_current < T_warn:
        return 0.04          # ← RETURN немедленно
    elif T_pred_15 >= T_warn and T_current < T_warn:
        return 0.02          # ← RETURN немедленно
    else:
        return 0.00
```

**НЕПРАВИЛЬНО — накопление (баг из первой версии):**
```python
# НЕ ДОЛЖНО БЫТЬ ТАКОГО:
delta = 0.0
if T_pred_5 >= T_crit:
    delta += 0.08   # ← баг: не return
if T_pred_5 >= T_warn:
    delta += 0.04   # ← баг: оба условия могут быть true одновременно
return delta        # ← результат: до 0.12 вместо максимум 0.12, но через неправильную логику
```

Проверь: если T_current = 80°C, T_warn = 92°C, T_crit = 102°C, beta = 5.0:
- T_pred_5 = 80 + 5×5 = 105°C > T_crit=102 → penalty должен быть 0.12 (первая ветка)
- Никакие другие ветки не должны добавлять к этому

### 2.3 Kill Switch — Whitepaper §3.7

Проверь функцию compute_final_HI():

```python
# ПРАВИЛЬНАЯ логика:
def compute_final_HI(HI_trended, brake_trip_event, other_scores):
    # Абсолютный приоритет — работает ДО всего остального
    if brake_trip_event == True:
        return {
            "hi_value": 0.000,
            "grade": "E",
            "kill_switch_active": True,
            "message": "BRAKE SYSTEM CRITICAL — MOVEMENT PROHIBITED"
        }
    
    # Вторичная защита
    if any(s == 0.000 for s in other_scores):
        return {
            "hi_value": min(HI_trended, 0.290),
            "grade": "D" if min(HI_trended, 0.290) >= 0.30 else "E",
            "kill_switch_active": False
        }
    
    return {"hi_value": HI_trended, ...}
```

**Проверки:**
- [ ] Kill switch вызывается **до** вычисления HI_trended, а не после
- [ ] При `brake_trip_event=True` И всех остальных параметрах в норме → HI = 0.000 (не 0.40×0.00 + 0.60×1.0 = 0.60)
- [ ] При `brake_trip_event=False` и `s_traction=0` → HI = min(HI_trended, 0.290), не 0.000
- [ ] `kill_switch_active` в JSON-ответе отражает реальное состояние

### 2.4 Весовые коэффициенты — Whitepaper §3.1

Проверь, что сумма весов = 1.000 ровно:

```
w_brake      = 0.40
w_traction   = 0.30
w_cooling    = 0.18
w_electrical = 0.12
─────────────────────
ИТОГО        = 1.00  ← если не 1.00, HI будет систематически смещён
```

Проверь: веса читаются из `thresholds.json` раздела `hi_weights`, а не захардкожены.

### 2.5 OLS Trend Engine — Whitepaper §3.6

Проверь реализацию линейной регрессии на скользящем окне:

```
N = 600  (10 минут при 1 Hz — должно быть именно 600, не 60, не 100)
β = Σ[(xᵢ - x̄)(yᵢ - ȳ)] / Σ[(xᵢ - x̄)²]
β_per_min = β × 60  ← конвертация из units/sec в units/min
TTW = (T_warn − T_current) / β_per_min  ← только если β > 0 И T_current < T_warn
```

**Проверки:**
- [ ] Размер буфера = 600, не меньше
- [ ] При β ≤ 0 → TTW = null (не бесконечность, не NaN, не отрицательное число)
- [ ] При T_current ≥ T_warn → TTW = null (параметр уже в Warning, TTW не применимо)
- [ ] `slope_per_min` в JSON — в units/min, не units/sec
- [ ] `predicted_5min` = T_current + β_per_min × 5 (не β × 5)

### 2.6 Batching + Throttling — Supplement §7.4, архитектура

Найди батч-логику в broker:

- [ ] Батч-окно = 250ms (не 1000ms, не 100ms)
- [ ] При spike режиме (10Hz входящий поток): broker НЕ отправляет 10 WS-пакетов в секунду клиентам — он батчит и отправляет 4 пакета/сек (1000ms / 250ms)
- [ ] Для числовых параметров в батче берётся **последнее** значение, не среднее (кроме массива ТЭД — там усредняется)
- [ ] DTC-коды в батче: union (все уникальные DTC за окно, не только последний)

### 2.7 DTC Debounce — Supplement §PARTIAL#4

```javascript
// Проверь: debounce окно = 30 секунд (30000ms)
const DEBOUNCE_MS = 30000;

// Ключ должен включать dtcCode + sourceId + axleId (если применимо)
const key = `${dtcCode}:${sourceId}:${axleId}`;
```

**Проверки:**
- [ ] Один и тот же DTC не стреляет чаще раза в 30 секунд
- [ ] При `clearAlert()` ключ удаляется из словаря (не просто сбрасывается таймер)
- [ ] При смене brake_trip_event false→true→false: clearAlert вызывается при false

### 2.8 EMA Smoothing — Supplement §PARTIAL#1

```javascript
// α = 0.15 — именно это значение из Supplement
// EMA применяется ТОЛЬКО к display-данным, НЕ к HI-расчёту
const alpha = 0.15;
y_ema[t] = alpha * y_raw[t] + (1 - alpha) * y_ema[t-1];
```

**Проверки:**
- [ ] EMA применяется на frontend к значениям для отображения на графике
- [ ] HI Engine на backend получает raw значения (не EMA)
- [ ] При инициализации: `y_ema[0] = y_raw[0]` (не 0)

### 2.9 Hot-reload thresholds.json — Supplement §5.2

Проверь file-watcher:

```python
# Python
from watchdog.observers import Observer  # или аналог
# Watcher должен:
# 1. Обнаружить изменение в thresholds.json
# 2. Перезагрузить конфиг в HI Engine
# 3. Новые значения применяются к СЛЕДУЮЩЕМУ батчу (≤1 секунда)
# 4. Логировать: "Thresholds hot-reloaded: v{version}"
```

**Проверки:**
- [ ] `PATCH /api/v2/thresholds` записывает в `thresholds.json` (не в память)
- [ ] Watcher поднят при старте сервиса
- [ ] Изменение порога применяется без рестарта контейнера
- [ ] Версия в `_meta.version` обновляется при каждом PATCH

---

## РАЗДЕЛ 3 — АУДИТ: REST API (services/api/)

### 3.1 Наличие всех эндпоинтов — Supplement §1.1

Проверь что **все** следующие роуты существуют и отвечают:

| Метод | Путь | Auth | Ожидаемый ответ |
|-------|------|------|----------------|
| GET | `/api/v2/health` | Нет | `{"status": "ok", "uptime_s": N, "ws_clients": N}` |
| POST | `/api/v2/auth/token` | Нет | `{"access_token": "...", "token_type": "bearer", "expires_in": 3600}` |
| GET | `/api/v2/telemetry/{source_id}/history` | Bearer | Массив TelemetryFrame |
| GET | `/api/v2/telemetry/{source_id}/export` | Bearer | CSV или PDF file download |
| PATCH | `/api/v2/thresholds` | Bearer + Admin | Обновлённый конфиг |
| GET | `/api/v2/thresholds` | Bearer | Текущий конфиг |
| GET | `/api/v2/events` | Bearer | Массив событий/DTC |
| GET | `/api/docs` | Нет | Swagger UI HTML |

### 3.2 JWT Authentication — Supplement §PARTIAL#3

```python
# Проверь:
JWT_SECRET = os.environ["JWT_SECRET"]   # Из ENV, не захардкожен
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_SECONDS = 3600
```

**Проверки:**
- [ ] `JWT_SECRET` читается из ENV, не из файла и не захардкожен в коде
- [ ] POST /auth/token с неверным паролем → 401 (не 500, не 200 с ошибкой)
- [ ] PATCH /thresholds без токена → 401
- [ ] PATCH /thresholds с токеном dispatcher (не admin) → 403
- [ ] Токен с истёкшим exp → 401 (проверить что middleware перехватывает JWTError)

### 3.3 Role-based access — Supplement §PARTIAL#3

| Эндпоинт | driver | dispatcher | admin |
|----------|--------|-----------|-------|
| GET /telemetry/history | ✅ | ✅ | ✅ |
| GET /telemetry/export | ✅ | ✅ | ✅ |
| PATCH /thresholds | ✗ | ✗ | ✅ |

### 3.4 Экспорт — Supplement §4.1–4.3

**CSV-формат (проверь заголовок):**
```
timestamp_ms,source_id,speed_kmh,elec_drive_power_kw,coolant_temp_c,
oil_pressure_bar,brake_pipe_kgf,stator_temp_c,hi_value,grade,active_faults
```

**Проверки:**
- [ ] GET /export?format=csv → Content-Type: text/csv, Content-Disposition: attachment
- [ ] GET /export?format=pdf → Content-Type: application/pdf
- [ ] Запрос окна > 24h → 413 (слишком большой диапазон)
- [ ] PDF содержит: HI итог, subsystem bars, список алертов, ключевые параметры, маршрут

### 3.5 History API — параметры запроса

```
GET /api/v2/telemetry/{source_id}/history?from_ms=...&to_ms=...&downsample_hz=1.0&format=json
```

**Проверки:**
- [ ] `from_ms` / `to_ms` — миллисекунды (не секунды, не ISO строки)
- [ ] `downsample_hz` = 0.1 возвращает агрегат по 10-секундным окнам
- [ ] Отсутствие `from_ms` → 400 Bad Request (required параметр)
- [ ] Несуществующий `source_id` → 404 (не 200 с пустым массивом)

### 3.6 /health — метрики сервиса

```json
{
  "status": "ok",
  "uptime_s": 3842,
  "ws_clients": 4,
  "last_message_ms": 1743785001200,
  "queue_size": 0,
  "batch_latency_p95_ms": 23
}
```

- [ ] `ws_clients` — реальное количество подключённых WS-клиентов
- [ ] `last_message_ms` — время последнего принятого сообщения от симулятора
- [ ] Эндпоинт доступен без аутентификации (для Docker healthcheck)

---

## РАЗДЕЛ 4 — АУДИТ: FRONTEND (frontend/src/)

### 4.1 WebSocket Client — ResilientWebSocket (Supplement §6.2)

Найди класс/хук для WS-соединения. Проверь **все параметры**:

```javascript
// Правильные константы:
baseDelayMs  = 500      // Первый retry через 500ms (не 1000, не 5000)
maxDelayMs   = 30000    // Максимальная задержка 30 сек
jitterFactor = 0.3      // ±30% jitter (предотвращает thundering herd)
maxAttempts  = 20       // ~5 минут суммарно до FAILED
pingInterval = 5000     // Проверка heartbeat каждые 5 сек
heartbeatTimeout = 10000 // Если нет сообщений 10 сек → force reconnect
```

**Проверки reconnect state machine:**
- [ ] ws.onclose с code=1000 (intentional) НЕ вызывает scheduleReconnect()
- [ ] ws.onerror не вызывает scheduleReconnect() напрямую (только onclose)
- [ ] После успешного reconnect: `attempt` сбрасывается в 0
- [ ] Delay вычисляется: `min(baseDelay × 2^attempt, maxDelay) × (1 ± jitter)`

### 4.2 Connection Status UI — Supplement §6.3

Найди компонент индикатора соединения. Проверь строки для каждого состояния:

| State | Текст | Цвет |
|-------|-------|------|
| CONNECTED | `"● Онлайн"` | `#5DCAA5` (зелёный) |
| CONNECTING | `"◌ Подключение..."` | `#EF9F27` (янтарный) |
| BACKING_OFF | `"⟳ Переподключение через Xс"` | `#EF9F27` |
| ERROR | `"✕ Ошибка канала"` | `#E24B4A` |
| FAILED | `"✕ НЕТ СВЯЗИ"` | `#E24B4A` |

**При состоянии НЕ CONNECTED:**
- [ ] Числа на дашборде покрыты `opacity: 0.5`
- [ ] К каждому числу добавлен текст `[УСТАРЕЛО]`
- [ ] HI виджет показывает последнее известное значение + мигающая янтарная рамка
- [ ] Кнопка `"Переподключить"` видима и работает

### 4.3 Health Index Widget — Glance Test (Supplement §0.2)

Проверь компонент HealthIndexWidget:

```
Требования к отображению:
- Число HI (0–100): font-size ≥ 72px, font-weight ≥ 500
- Grade (A/B/C/D/E): font-size ≥ 48px, рядом с числом
- Recommended action: одна строка, font-size ≥ 16px, простой русский
```

**Цвета фона виджета по grade (Supplement §0.2):**
```
Grade A → background: #1A3D2B  (тёмно-зелёный)
Grade B → background: #1A3020  (приглушённо-зелёный)
Grade C → background: #3D2E00  (янтарный)
Grade D → background: #3D1000  (красно-янтарный)
Grade E → background: #2D0000  + CSS animation: flashing
```

**Grade E — обязательные элементы:**
- [ ] Полноширинный баннер: `"ДВИЖЕНИЕ ЗАПРЕЩЕНО"` (не `"STOP"`, не `"CRITICAL"`)
- [ ] CSS анимация мигания (opacity 1.0 → 0.3 → 1.0, период ~1 сек)
- [ ] Звуковой сигнал или визуальная пульсация (хотя бы border)

### 4.4 Alert Panel — Приоритизация (Supplement §0.4)

```
ПОРЯДОК ОТОБРАЖЕНИЯ (строгий):
  1. brake_trip_event=TRUE → всегда первый, blood-red
  2. Critical fault (любой s=0) → второй, красный
  3. Trend alert (TTW < 10 мин) → третий, янтарный
  4. Warning threshold → collapsible, ниже
  5. DTC logs → только через "Details"
```

**Проверки:**
- [ ] Максимум **3 алерта** видны одновременно (не 10, не все)
- [ ] Каждый алерт содержит `recommended_action` на **русском языке** (не DTC-код)
- [ ] При brake_trip: алерт с текстом `"Тормозная система неисправна. СТОП. Не начинать движение."` — **первый** в списке

### 4.5 Строки `recommended_action` — Supplement §0.3

Для каждого из следующих условий проверь, что в UI отображается **именно эта строка** (не техническое сообщение для ИТ):

| Условие | Обязательная строка |
|---------|-------------------|
| `brake_trip_event = true` | `"Тормозная система неисправна. СТОП. Не начинать движение."` |
| T° охл. в Warning (>92°C для ТЭ33А) | `"Температура охлаждения повышена. Снизьте нагрузку до позиции 4."` |
| Давление масла в Warning (<2.8 bar) | `"Давление масла низкое. Остановитесь и сообщите диспетчеру."` |
| Trend TTW < 7 мин | `"Температура растёт. Следующая остановка обязательна для осмотра."` |
| Grade C (HI 0.55–0.74) | `"Состояние удовлетворительное. Сообщите диспетчеру при следующей остановке."` |

### 4.6 Top-5 Факторов HI — Supplement §PARTIAL#2

Найди функцию `computeTop5Factors()`:

```javascript
// Должна:
// 1. Для каждого параметра считать: contribution_loss = weight × (1.0 − score)
// 2. Фильтровать: contribution_loss > 0.001
// 3. Сортировать по loss убыванию
// 4. Брать первые 5
// 5. Каждый фактор: { label: "T° охладителя", loss: 0.032, score: 0.82 }
```

**Проверки UI:**
- [ ] Панель «ТОП-5 ФАКТОРОВ СНИЖЕНИЯ ИНДЕКСА» видна
- [ ] Bar chart для каждого фактора (длина бара пропорциональна loss)
- [ ] Значение loss отображается как `-X.X` (точек, а не %)
- [ ] Клик на фактор → открывает trend-chart этого параметра

### 4.7 EMA на Frontend — Supplement §PARTIAL#1

```javascript
// α = 0.15 строго
// Инициализация: первый sample = raw (не 0)
// Применяется к: графики display
// НЕ применяется к: данные в ring buffer (replay должен показывать сырые данные)
```

- [ ] `alpha` = 0.15 (не 0.3, не 0.5)
- [ ] Инициализация `emaState[key] = rawValue` при первом вызове
- [ ] EMA не применяется к HI-значениям (только к sensor values)

### 4.8 Ring Buffer для Replay — Supplement §2.2

```javascript
const REPLAY_CAPACITY = 900;  // 15 мин × 60 сек × 1 Hz = 900 фреймов ТОЧНО
```

**Проверки:**
- [ ] Буфер вмещает именно 900 фреймов (не 60, не 600)
- [ ] При заполнении: старые фреймы вытесняются (circular, не throw error)
- [ ] В live-режиме новые фреймы добавляются в буфер даже если не отображаются
- [ ] В replay-режиме: WS соединение остаётся активным (новые данные продолжают собираться)

### 4.9 Replay State Machine — Supplement §2.3

```
LIVE → [клик на timeline] → REPLAY_PAUSED
REPLAY_PAUSED → [play] → REPLAY_PLAYING
REPLAY_PLAYING → [drag cursor к live-краю] → LIVE
```

**Проверки:**
- [ ] В REPLAY режиме: HI виджет отображает исторический HI, не текущий
- [ ] Кнопки: ◄◄ (−10 сек), ◄ (−1 сек), ‖ (pause), ► (+1 сек), ►► (+10 сек)
- [ ] Скорость воспроизведения: 1× и 2× (Supplement §2.3 — `replaySpeed`)
- [ ] Кнопка ⚑ «Отметить событие» сохраняет тег через POST /events/tags
- [ ] При возврате в live: все дисплеи обновляются последним живым фреймом

### 4.10 Карта маршрута — Supplement §3.1–3.3

Найди компонент карты:

**Данные маршрута (route.json или inline):**
```json
{
  "route_id": "KZ-TKT-AKL-001",
  "sections": [
    { "from_km": 0, "to_km": 185, "speed_limit_kmh": 120 },
    { "from_km": 185, "to_km": 246, "speed_limit_kmh": 80,
      "restriction": { "type": "SPEED_RESTRICTION", "active": true, "color": "#EF9F27" } }
  ]
}
```

**Проверки:**
- [ ] Маркер локомотива двигается в реальном времени
- [ ] Зоны ограничений скорости выделены цветом (#EF9F27 для Warning, #E24B4A для Critical)
- [ ] Отображается: текущий км, текущая скорость, ETA до следующей остановки
- [ ] При скорости выше лимита → визуальный алерт на карте

### 4.11 Тёмная тема

- [ ] CSS переменные использованы (не захардкоженные цвета)
- [ ] `prefers-color-scheme: dark` поддерживается ИЛИ есть ручное переключение
- [ ] Все элементы читаемы в обоих режимах (контраст ≥ WCAG AA = 4.5:1 для текста)

---

## РАЗДЕЛ 5 — АУДИТ: DOCKER И ИНФРАСТРУКТУРА

### 5.1 docker-compose.yml — Supplement §7.1

Проверь наличие и конфигурацию всех 5 сервисов:

| Сервис | Порт | Ключевые ENV | Healthcheck |
|--------|------|-------------|------------|
| `simulator` | — | WS_BROKER_URL, LOCO_COUNT, EMIT_RATE_HZ | — |
| `broker` | 8765 (WS) | THRESHOLD_CONFIG, LOG_LEVEL | curl /health на порту 8700 |
| `api` | 8080 (REST) | DATABASE_URL, JWT_SECRET, THRESHOLD_CONFIG | — |
| `db` | 5432 | POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD | pg_isready |
| `frontend` | 3000 | VITE_API_URL, VITE_WS_URL | — |

**Проверки:**
- [ ] `depends_on` с `condition: service_healthy` для db и broker
- [ ] `restart: unless-stopped` на всех сервисах (не только некоторых)
- [ ] `volumes` для thresholds.json монтируется как `:ro` (read-only)
- [ ] `broker-logs` volume для persistence логов

### 5.2 Секреты и .env — Supplement §7.2, Security

```bash
# .env.example должен содержать:
JWT_SECRET=change_me_to_a_long_random_string_32chars
DB_PASSWORD=change_me_to_secure_db_password
ADMIN_USERNAME=admin
ADMIN_PASSWORD=change_me
```

**КРИТИЧЕСКИЕ проверки безопасности:**
- [ ] `.env` в `.gitignore` (проверить git ls-files | grep "\.env$" — должен быть пуст)
- [ ] `.env.example` в репозитории (с placeholder-значениями)
- [ ] `JWT_SECRET` читается через `os.environ["JWT_SECRET"]` (KeyError при отсутствии = хорошо)
- [ ] Нет `hardcoded` паролей в коде: `grep -r "password\|secret\|jwt" --include="*.py" --include="*.ts" --include="*.js" . | grep -v ".env" | grep -v "os.environ"`

### 5.3 One-command startup — Supplement §7.3

Тест: на чистой машине (только Docker установлен):
```bash
git clone <repo>
cd <repo>
cp .env.example .env
docker compose up --build -d
```

После этого должны быть доступны:
- [ ] http://localhost:3000 → дашборд загружается
- [ ] http://localhost:8080/api/docs → Swagger UI
- [ ] http://localhost:8080/api/v2/health → `{"status": "ok"}`
- [ ] ws://localhost:8765/ws/telemetry → WS соединение устанавливается

### 5.4 init.sql для TimescaleDB — Supplement §7.1

```sql
-- Проверь наличие:
CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS telemetry (
    id BIGSERIAL,
    source_id TEXT NOT NULL,
    ts TIMESTAMPTZ NOT NULL,
    payload JSONB NOT NULL
);

SELECT create_hypertable('telemetry', 'ts', if_not_exists => TRUE);

-- Retention policy (72 часа):
SELECT add_retention_policy('telemetry', INTERVAL '72 hours', if_not_exists => TRUE);
```

---

## РАЗДЕЛ 6 — ИНТЕГРАЦИОННЫЕ ПРОВЕРКИ (сквозные)

Это самые важные тесты — они имитируют что произойдёт на демо.

### 6.1 Сценарий: Нормальная работа (Grade A)

**Шаги:**
1. `docker compose up`
2. Симулятор запущен в режиме `normal`
3. Открыть http://localhost:3000

**Ожидается:**
- [ ] Дашборд загружается без ошибок в консоли
- [ ] HI виджет показывает 85–100, Grade A или B
- [ ] Фон виджета: `#1A3D2B` (Grade A) или `#1A3020` (Grade B)
- [ ] Графики обновляются каждые ~250ms (батч-окно)
- [ ] В консоли браузера: нет `undefined`, нет `NaN`, нет uncaught errors
- [ ] Строка соединения: `"● Онлайн"` зелёным

### 6.2 Сценарий: Kill Switch (самый важный на демо)

**Шаги:**
1. Запустить симулятор `--mode brake_fail`
2. Подождать 30 секунд

**Ожидается:**
- [ ] HI мгновенно (в пределах одного батч-цикла = 250ms) падает до 0
- [ ] Grade становится `E`
- [ ] Фон виджета: `#2D0000` мигает
- [ ] Появляется баннер: `"ДВИЖЕНИЕ ЗАПРЕЩЕНО"` (полная ширина экрана)
- [ ] Первый алерт: `"Тормозная система неисправна. СТОП. Не начинать движение."`
- [ ] `kill_switch_active: true` в WS-пакете (проверить через DevTools Network)
- [ ] Top-5 факторов: Тормоза на первом месте с loss ≈ 0.400

### 6.3 Сценарий: Highload Spike ×10

**Шаги:**
1. Нормальный режим работает
2. `docker compose exec simulator python send_burst.py --multiplier 10 --duration 30`

**Ожидается:**
- [ ] UI НЕ зависает (нет frozen tab в браузере)
- [ ] Задержка отображения: < 500ms (проверить в DevTools Performance)
- [ ] Dropped frames: 0 (DevTools Rendering → Frame Rendering Stats)
- [ ] `GET /api/v2/health` → `ws_clients` и `queue_size` стабильны
- [ ] После 30 сек: spike заканчивается, UI плавно возвращается к normal

### 6.4 Сценарий: Обрыв соединения (судьи обязательно проверят)

**Шаги:**
1. Дашборд работает в normal режиме
2. `docker compose stop broker`
3. Подождать 15 секунд
4. `docker compose start broker`

**Ожидается:**
- [ ] Через ~10 сек (heartbeat timeout): индикатор меняется на `"⟳ Переподключение..."`
- [ ] Все числа покрываются `[УСТАРЕЛО]` + `opacity: 0.5`
- [ ] HI виджет показывает последнее значение + янтарная рамка
- [ ] Первый retry: через ~500ms (baseDelay)
- [ ] При restore broker: автоматическое переподключение
- [ ] После reconnect: `"● Онлайн"`, данные обновляются, `[УСТАРЕЛО]` исчезает
- [ ] `attempt` сбрасывается в 0

### 6.5 Сценарий: Тренд-детектор (проактивный алерт)

**Шаги:**
1. Симулятор генерирует медленный рост T° охл. (+1.2°C/мин)
2. Начальное значение: 82°C, порог Warning: 92°C
3. Ожидать ~6–7 минут

**Ожидается на 5-й минуте (T_current ≈ 88°C):**
- [ ] `slope_per_min ≈ 1.2` в WS-пакете
- [ ] `predicted_5min ≈ 88 + 1.2×5 = 94` > 92 (Warning)
- [ ] Применяется штраф `penalty = 0.04`
- [ ] Появляется алерт: `"Температура растёт. Следующая остановка обязательна для осмотра."`
- [ ] HI ≈ HI_raw − 0.04
- [ ] `ttw_min ≈ (92−88)/1.2 ≈ 3.3` в WS-пакете

**На 8-й минуте (T_current ≈ 92°C, уже в Warning):**
- [ ] TTW = null (уже в Warning зоне)
- [ ] Score параметра охлаждения снижается (s < 1.0)
- [ ] Cooling subsystem score: H_cool < 1.0

### 6.6 Сценарий: Горячее изменение порогов

**Шаги:**
1. Нормальный режим, Grade A
2. `PATCH /api/v2/thresholds` с `{ "te33a": { "coolant_temp": { "warning_min_c": 200 } } }`
   (устанавливаем нереально высокий порог Warning)
3. Дождаться применения (≤1 сек)
4. Проверить что алерты по T° охл. исчезли

**Ожидается:**
- [ ] `PATCH` возвращает 200 с обновлённым конфигом
- [ ] Через ≤1 сек: HI пересчитывается с новыми порогами
- [ ] `thresholds.json` на диске обновлён
- [ ] Брокер логирует: `"Thresholds hot-reloaded: v..."`

### 6.7 Сценарий: Replay

**Шаги:**
1. Дашборд работает 5 минут
2. Нажать кнопку `"–15 мин"` / скрубить timeline назад
3. Нажать ► Play

**Ожидается:**
- [ ] Графики показывают исторические данные (не текущие)
- [ ] HI виджет показывает исторический HI
- [ ] Соединение с WS остаётся активным (ring buffer продолжает наполняться)
- [ ] При достижении текущего момента: автовозврат в live режим
- [ ] Кнопка ⚑ сохраняет тег, тег виден на timeline

### 6.8 Сценарий: Экспорт

**Шаги:**
1. Работа в normal 2 минуты
2. Нажать кнопку экспорта
3. Выбрать CSV, временной период последние 5 минут

**Ожидается:**
- [ ] Браузер скачивает файл `telemetry_KZ8A-0047_*.csv`
- [ ] CSV содержит заголовок согласно Supplement §4.3
- [ ] Данные не пустые (N строк соответствует запрошенному периоду)
- [ ] PDF (если реализован): содержит HI grade, subsystem bars, алерты за период

---

## РАЗДЕЛ 7 — ФИНАЛЬНЫЙ ЧЕКЛИСТ ПЕРЕД ДЕМО

После прохождения всех проверок выше, убедись в следующем:

### 7.1 README.md

- [ ] Секция `Quick Start` — ровно 3 команды: clone, cp .env.example, docker compose up
- [ ] Скриншот дашборда актуальный (Grade A, нормальный режим)
- [ ] Ссылка на `/api/docs` упомянута
- [ ] Архитектурная диаграмма (ASCII или PNG)
- [ ] Краткая формула HI: `HI = 0.40×H_brake + 0.30×H_trac + 0.18×H_cool + 0.12×H_elec`

### 7.2 Git hygiene

- [ ] `.gitignore` содержит: `.env`, `node_modules/`, `__pycache__/`, `*.pyc`, `dist/`, `pgdata/`
- [ ] Нет `console.log("debug")` / `print("test")` в production-коде
- [ ] Нет закомментированных блоков кода длиной > 10 строк
- [ ] Все `.env` файлы исключены: `git ls-files | grep "\.env$"` → пусто
- [ ] Финальный коммит: `feat: production-ready demo build`

### 7.3 Демо-видео (3 обязательные сцены)

**Сцена 1 — Normal:** Дашборд живёт, Grade A, графики обновляются, карта работает

**Сцена 2 — Spike ×10:** Запуск burst режима, UI не зависает (показать DevTools Performance)

**Сцена 3 — Brake Fail:** `--mode brake_fail` → Grade E → "ДВИЖЕНИЕ ЗАПРЕЩЕНО" → алерт на русском → Top-5 факторов

### 7.4 Defense Cheat Sheet — Вопросы жюри

Каждый член команды должен ответить в ≤ 15 секунд:

| Вопрос | Ответ |
|--------|-------|
| Почему WebSocket, не REST polling? | Polling генерирует 300–800 байт HTTP-заголовков на каждый запрос vs 2-байтный WS-фрейм. При 10 локомотивах WS экономит 98% трафика. |
| Почему 155°C критично для статора? | IEC 60034-1, изоляция класса F. При 155°C B₁₀-ресурс изоляции снижается вдвое (кинетика Аррениуса). |
| Почему тормоза обнуляют HI мгновенно? | ПТЭ РФ ст. 236, ГОСТ 31652-2012: любая неисправность тормозной системы — абсолютный запрет на движение. HI не может быть «частично хорошим» без тормозов. |
| Можно поменять порог без рестарта? | Да — PATCH /api/v2/thresholds → thresholds.json → file-watcher → применяется за ≤1 сек. |
| Что видит машинист, что — ИТ-инженер? | Машинист: одно большое число, цвет, одна русская фраза с действием. ИТ-инженер: полный DTC-лог, тренды, subsystem scores, raw telemetry. |
| Как обрабатывается обрыв связи? | Exponential backoff: 500ms → 1s → 2s → ... → 30s (cap), ±30% jitter. 20 попыток (~5 мин). UI показывает [УСТАРЕЛО] и время последнего обновления. |
| Покажи последние 10 минут? | Ring buffer 900 фреймов = 15 мин при 1 Hz. Клик на timeline → режим Replay с управлением воспроизведением. |
| Почему штраф тренда не суммируется? | if-else с немедленным return. Anti-accumulation rule из Whitepaper §3.5. Максимальный штраф = 0.12 (Critical trajectory), нижние условия недостижимы при выполнении верхних. |

---

## ИТОГ АУДИТА

По завершении проверки всех разделов выведи итоговый отчёт в формате:

```
═══════════════════════════════════════════════
РЕЗУЛЬТАТЫ АУДИТА — Digital Twin Locomotive
═══════════════════════════════════════════════

КРИТИЧЕСКИЕ БАГИ (блокируют демо):         X
ЛОГИЧЕСКИЕ ОШИБКИ (влияют на оценку):     X
ОТСУТСТВУЮЩИЕ ФИЧИ (из ТЗ):              X
ПРЕДУПРЕЖДЕНИЯ (не блокируют, но риск):   X
ПРОШЛИ ПРОВЕРКУ:                          X/Y

НАИБОЛЕЕ ОПАСНЫЕ ПРОБЛЕМЫ ДЛЯ ДЕМО:
  1. [описание]
  2. [описание]
  3. [описание]

ОЦЕНОЧНЫЙ РИСК ПО КРИТЕРИЯМ:
  Real-time Engine (35%):  ██████████ N/35
  Frontend & UX (30%):     ██████████ N/30
  Backend & Arch (25%):    ██████████ N/25
  Engineering Culture(10%):██████████ N/10
═══════════════════════════════════════════════
```

---

*Master Debug Prompt v1.0*  
*Основан на: Engineering Whitepaper v2.0 + Supplement A*  
*Покрывает: Hackathon scoring rubric (tech.pdf) + Driver-first UX directive (health.pdf)*
