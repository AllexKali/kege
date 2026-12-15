# Успешность по номерам заданий

Отчёт отвечает на вопрос: «какие номера полного варианта у ученика, группы или предмета решаются хуже других?» Он доступен учителям и администраторам на отдельной странице `/dashboard/task-mastery`.

## Почему не «верно / всего»

Сырая доля успеха обманчива:

- 3 верных ответа из 3 дают 100%, но это почти ничего не говорит о навыке;
- 25 из 50 дают 50% с высокой надёжностью;
- номер №2 может быть трудным, а №3 — лёгким, поэтому 50% и 100% несравнимы напрямую.

Поэтому в отчёте есть три разные величины:

- `raw_success_percent` — сырой процент верных ответов (для справки);
- `baseline_percent` — средний результат по этому номеру среди всех доступных учителю учеников предмета (сложность номера);
- `mastery_percent` — оценка владения номером с поправкой на сложность и объём данных;
- `delta_percent` — `mastery_percent − baseline_percent` в процентных пунктах.

Слабые номера по умолчанию сортируются по `delta_percent`: это отставание от типичного уровня предмета, а не просто низкий балл на трудном задании.

## Что считается решением

Одно наблюдение — одна строка `StudentAnswer` с фактическим содержимым: непустые `user_answer`, `code`, `comment`, структурированный `payload`, вложение, а также выставленные баллы/вердикт оценки (`correct`/`partial`). Пустые черновики исключаются общим `answer_has_content`. Учитываются:

- сохранённые черновики (`PUT /answers`) — они оцениваются сразу после сохранения;
- проверки тренажёра (`POST /check`) — одна строка на пару `(attempt, task)`, повторные проверки не увеличивают количество наблюдений;
- сданные попытки.

Ответы со статусом `на_проверке` показываются отдельной колонкой и **не** входят в оценку: иначе непроверенные развёрнутые ответы выглядели бы как ошибки.

Группа определяется через `group_students`, а не только через `Assignment.group_id`, поэтому в отчёт попадают и попытки, запущенные без назначения.

## Формула

Для ответа `a`:

- `v(a) = points / task_max_points_for(number, key, max_score)` — доля балла (1 / 0.5 / 0), ограничена интервалом `[0, 1]`;
- `w(a) = 0.5 ^ (возраст_дней / 180)` — вес свежести: годовой ответ весит в 4 раза меньше свежего.

Базовый уровень номера:

```
B(n) = Σ w·v / Σ w   по всем ученикам предмета, решавшим номер n
```

Оценка ученика:

```
mastery(s,n) = ( Σ w·v + m · B(n) ) / ( Σ w + m )
delta(s,n)   = mastery(s,n) − B(n)
```

`m = 10` — сила априорного знания: ученик как бы дополнительно решил 10 заданий со средним по предмету результатом. При малом числе данных оценка стягивается к `B(n)`, при большом — определяется ответами ученика.

Пример (B(2) = 45%, B(3) = 85%):

- 25/50 на №2 → mastery ≈ 49% (почти сырой результат);
- 3/3 на №3 → mastery ≈ 88%, а не 100%, и помечено «мало данных»;
- 4/20 на номере с базой 70% → mastery ≈ 39%, `delta ≈ −31 п.п.` — явное слабое место.

Дополнительно показываются:

- 95%-доверительный интервал Вильсона сырой доли (3/3 → примерно 44–100%);
- уровень доверия по эффективному объёму данных (`<3` — мало данных, `<10` — средняя, иначе высокая);
- тренд: разница среднего балла за последние 90 и предыдущие 90 дней.

## API

```
GET /api/v1/analytics/task-mastery
  ?subject=informatics&scope=subject|group|student
  &group_id=12&student_id=<uuid>
  &date_from=2026-09-01&date_to=2026-11-19
  &modes=exam,trainer,simulation&include_drafts=true
```

Ответ содержит `numbers[]` (по одному номеру), `totals` и `filters`. Для группы/предмета в каждой строке есть `weak_students` — до пяти учеников с наиболее низким `delta` по этому номеру.

Доступ: Teacher видит только свои предметы и своих учеников; group-срез дополнительно проверяет владельца группы; student-срез использует `can_access_student`.

## Фильтр по номерам и графики

На странице можно включать и выключать отдельные номера заданий: чипами над таблицей или быстрым диапазоном «с–по» (например, 1–5). Таблица, сводные карточки и графики пересчитываются по видимым номерам. Число учеников в срезе остаётся по всему срезу: backend не отдаёт пересечение учеников по произвольному набору номеров.

Графики строятся по тем же видимым номерам:

- отклонение Δ от базы предмета — столбцы ниже нуля показывают слабые номера;
- структура ответов — доли верных, частичных, неверных и ожидающих проверки;
- mastery и база предмета — оценка владения рядом со средним уровнем;
- статусы ответов по номерам — 100%-ная составная диаграмма.

## Известные ограничения

- Проверки тренажёра сохраняют только последний статус ответа: если ученик сначала ошибался, а потом угадал, наблюдение выглядит успешным. Для точного учёта первой попытки нужно отдельное поле в `StudentAnswer`.
- `Task.key` и `Task.max_score` могут измениться при повторном импорте КИМ, поэтому исторический ответ не является снимком конфигурации задания.
- Статус `на_проверке` меняется после завершения проверки; отчёт считается на каждый запрос, без долгосрочного кэша.
- При срезе «весь предмет» базовый уровень вычисляется по тем же данным, поэтому `delta` около нуля: для этого режима полезнее смотреть распределение и список отстающих.

#### Динамика (Этап 2): `GET /api/v1/analytics/dynamics`

```
GET /api/v1/analytics/dynamics
  ?subject=informatics
  &test_template_id=12&assignment_id=34
  &student_id=<uuid> | &group_id=12
  &mode=control|exam|simulation|trainer|all
  &attempt_rule=all|last_finished|best_finished|first_finished
  &period_granularity=day|week
  &date_from=2026-09-01&date_to=2026-11-19
```

- `subject` обязателен; `student_id` и `group_id` взаимоисключающие.
- `mode` по умолчанию `control` (`exam`/`simulation`), `trainer` подключается только явным фильтром.
- Период `date_from`/`date_to` (день включительно, naive UTC) задаёт когорту по `started_at`: в неё входят все попытки, начатые в периоде. Точки `attempts[]`, `group_series` и `task_heatmap` считают только stat-eligible попытки этой когорты (физически завершённые control и сохранённые trainer-черновики), включая начатые в периоде и завершённые позже `date_to`; попытки, начатые до периода, исключаются, даже если завершены внутри него. Live-only незавершённые `exam`/`simulation` в диапазон когорты попадают (учитываются в `started`/`live`), но не в точки и не в баллы. Это семантика динамики; overview/task-mastery/tasks-stats по-прежнему используют `coalesce(finished_at, started_at)` для верхней границы.
- `context` и `denominator` содержат фильтры и знаменатели (число stat-eligible попыток `attempts_count`, выбранных правилом `selected_attempts_count`, счётчики `finished_count`/`draft_count`/`live_count`/`stat_eligible_count` и алиасы `*_attempts_count`, серии, ученики, варианты, graded/pending наблюдения).
- `attempts[]` — реальные stat-eligible попытки: `attempt_id`, `assignment_id`, `test_template_id`, `subject`, `started_at`/`finished_at`, `is_finished`, `is_draft`, `status` (`finished`/`in_progress`), `stat_eligible`, `score` (graded-сумма), `graded_max_score`, `max_score` (полный максимум варианта), `raw_score_percent`, `pending_count`, `graded_count`, `selected_by_rule`, `series_key`.
- Серия пересдач — `series_key = student_id:subject:test_template_id`; точки серии упорядочены по `finished_at`, `started_at`, `attempt_id` и сохраняют свой `assignment_id`. Правило `all` (default) возвращает все stat-eligible попытки; другие правила помечают выбранную точку `selected_by_rule=true`, а `group_series` и `task_heatmap` считают только по выбранным. `best_by_task` в динамике не строится: агрегат не является попыткой и не получает `attempt_id`.
- `group_series` (срез по вариантам) строится по показателям учеников: для каждого ученика — сырой процент по его выбранным попыткам варианта, затем среднее по ученикам (`avg_student_raw_score_percent`) и прозрачные суммы `earned_points`/`max_points_total`/`raw_score_percent`; сырые `StudentAnswer` напрямую не усредняются. `students_count` (и в серии варианта, и в сводке) — число учеников с graded-данными, то есть знаменатель `avg_student_raw_score_percent`; `participants_count` — все ученики с выбранными попытками, включая только `pending`/без graded-данных. Массив `students` содержит всех участников варианта.
- `group_time_series` — динамика группы во времени с шагом `period_granularity=day|week` (default `day`, периоды UTC, неделя с понедельника), включая пустые периоды. Строка периода: `period_start` (дата начала UTC), `period_end` (исключительная дата следующего периода), `started`/`completed`/`trainer_drafts`/`live`/`stat_eligible`/`completion_rate` — по всем попыткам той же когорты `started_at`, сгруппированным по дате начала (`completed` означает наличие `finished_at`, даже если попытка завершена позже конца периода; `trainer_drafts` — незавершённые `trainer`; `live` — live-only незавершённые `exam`/`simulation`; `stat_eligible = started - live`; `completion_rate = completed / started * 100`, null при `started=0`; `attempt_rule` не применяется, потому что это показатель активности), `attempts` — выбранные правилом stat-eligible попытки периода, `scored_attempts` — из них с graded-данными, `students_count` — ученики с graded-данными (знаменатель `avg_score`), `participants_count` — уникальные ученики с выбранными попытками периода, включая только `pending` (0 для пустого периода), `avg_score` — невзвешенное среднее raw % по ученикам (для каждого ученика `sum(score)/sum(graded_max_score)*100` по его выбранным попыткам периода, затем среднее по ученикам; null без graded-данных). При `week` и заданном `date_from` без `date_to` нижняя граница диапазона выравнивается вниз до понедельника недели (как и точка периода данных), чтобы неполная неделя не терялась. Диапазон без дат — от минимального до максимального периода данных среза; лимит `MAX_TIME_SERIES_PERIODS` (800) → 422.
- `task_heatmap` — таблица `task × variant` за выбранный общий период (без временных корзин), ключуется `subject + test_template_id + task_id + position` (номер — `exam_number`, иначе `Task.number`), поэтому одинаковые номера разных вариантов не схлопываются. В ячейке: `earned_points`, `max_points_total`, `raw_score_percent`, отдельный `mastery_percent` (по единому baseline предмета; для динамики `attempt_rule` применяется к baseline по серии `(student_id, test_template_id)`, как и к самой динамике), `pending_count`, `no_answer_count`, `graded_count`, `correct/partial/incorrect_count`, `attempts_count`, `students_count`.
- Просроченные попытки закрываются только в пределах среза (`assignment_id`/вариант/группа/ученик); срез «весь предмет» полагается на фоновый монитор.

## Общие правила метрик аналитики варианта (ТЗ №3)

Эти же формулы используются в `GET /api/v1/analytics/variants/{id}/overview` и legacy `tasks-stats`:

- `raw_score_percent` = `sum(earned_points) / sum(max_points) * 100` по graded-наблюдениям; `на_проверке` исключается из числителя и знаменателя и считается отдельно (`pending_count`).
- `mastery_percent` считается отдельно по формуле выше и не смешивается с `raw_score_percent`. Базовый уровень `B(n)` — единый источник для `/task-mastery` и `tasks[]` `/overview`: все доступные наблюдения предмета по ученикам учителя/админа с одинаковыми фильтрами режима, периода и `attempt_rule`, а не только текущий срез.
- **Mode-aware eligibility (решение 15.12.2026).** Общий helper `app/services/stat_eligibility.py`: `stat_eligible = finished_at IS NOT NULL OR assignment.mode = 'trainer'`. Для `trainer` сохранённые черновики входят в raw/task/mastery/distribution/историю/ДЗ как полноценные наблюдения; для `exam`/`simulation` незавершённые попытки остаются live-only и не попадают в итоговые метрики до ручного завершения или финализации по `deadline`. `finished_at` физически не меняется; trainer не финализируется. `на_проверке` — отдельный pending, не ошибка и не graded. `attempt_rule` фильтрует stat-eligible попытки: для контроля это по-прежнему завершённые, trainer-черновики не теряются. Счётчики разделены: `finished_count`/`draft_count`/`live_count`/`stat_eligible_count` (алиасы `*_attempts_count`), воронка — `finished`/`trainer_drafts`/`live`/`stat_eligible`; длительность только по завершённым. Строки `students[]`, `submissions[]` и `matrix.students[]` явно отдают `is_finished`, `stat_eligible`, `is_draft`, `is_live_only` и счётчики попыток. Для отличия более новой попытки от выбранной добавлены метаданные последней физической попытки: `latest_attempt_mode`, `latest_is_finished`, `latest_is_draft`, `latest_is_live_only`, `latest_stat_eligible` (id — `live_attempt_id`).
- `attempt_rule` (`last_finished`/`best_finished`/`first_finished`) выбирает stat-eligible `TestAttempt` в SQL до join ответов, поэтому завершённая попытка без ответов/с пустыми ответами тоже участвует в выборе и не подменяется предыдущей; trainer-черновик участвует наравне. Период `date_from`/`date_to` — даты (день включительно, naive UTC) — применяется к `TestAttempt` до выбора попытки (`started_at >= start`, `coalesce(finished_at, started_at) < end_exclusive`) одинаково в overview, task-mastery, tasks-stats и baseline; mastery считается от сырого `base_agg.mean()` с единым fallback `0.0` при отсутствии baseline.
- Ответ считается содержательным по единой семантике `answer_content_sql_condition`/`answer_has_content`: payload проверяется рекурсивно по непустым JSONB-листьям (пустые `[]`/`{}`/пробельные строки не считаются), пустой `на_проверке` не попадает в pending/graded ни в одном endpoint.
- `best_by_task` — вычисляемый агрегат максимума по паре ученик+задание среди stat-eligible попыток (завершённые control + trainer-черновики); не создаёт `TestAttempt` и не подменяет `attempt_id` (`null`). Raw и распределение считаются по graded-ячейкам, pending-ячейки не делятся на полный максимум.
- Обычная строка попытки считает `score`/`graded_max_score` по graded-ячейкам (без `no_answer` и pending); `raw_score_percent = score / graded_max_score * 100`, `max_score` — полный максимум варианта. Pending остаётся в `pending_count` и не попадает в распределение.
- Ответ с непустыми `code`/`comment`/`payload` или вложениями, а также с выставленными баллами не считается `no_answer`; `/task-mastery` использует тот же общий `answer_has_content`.
- `status`/`live_status` — последняя попытка (при старой завершённой + новой `in_progress` — `in_progress`), `result_status` — выбранная для оценки попытка; результат/баллы/`attempt_id`/ячейки берутся по выбранной stat-eligible попытке (завершённой или trainer-черновику), `live_attempt_id` — по последней. `funnel.in_progress` считает live-in_progress; `pending_review`/`reviewed` считаются по stat-eligible строкам/попыткам (`total` — их число; для `all` — каждая попытка, для `best_by_task` — агрегированная строка), pending не входит в reviewed. `status`-фильтр `pending_review` включает и trainer-черновик с `result_status=pending_review` (его `status`/`physical_status` остаются `in_progress`), и такие строки входят в `tasks`/`metrics_rows_count`/`distribution` по `stat_eligible`. Воронка — по полному срезу до `status`-фильтра; `tasks`/`mastery`/`distribution` — по строкам после фильтра.
- Срез «без группы» не показывает ученика участником группы: `group_id`/`group_name` = `null`, группа назначения — в `assignment_group_id` (в `students[]`, `submissions[]`, `matrix.students[]`).
- Счётчики попыток: `period_attempts_count` — все попытки ученика по назначению в выбранном периоде (включая незавершённые); `selected_attempts_count` — попытки, взятые в расчёт строки (`1` для last/best/first при выбранной stat-eligible попытке, `1` на строку для `all`, число stat-eligible попыток агрегата для `best_by_task`); `all_time_attempts_count` — за всё время; legacy `attempts_count` = `period_attempts_count` для last/best/first и `1` на строку для `all`; в `denominator` счётчики считаются по уникальным `(assignment_id, student_id)` из `filtered_rows` (без дублей в `all`) — `period_attempts_count`, `selected_attempts_count`, `attempts_all_time_count` и legacy `attempts_count`; `has_attempt` и `submissions_count` следуют периоду.
- Лимиты выборок (попытки, ответы, группы ответов, строки без группы, ячейки фактической страницы матрицы) при превышении возвращают 422 вместо тихого усечения.
- Legacy `GET /analytics/variants/{id}` по умолчанию `mode=all` и возвращает полный `submissions` без пагинации; пагинация (`page`/`page_size`, `pagination`) есть только у `/overview`. Лимит `MAX_MATRIX_CELLS` проверяется в обоих режимах.
- `GET /analytics/dynamics` использует те же graded-формулы и baseline mastery, что `/overview` и `/task-mastery`: `raw_score_percent` по graded-наблюдениям (pending исключён), `mastery_percent` — отдельным полем; попытки выбираются тем же правилом `attempt_rule`, а период дат трактуется как когорта по `started_at` (см. раздел динамики выше), но ключ серии не включает `assignment_id` (пересдачи одного варианта через разные назначения — одна серия). Точки и heatmap включают stat-eligible попытки (trainer-черновики тоже), live-only exam/simulation дают только `started` и `live` в `group_time_series`; в `denominator` отдаются `finished_count`, `draft_count`, `live_count`, `stat_eligible_count`, а в строках `group_time_series` — `trainer_drafts`/`live`/`stat_eligible`.

См. также: `app/core/mastery.py` (чистая математика), `app/api/analytics_mastery.py` (сбор данных), `tests/test_mastery.py`, `tests/test_analytics_mastery.py`.
