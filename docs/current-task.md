# Текущее ТЗ

## Цель
Убрать «навязанный» таймер в тренажёре и сделать ограничения по времени полностью ручными (настраивает учитель). При этом сохранить корректное поведение дедлайна/длительности там, где они действительно заданы.

## Область
- Страница назначения/прохождения: `dashboard/assignments/[id]` (тренажёр/проверочная).
- Форма создания/редактирования назначения (`AssignmentModal`).
- Станция КЕГЭ (`/exam/[assignmentId]`, simulation) — только в части правила «нет дефолта по времени».
- Backend: авто-завершение просроченных попыток и проверка старта/продолжения попытки.

## Роли
- **Ученик** — проходит назначение (тренажёр/проверочная/станция).
- **Учитель/админ** — настраивает назначение (сроки, длительность, режим).

## Бизнес-правила

1. **По умолчанию ограничений по времени нет (все режимы, включая станцию КЕГЭ).**
   - Если учитель не задал «Крайний срок» и/или «Длительность» — таймера нет, авто-завершения по времени нет.
   - Дефолтная длительность по предмету (235/180/210 мин) больше не применяется нигде. Таймер/ограничение появляется только из явно заданных полей назначения (`deadline`, `duration_minutes`).

2. **Настройка времени доступна везде, но необязательна.**
   - В форме назначения поля «Крайний срок» и «Длительность (минут)» доступны для всех режимов (в т.ч. тренажёр), оба необязательны.
   - Подсказка у длительности меняется: без дефолта по предмету (например, «Пусто — без ограничения по времени. Если указано, отсчёт от начала попытки, но не позже крайнего срока»).

3. **Тренажёр: нет таймера обратного отсчёта в UI.**
   - В тренажёре не показывается бейдж/текст обратного отсчёта вида «До окончания: …» / «Время истекло».
   - Не показывается предупреждение «До окончания варианта … Введённые ответы отправятся автоматически».
   - Не показывается строка обратного отсчёта на карточке назначения для тренажёра.
   - Статичную информацию «Длительность: N мин» (если задана) можно показывать нейтрально; формулировку «Длительность экзамена» для тренажёра не использовать.

4. **Тренажёр + наступил крайний срок / истекла длительность (заданные учителем).**
   - Уже начатую **незавершённую** попытку тренажёра не авто-завершать (ни фронтом, ни серверным монитором/авто-финализацией) — ученик может продолжать и отправить её, даже если срок истёк, пока попытка не завершена.
   - Новую попытку тренажёра после наступления **крайнего срока** начать нельзя.
   - Страница назначения после крайнего срока: если есть незавершённая попытка — кнопка «Продолжить» доступна; если незавершённой нет — показывается «Срок истёк, начать нельзя».
   - Длительность в тренажёре тоже не принудительно закрывает открытую попытку. Длительность — пер-попытки; ограничение новых стартов по длительности отдельно не вводится, кроме общего дедлайна/лимита попыток.

5. **Проверочная и станция КЕГЭ при истечении заданного срока/длительности.**
   - Поведение сохраняется: при истечении дедлайна/длительности попытка авто-завершается, отправляются все сохранённые ответы, доступ к прохождению закрывается.
   - Таймер обратного отсчёта в этих режимах показывается **только если** учитель задал длительность/крайний срок (т.к. дефолта больше нет).

## Граничные случаи
- У тренажёра задан крайний срок, ученик открыл попытку до дедлайна, дедлайн прошёл, ученик закрыл вкладку и вернулся позже — незавершённая попытка доступна для продолжения/отправки (новую начать нельзя).
- У тренажёра не задано ни срока, ни длительности — никакого таймера и никакого авто-завершения.
- У проверочной/станции не задано ни срока, ни длительности — никакого таймера и никакого авто-завершения (раньше был дефолт предмета — теперь нет).
- Учитель может задать только дедлайн, только длительность, или оба (длительность от начала попытки, но не позже дедлайна) — существующая семантика `min(deadline, started_at+duration)` сохраняется.
- Станция КЕГЭ без заданного времени: таймер не тикает/не показывается как обратный отсчёт (экран остаётся рабочим).

## Вне объёма
- Изменение логики лимита попыток (`max_attempts`), `start_time`, soft-deadline.
- Изменение режима simulation/exam кроме правил времени/таймера.
- Редизайн станции КЕГЭ.

## Критерии готовности
- В тренажёре нигде нет текста/бейджа «До окончания n ч x мин» и нет авто-сдачи по таймеру.
- При отсутствии заданных срока/длительности ни в одном режиме не появляется дефолтный таймер.
- Учитель может задать длительность и крайний срок для тренажёра в форме назначения.
- Тренажёр с дедлайном: открытую попытку не закрывает по дедлайну; новую после дедлайна не даёт начать; незавершённую после дедлайна можно продолжить.
- Проверочная/станция с заданным сроком: по истечении авто-сдача сохранённых ответов и закрытие доступа.
- Существующие тесты, не связанные с изменённой логикой, не ломаются.

## ?????? (???????????): ????? ???????? ?????????? ? ??????????

???????????? ??????????: ???? ?????. ????????.

## ???????
?? ??????? ????????; ????????? ???????????? ??????????? ????????. ??????/??????/?????????/?????? (`TutorPayment/TutorPackage/TutorSettings`, ?????? ???????) ???????? ? ???????? ??? ????.

## ???????
1. **?????? ???????? ??????? = ????????? (??????? A).** `CalendarEvent` (+ ?????????/override) ? ???????? ??????. ??????? ????????? ???????? ?????????? ??????????? ??????? (??? ???????/????? ??????? ??????????? ??????? ???? ?????????) ? ????????? ? ????????? ? ?????????. ????????/?????????????? ??????? ???????? ? ? ?????????, ? ?? ???????? ? ???? ? ?? ?? ??????. `TutorLesson`/`TutorAttendance` ??? ????????? ???????? ????????? ?? ?????????????.
2. **???? ???????? ??????????? ? ??????????? ???????/?????????.** ???????? `lesson_type` (`?????????????/???????????????`), `lesson_status` (`?????????????/?????????/????????/??????_???????_??????`), ???????????? (???) ??? ????????/???????. ???????? ???????? ??? ??????: ?????? `?????????????` + ?????? ?? ?????????????? ?????? (?? ????????? `?????????`, `??????_???????_??????`); ????????? ????????? 1 ? ?????????? ???????, ?????????????? ? ? ???????????????.
3. **?????? ????? ???????????? (????????? ? ????????).** ???? ?????, ??? ???? ??????: `?? ???????` (??????), `present` (???), `absent` (?? ???), `late` (???????), `excused` (???????????/????. ???????), `sick` (??????). `grade` ???????????. ??????? `present/absent/late/excused` ??????? ??????????; ???????? ??????????? ? ?????? ?????. ???????? ?? ?????????: ????????? `present`, `late`, `absent`; ?? ????????? `excused`, `sick`, `?? ???????`, ?????????? (? ?????? ?????? ????????/???????). ?????? ???????? ? ??????? ???????????? ? ?????? ???? (??? ????).
4. **?????? ???????? ?? = `CalendarHomework` (??????? A).** ????????? ?????? ????????: ?????? `??????/?????/?????????`, ???????????? ?????, rich-text ???????????, ???????? (???????????? ?????-?????????, 20 ??/????), ???????, ???????? ? ?????????? (?????? ?? ????). `variant_id` ? ?? ????????? ??? ?????????????, ? UI ???????? ?? ??????????. ?? ????? ?????????/????????????? ? ? ?????????, ? ? ???????? ? ???? ? ?? ?? ?????? (???????? ? ????????? ???????/????). `TutorHomework` ??? ????????? ???????? ????????? ?? ?????????????.
5. **???????? ??? ?????? ??????.** ???????????? ?????? `TutorLesson`/`TutorAttendance`/`TutorHomework` (???? ????) ??????????? ? ??????????? ????????; ??????????? tutor-??????? ???????/??/???????????? ????? ???????? ?????????. ????? ? **???????? ???????** ??????????? (?????? ?????? ?? ?? ??????????? ?????????/????????????/??????/??).
6. **?????? ???????.** ??????????? ????????? ?????? ??????? ??????? (`students/[id].vue`, student reports/journal API, ??????/????????????/??) ? ?? ??? ??????? ?? ??????????? ????????.

## ???????????
- ?? ?????? ??????/??????/?????????/??????.
- ?? ?????? ???????????? ????????? (???????, recurrence/overrides, homework, lesson records, journal).
- ?? ??????? ????????.
- ?????/???????????? ??????? ???????????? ? ?????????; ??/??????? ???????? ?? ???????? ? ?? ?????????.

## Технический план (дельта: календарь + кабинет репетитора)

### 0. База и ограничения

- Фактический head Alembic (по графу `migrations/versions`): `a7b8c9d0e1f2_tutor_cabinet_mvp.py` (down_revision `9bac2094b9c7`). Новая миграция должна быть линейной: `down_revision = "a7b8c9d0e1f2"`. Существующая цепочка main-доков в `AGENTS.md`/`data-model.md` отстаёт от фактического дерева миграций — в плане фиксируем реальный head, а не текст из docs.
- Принцип дельты (согласован): **не плодить сущности**. Источник истины для занятий/посещаемости/ДЗ кабинета = календарь (`calendar_events` + `calendar_event_overrides` + `calendar_homework` + `calendar_lesson_records`). Финансовый учёт (`tutor_payments`, `tutor_packages`, `tutor_settings`) остаётся отдельным и не меняется.
- Совместимость с уже выпущенным `v0.30.0` (tutor cabinet): существующие API `/api/v1/tutor/*` сохраняют контракты; таблицы tutor-lesson/homework/attendance после переноса данных удаляются одной миграцией вместе с переносом FK media (см. раздел 3) — это безопасно при транзакционной миграции и отсутствии данных/при полном переносе. Выбранный безопасный вариант: **перенести данные, переключить FK, удалить legacy-таблицы** (а не оставлять пустыми), чтобы не было двух источников истины.

### 1. Целевая модель данных (единая)

#### 1.1. `calendar_events` (master занятия/серии)

Добавить поля (nullable, чтобы не ломать существующие не-учебные события):

| Поле | Тип | Ограничение/дефолт | Назначение |
|---|---|---|---|
| `lesson_type` | `String(24)` | `NULL`, CHECK `IN ('репетиторское','нерепетиторское')` | Тип занятия для баланса. Только для учебных занятий; для прочих событий `NULL`. |
| `lesson_status` | `String(32)` | `NULL`, CHECK `IN ('запланировано','проведено','отменено','неявка_поздняя_отмена')` | Статус по умолчанию для события/серии. |
| `duration_minutes` | `Integer` | `NULL`, CHECK `> 0` | Длительность занятия (мин). |

Правила:
- Для `event_type = 'Занятие'` (и для tutor-мигрированных записей) API при создании/обновлении принимает поля; по умолчанию `lesson_type='репетиторское'`, `lesson_status='запланировано'`, `duration_minutes` — из payload (опционально).
- Для не-учебных типов (`Проверочная`, `Другое`, назначения и т.п.) поля остаются `NULL` и UI их не требует.
- Индекс для баланса: `ix_calendar_events_teacher_lesson` (`created_by`, `event_type`, `lesson_type`, `starts_at`) — не уникальный.

#### 1.2. `calendar_event_overrides` (per-occurrence)

Добавить override-поля (тот же набор, nullable), чтобы статус/тип/длительность были override-aware для recurring occurrences:

| Поле | Тип | Назначение |
|---|---|---|
| `lesson_type` | `String(24)` | Переопределение типа для конкретного вхождения. |
| `lesson_status` | `String(32)` | Переопределение статуса для конкретного вхождения. |
| `duration_minutes` | `Integer` | Переопределение длительности. |

Эффективное значение вхождения: `override.lesson_* ?? event.lesson_*`. `is_cancelled=true` остаётся отдельным признаком отмены вхождения (совместимость с текущим календарём); при `is_cancelled=true` вхождение не считается в баланс и не показывается как активное занятие. (Явно выбранный безопасный вариант: **не заменять** `is_cancelled` на статус, а оставить оба; статус `отменено` допустим для non-recurring/base событий и для явной отметки, но источник «вхождение скрыто из серии» остаётся `is_cancelled`.)

#### 1.3. `calendar_lesson_records` (посещаемость/оценка, per-student per-occurrence)

Расширить существующую таблицу (уже используется журналом):

| Изменение | Детали |
|---|---|
| `attendance` CHECK | расширить до `IN ('present','absent','late','excused','sick','not_marked')`. Значения `present/absent/late/excused` сохраняются без изменения. |
| `attendance` default | заменить `server_default='present'` на `'not_marked'` **только для новых записей** (через ALTER DEFAULT); существующие данные не переписывать. Семантика: «не отмечен» = явная пустая отметка. |
| `comment` | `Text NULL` (новое поле) — комментарий преподавателя к посещаемости/занятию ученика (в tutor было `TutorAttendance.comment`). |
| `source_tutor_attendance_id` | `UUID NULL` временно не нужно; перенос делается в миграции SQL-скриптом. |

Совместимость журнала: журнал и публичный отчёт продолжают читать `calendar_lesson_records`; существующие значения `present/absent/late/excused` валидны. Новые значения `sick`/`not_marked` должны корректно отображаться (см. Frontend).

#### 1.4. `calendar_homework` (ДЗ к вхождению)

Расширить текущую модель (сейчас: assignment/variant/title/comment/sort_order):

| Поле | Тип | Назначение |
|---|---|---|
| `teacher_id` | `UUID FK users.id NULL` (backfill NOT NULL после переноса, затем можно оставить NOT NULL с default-логикой в коде) | Владелец ДЗ (для кабинета/фильтров). Берётся из `calendar_events.created_by`. |
| `lesson_id`-связь | не добавлять отдельный lesson FK; связь уже есть через `(event_id, occurrence_start)` | Не плодим сущности. |
| `status` | `String(16)` | `задано/сдано/проверено`, default `задано`, CHECK как в tutor. |
| `due_at` | `DateTime NULL` | Срок сдачи (было в tutor). |
| `text` | `Text NULL` | Текст ДЗ (в tutor был обязательным `text`; в календаре был `title/comment`). |

Правила маппинга полей (без потери): `TutorHomework.text` → `calendar_homework.text` (и дублировать в `title`, если `title` пуст, усечённо до 200 символов — для текущего календарного UI); `comment` → `comment`; `status/due_at/assignment_id` → одноимённо; `event_id/occurrence_start` → из связанного занятия (см. миграцию). Текущее поле `variant_id` остаётся (календарная фича) — совместимо.

#### 1.5. Таблицы, которые НЕ меняем

- `tutor_settings`, `tutor_packages`, `tutor_payments` — без изменений схемы/контрактов.
- `assignments`, `test_attempts`, grading, notifications — без изменений.

### 2. Маппинг статусов и совместимость

#### 2.1. Посещаемость (TutorAttendance.attendance → CalendarLessonRecord.attendance)

| Tutor (старое) | Calendar/Journal (новое каноническое) | Показ в журнале |
|---|---|---|
| `был` | `present` | Был |
| `не был` | `absent` | Не был |
| `предупредил_уважительная_причина` | `excused` | Уважительная причина |
| `болеет` | `sick` | Болеет (новое) |
| `не отмечен` | `not_marked` | Не отмечен (новое, нейтральное) |

Обратный маппинг для tutor-API ответа (переходный период совместимости): `present->был`, `absent->не был`, `excused->предупредил_уважительная_причина`, `sick->болеет`, `not_marked->не отмечен`, `late->предупредил_уважительная_причина`? (опасно терять смысл) — лучше **не маппить обратно в старые строки**, а вернуть канонические значения из tutor-API/нового calendar API и обновить фронт; см. 4.2. Явно выбранный вариант: **каноническое хранение = английские коды** (`present/absent/late/excused/sick/not_marked`) как уже принято в `calendar_lesson_records`; tutor API после миграции читает/пишет те же коды (контракт расширяется, старые значения остаются валидными). Это минимально ломает журнал.

#### 2.2. Статус занятия (TutorLesson.status → CalendarEvent/Override.lesson_status)

| Tutor | Calendar |
|---|---|
| `запланировано` | `запланировано` |
| `проведено` | `проведено` |
| `отменено` | `отменено` (и для recurring-вхождения также `is_cancelled=true` при переносе одиночного/материализованного случая; для base-события — статус) |
| `неявка_поздняя_отмена` | `неявка_поздняя_отмена` |

`lesson_type`: `репетиторское`/`нерепетиторское` — без изменения.

#### 2.3. Статус ДЗ

`задано/сдано/проверено` — идентично (совпадает в обеих моделях).

#### 2.4. Журнал (критичная совместимость)

- `app/api/student_reports.py` сейчас валидирует `attendance` regex `present|absent|late|excused` и пишет в `CalendarLessonRecord`. Нужно расширить regex/enum на `sick|not_marked`.
- `frontend/app/pages/dashboard/students/[id].vue` имеет локальные `attendanceLabel/attendanceColor` только на 4 значения и тип `attendance as 'present'|'absent'|'late'|'excused'`. Нужно расширить (см. раздел 5).
- `frontend/app/types/api.ts` (`StudentJournalAttendance.attendance`, `GroupJournalRecord.attendance`) расширить union.
- Публичный отчёт/снимки: payload хранит уже сохранённые значения как есть; старые снимки остаются читаемыми. Новые значения просто начинают встречаться.

### 3. Миграция Alembic (линейная)

Имя: `migrations/versions/<new>_calendar_tutor_unification.py`  
`revision = <new>` (hex/id по проектному стилю), `down_revision = "a7b8c9d0e1f2"`.

Шаги `upgrade()` (в одном migration-скрипте, autocommit-операции Alembic как обычно; данные — через `op.execute`):

1. **Расширить `calendar_events`**: добавить `lesson_type VARCHAR(24) NULL`, `lesson_status VARCHAR(32) NULL`, `duration_minutes INTEGER NULL` + CHECK-ограничения (`ck_calendar_events_lesson_type`, `ck_calendar_events_lesson_status`, `ck_calendar_events_duration_positive`). Добавить индекс `ix_calendar_events_teacher_lesson`.
2. **Расширить `calendar_event_overrides`**: добавить те же 3 поля + CHECK `lesson_type/status/duration_minutes` (те же домены).
3. **Расширить `calendar_lesson_records`**:
   - `op.execute` снять/заменить CHECK `ck_calendar_lesson_record_attendance` на новый со значениями `('present','absent','late','excused','sick','not_marked')`.
   - добавить колонку `comment TEXT NULL`.
   - изменить server default `attendance` на `'not_marked'` (для новых строк).
4. **Расширить `calendar_homework`**: добавить `teacher_id UUID NULL FK users.id ON DELETE SET NULL`, `text TEXT NULL`, `due_at TIMESTAMP NULL`, `status VARCHAR(16) NOT NULL DEFAULT 'задано'` + CHECK `ck_calendar_homework_status IN ('задано','сдано','проверено')`; индекс `ix_calendar_homework_teacher_due_at`.
5. **Перенос `tutor_lessons` → `calendar_events`** (если таблица существует и есть данные):
   - Для каждой строки `tutor_lessons` создать `calendar_events` строку:
     - `created_by = teacher_id`
     - `group_id/student_id` = как есть
     - `title = COALESCE(topic, 'Занятие')`
     - `event_type = 'Занятие'`
     - `starts_at = starts_at`
     - `ends_at = starts_at + (duration_minutes * interval '1 minute')` (если duration_minutes есть)
     - `lesson_type = lesson_type`, `lesson_status = status`, `duration_minutes = duration_minutes`
     - `comment = comment`, `color = 'blue'`, recurrence поля = NULL
   - Сохранить маппинг `tutor_lesson_id -> calendar_event_id` во временной таблице `tmp_tutor_lesson_map(tutor_lesson_id uuid pk, calendar_event_id int)` (или через `RETURNING` в DO-блоке/plpgsql). Использовать SQL-функцию/DO блок для переносимости.
6. **Перенос `tutor_attendance` → `calendar_lesson_records`**:
   - Вставлять по `lesson_id` через `tmp_tutor_lesson_map`, `occurrence_start = calendar_events.starts_at` перенесённого события, `student_id = tutor_attendance.student_id`.
   - Маппинг attendance: `был->present`, `не был->absent`, `предупредил_уважительная_причина->excused`, `болеет->sick`, `не отмечен->not_marked` (через CASE).
   - `teacher_id` = из tutor_attendance.teacher_id.
   - `comment` = tutor_attendance.comment.
   - Конфликты по UNIQUE `(calendar_event_id, occurrence_start, student_id)` разрешать через `ON CONFLICT DO UPDATE` (безопасно при повторном запуске/грязных данных).
7. **Перенос `tutor_homework` → `calendar_homework`**:
   - Если `lesson_id` есть и есть маппинг — брать `event_id/occurrence_start` из перенесённого календарного события.
   - Если `lesson_id` NULL (ДЗ без занятия) — создать служебное календарное событие-контейнер на дату `COALESCE(due_at, created_at, now())` с `event_type='Занятие'`, `title='Домашнее задание'`, `lesson_type='нерепетиторское'`/`NULL` (без влияния на баланс), `lesson_status='проведено'`, `group_id/student_id` из ДЗ; затем привязать homework к его `(event_id, occurrence_start)`. (Явно выбранный безопасный вариант вместо создания новой сущности «ДЗ без события».)
   - Поля: `teacher_id`, `assignment_id`, `title = left(text,200)`, `text = text`, `comment`, `due_at`, `status`, `sort_order=0`.
   - Сохранить маппинг `tutor_homework_id -> calendar_homework_id` во временной таблице.
8. **Перенести вложения медиа**: `UPDATE media_assets SET scope='calendar_homework', ...` — но `scope` сейчас ограничен логикой приложения (`content/answer/tutor_homework`); безопаснее: добавить новое допустимое значение `calendar_homework` в коде и в миграции обновить строки: `UPDATE media_assets SET tutor_homework_id = NULL, ...` нельзя терять связь. Поэтому:
   - добавить колонку `media_assets.calendar_homework_id UUID NULL FK calendar_homework.id ON DELETE SET NULL` + индекс;
   - `UPDATE media_assets m SET calendar_homework_id = map.calendar_homework_id FROM tmp_tutor_homework_map map WHERE m.tutor_homework_id = map.tutor_homework_id`;
   - после проверки — удалить FK/колонку `tutor_homework_id` (или оставить nullable без использования; предпочтительно удалить вместе с таблицей tutor_homework для чистоты). Выбранный вариант: **перенести ссылку на `calendar_homework_id`, затем drop `tutor_homework_id`**.
9. **Удалить legacy-таблицы** (порядок FK): `tutor_attendance`, `tutor_homework`, `tutor_lessons`. `tutor_payments/packages/settings` НЕ трогать.
10. **Очистка**: drop temp tables.

`downgrade()`:
- воссоздать tutor_lessons/tutor_attendance/tutor_homework и колонку `media_assets.tutor_homework_id`; попытаться обратный перенос данных из calendar (best-effort). Пометить в комментарии миграции, что downgrade после удаления legacy-таблиц возможен только до потери необратимых маппингов (если есть ручные правки после миграции) — но структуру восстановить можно. Минимально безопасный downgrade: восстановить схему таблиц и FK, перенести обратно записи, у которых есть однозначное происхождение (по маппингу не сохраним — значит downgrade делает структуру + перенос только для данных, которые ещё можно вывести: calendar events с lesson_* не из серии и без сложных override). **Риск принять явно**: downgrade данных после унификации неполный; для продакшена опираться на backup.

Проверки миграции:
- `alembic upgrade head` на пустой БД и на БД с tutor-данными.
- идемпотентность логики по данным (ON CONFLICT / отсутствие дублей).
- `alembic heads` даёт один head.

### 4. Backend

#### 4.1. Схемы/модели

- `app/models/models.py`: добавить поля в `CalendarEvent`, `CalendarEventOverride`, `CalendarLessonRecord` (comment), `CalendarHomework` (teacher_id/text/due_at/status); добавить `MediaAsset.calendar_homework_id`; удалить ORM-классы `TutorLesson/TutorAttendance/TutorHomework` после миграции (или оставить неиспользуемыми нельзя из-за «не плодить сущности» — удалить). Обновить relationships.
- `app/schemas/tutor.py`: оставить `TutorPayment/Package/Settings/Balance` без изменений. Для lessons/attendance/homework либо:
  - (A) переопределить схемы на calendar-backed DTO с совместимыми полями, либо
  - (B) убрать/заменить lesson/attendance/homework схемы на новые.
  Выбранный вариант: **сохранить tutor-API response shape максимально совместимым** (поля `id, student_id, starts_at, duration_minutes, lesson_type, status, topic, comment, balance_*`), но источник — calendar. Это минимизирует риск фронта.

#### 4.2. API `/api/v1/tutor/*`

Оставить рабочими:
- `GET/PATCH /tutor/settings` — без изменений (`app/services/tutor_balance.get_tutor_settings`).
- `GET/POST/PATCH/DELETE /tutor/packages` — без изменений.
- `GET/POST/PATCH/DELETE /tutor/payments` — без изменений.
- `GET /tutor/balances/students/{id}`, `/groups/{id}`, `/overview` — работают, но считают от calendar (см. 4.3).

Изменить (calendar-backed):
- `GET/POST/PATCH/DELETE /tutor/lessons` → читать/писать `CalendarEvent` (+ при необходимости `CalendarEventOverride` для occurrence). 
  - `POST /tutor/lessons`: создаёт `CalendarEvent` с `event_type='Занятие'`, `lesson_type/status/duration_minutes`, `starts_at`, `ends_at=starts_at+duration`. Для группы — создаёт `CalendarLessonRecord` со `attendance='not_marked'` для текущих участников группы (аналог текущего поведения) **только для неповторяющегося базового вхождения**; для recurring — записи посещаемости создаются лениво при открытии/сохранении вхождения (без массовой материализации).
  - `GET /tutor/lessons`: возвращает развернутые вхождения (occurrences) календарных занятий с `event_type='Занятие'` и заданным `lesson_type IS NOT NULL` (или все Занятия). Фильтры `date_from/date_to/student_id/group_id/status/lesson_type` применяются к effective values.
  - `PATCH /tutor/lessons/{id}`: для простого (неповторяющегося) события — правит event. Для вхождения recurring — требует `occurrence_start` (query/body; совместимость: если не передан, править серию/базу) и пишет `CalendarEventOverride` (status/type/duration/starts_at/comment/topic).
  - `DELETE`: аналогично — серия или конкретное вхождение (`scope/occurrence_start`).
- `GET/PUT /tutor/lessons/{id}/attendance` → `CalendarLessonRecord` для `(event_id, occurrence_start, student_id)`. Для group lesson occurrence: возвращает текущих участников группы + существующие записи; `not_marked` по умолчанию. PUT принимает канонические attendance-коды.
- `GET/POST/PATCH/DELETE /tutor/homework` → `CalendarHomework` (расширенный). Создание требует `event_id+occurrence_start` или target+due_at (для ДЗ без занятия создаёт контейнерное событие, как в миграции) — сохраняем совместимость с текущим tutor UI, где ДЗ может создаваться без lesson_id.
- `/tutor/homework/{id}/attachments...` → использовать `MediaAsset.calendar_homework_id` и scope `calendar_homework` (или переименованный scope). Проверка доступа — по владельцу calendar_homework/event.

Совместимость контрактов: существующие поля ответов (`lesson_type/status/attendance` и т.д.) сохранить. ID занятий меняет тип с UUID tutor_lesson на составной идентификатор? Это риск. Безопасный вариант: **tutor API принимает/возвращает строковый/составной ID вида `event:{event_id}:{occurrence_start_iso}`** для occurrence и поддерживает старые UUID в переходный период не требуется (данные перенесены). Но это ломает фронт. Альтернатива: для неповторяющихся событий использовать `event_id` (int) как id в DTO, а для recurring — отдельные occurrence endpoints. Учитывая текущий фронт хранит `id: string` (UUID), безопаснее: **вернуть `id` как строку `evt_{event_id}_{occurrence_ts}`**, обновить фронт типы/парсинг одновременно в том же релизе. Отметить как риск несовместимости ID.

#### 4.3. Баланс (`app/services/tutor_balance.py`)

Переписать расчёт на calendar:
- Вход: `teacher_id`, `student_id/group_id`, `as_of`.
- Платежи: без изменений (`tutor_payments`).
- Списание: считать вхождения `CalendarEvent` где:
  - `created_by == teacher_id`
  - цель совпадает (`student_id` или `group_id`)
  - `event_type == 'Занятие'`
  - effective `lesson_type == 'репетиторское'`
  - effective `lesson_status IN deducting_statuses` из `TutorSettings` (нормализовать через тот же список)
  - effective `starts_at <= as_of`
  - вхождение не отменено (`override.is_cancelled` != true)
- Реализация: для неповторяющихся событий — один SQL-запрос по `calendar_events` с LEFT JOIN `calendar_event_overrides` (на случай override). Для recurring — выбрать серии кандидаты (`recurrence_unit IS NOT NULL`) и развернуть вхождения до `as_of` в Python (переиспользовать логику `_occurrence_start/_occurrence_index` из `app/api/calendar.py` в общий helper, напр. `app/services/calendar_occurrences.py`), применяя overrides. Объём данных личного кабинета малый; лимит по времени/кол-ву итераций обязателен (guard на `recurrence_count`/`until` уже есть).
- Групповое занятие считается как 1 занятие (одно вхождение), не на каждого ученика.

#### 4.4. Calendar API (`app/api/calendar.py`)

- Расширить create/update schemas: `lesson_type`, `lesson_status`, `duration_minutes` (опционально).
- Валидация: если передан `lesson_status/lesson_type/duration_minutes`, разрешать только для `event_type='Занятие'` (или сохранять, но не требовать) — безопасно разрешить для Занятия; для других игнорировать/422.
- `occurrence` update (`scope=occurrence`) должен уметь менять `lesson_status/lesson_type/duration_minutes` (писать в override).
- `list_calendar()` возвращает effective lesson-поля в каждом item (для отображения в календаре и кабинете).
- При создании group lesson (event_type Занятие, group_id задан) — опционально автосоздавать `calendar_lesson_records` not_marked для текущих членов? Лучше лениво (при первом запросе attendance/journal) чтобы не плодить записи на будущие recurring вхождения.

#### 4.5. Student journal / reports (`app/api/student_reports.py`, `app/services/student_report.py`)

- Расширить accepted attendance: `present|absent|late|excused|sick|not_marked`.
- Сохранить 422 для grade вне шкалы.
- `build_journal()` / snapshot: без изменения структуры, но attendance может содержать новые значения.
- `_validate_sections`/payload без изменений.

#### 4.6. Доступ

- Использовать существующие `can_access_student/can_access_group/can_access_variant` и проверки владельца (`created_by` для calendar event, `teacher_id` для homework/payment/package).
- Tutor endpoints остаются под `require_role("teacher")`.

### 5. Frontend

#### 5.1. Типы и API

- `frontend/app/types/api.ts`: расширить `CalendarItem` полями `lesson_type?`, `lesson_status?`, `duration_minutes?` и effective-полями при необходимости; расширить `StudentJournalAttendance.attendance` и `GroupJournalRecord.attendance` union на `'sick' | 'not_marked'`; добавить типы calendar-backed tutor lesson/homework/attendance (или адаптировать существующие).
- `frontend/app/composables/useTutorApi.ts`: сохранить методы; адаптировать под новые ID/поля (occurrence-aware). Для attendance payload использовать канонические статусы.
- `frontend/app/composables/useCalendarApi.ts`: добавить lesson-поля в create/update.

#### 5.2. Кабинет репетитора (`dashboard/tutor.vue` + `components/tutor/*`)

- `TutorLessonsTab.vue`/`TutorLessonModal.vue`: работать с calendar lesson occurrences. Форма получает `lesson_type`, `lesson_status`, `duration_minutes`, `starts_at`, цель, topic/comment. Для recurring показывать scope (одно вхождение / серия) аналогично календарю.
- `TutorHomeworkTab.vue`/`TutorHomeworkModal.vue`: использовать расширенный `CalendarHomework` (text/status/due_at/assignment/event link). Создание из кабинета создаёт/привязывает к calendar occurrence (или контейнерному событию при отсутствии занятия).
- `TutorPaymentsTab/PackagesTab/SettingsTab/BalanceCard` — без логических изменений (только проверка типов).
- `tutor.vue`: загрузка баланса/overview через существующие endpoints.

#### 5.3. Календарь (`dashboard/calendar.vue`)

- Форма события: при `event_type='Занятие'` показывать блок tutor-полей (тип, статус, длительность). Для других типов — скрыть.
- В карточке события показывать статус/тип/длительность и посещаемость-сводку (если есть).
- Редактирование occurrence: разрешить менять lesson_status для одного вхождения (override).
- Домашнее задание: использовать расширенные поля (text/status/due_at) — UI минимум: статус и срок.

#### 5.4. Журнал ученика (`dashboard/students/[id].vue`)

- Расширить `attendanceLabel/attendanceColor/saveLesson` на `sick` и `not_marked`.
- Не ломать существующие 4 значения.
- Отображение оценок/шкалы без изменений.

#### 5.5. Навигация

- Не менять маршруты. `/dashboard/tutor` остаётся. Вкладки «Занятия/ДЗ» внутри кабинета остаются теми же.

### 6. Тесты и проверки

Backend (pytest, под PostgreSQL):
- Миграция: новый тест/расширение `tests/test_migrations.py` на один head и применение `upgrade head` на свежей БД.
- `tests/test_tutor_api.py` / `tests/test_tutor_balance.py`: адаптировать под calendar-backed источник (те же сценарии: CRUD, баланс, expired policy, group attendance, deducting statuses).
- Новый/обновлённый тест переноса данных (unit/integration на миграционную функцию или на SQL-фикстуру): tutor lesson+attendance+homework+media attachment → calendar entities.
- `tests/test_calendar_*` (если есть) / добавить: lesson-поля в event/override, effective status для occurrence.
- `tests/test_student_reports.py` / journal-related: attendance `sick` и `not_marked` принимаются; старые `present/absent/late/excused` работают.
- Проверка, что `/api/v1/tutor/payments/packages/settings/balances/overview` не регрессировали.

Frontend:
- `npm run lint`, `npx vue-tsc --noEmit`, `npm run test`, `npm run build`.
- Обновить/добавить vitest: `tutor` utils (label/color/mapping для новых статусов посещаемости), `useCalendarApi` payload, компоненты журнала (attendance options).

Ручная smoke-проверка:
- создать занятие в календаре → видно в кабинете; отметить статус/посещаемость → баланс пересчитан; создать ДЗ в кабинете → видно в календарном вхождении; журнал ученика показывает sick/not_marked.

### 7. Риски и безопасные решения

- **ID урока меняется (UUID tutor_lesson → calendar event/occurrence)**: фронт и API нужно обновить атомарно в одном релизе. Безопасный формат: строковый ID `evt_{event_id}_{occurrenceStartISO}`.
- **Recurring + баланс**: развертывание серий в Python — риск производительности при очень длинных сериях. Митигация: ограничить горизонтом `as_of`, уважать `recurrence_count/until`, pre-filter кандидатов SQL.
- **Downgrade миграции**: после удаления tutor-таблиц полный даунгрейд данных ненадёжен. Митигация: backup перед миграцией; downgrade восстанавливает схему, но не гарантирует 100% данных.
- **Двойной источник истины**: исключён удалением legacy tutor lesson/attendance/homework таблиц после переноса.
- **Журнал**: расширение CHECK и union типов обратно-совместимо; старые снимки не меняются.
- **Групповая посещаемость для recurring**: не материализовать массово; создавать записи лениво. Это избегает взрыва строк.
- **Кодировка docs/current-task.md**: существующий раздел дельты выше повреждён (mojibake/`?`) — не трогать, чтобы не потерять контент; настоящий план зафиксирован в этом разделе.
