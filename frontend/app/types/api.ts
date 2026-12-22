// Типы ответов backend API (snake_case как в FastAPI-схемах).

export type RoleName = 'student' | 'teacher' | 'admin'

/** Предмет в справочнике (Этап 1). */
export interface Subject {
  code: string
  name: string
  is_active: boolean
}

/** Набор предметов учителя (Этап 1). */
export interface UserSubjectsResponse {
  user_id: string
  subjects: string[]
}

/** Описание одного номера экзамена в профиле предмета (Этап 2, конструктор). */
export interface SubjectTaskSpec {
  exam_number: number
  part: number
  max_score: number | null
  answer_types: string[]
  /** Метка номерной группы («19–21»); null — сольный номер. */
  group?: string | null
}

/** Номер задания при создании нового предмета. */
export interface SubjectTaskSpecInput {
  exam_number: number
  part: number
  max_score?: number | null
  answer_types: string[]
  group?: string | null
}

/** Создание предмета администратором (POST /api/v1/subjects). */
export interface SubjectCreate {
  code: string
  name: string
  /** Скопировать структуру у существующего предмета. */
  copy_from?: string | null
  part1_max?: number | null
  part2_max?: number | null
  default_source?: 'kompege' | 'manual' | 'json_import'
  manual_review?: boolean
  tasks?: SubjectTaskSpecInput[]
}

/** Профиль предмета из GET /api/v1/subjects/{code}/profile. */
export interface SubjectProfile {
  code: string
  name: string
  part1_max: number
  part2_max: number
  /** Максимум первичного балла за полный вариант (по умолчанию для шкалы). */
  max_primary_score: number
  manual_review: boolean
  default_source: string
  answer_types: string[]
  strategies: string[]
  tasks: SubjectTaskSpec[]
}

export interface Role {
  id: number
  name: string
}

export interface Token {
  access_token: string
  token_type: string
}

export interface UserResponse {
  id: string
  username: string
  is_active: boolean
  created_at: string
  roles: Role[]
  /** Предметы учителя (Этап 1). */
  subjects?: string[]
}

export interface UserListResponse {
  total: number
  items: UserResponse[]
}

export interface CreatedUserResponse {
  id: string
  username: string
  is_active: boolean
  roles: Role[]
  password: string | null
}

export interface GroupResponse {
  id: number
  name: string
  invite_code: string
  teacher_id: string
}

export type CalendarColor = 'blue' | 'violet' | 'green' | 'orange' | 'rose' | 'teal'
export type CalendarRecurrenceUnit = 'day' | 'week' | 'month'
export type CalendarEventScope = 'series' | 'occurrence'

/** Домашнее задание к конкретному вхождению занятия. */
export interface CalendarHomework {
  id: number
  occurrence_start: string
  assignment_id: number | null
  variant_id: number | null
  title: string | null
  comment: string | null
  sort_order: number
  assignment_title: string | null
  variant_title: string | null
  teacher_id?: string | null
  text?: string | null
  due_at?: string | null
  status?: 'задано' | 'сдано' | 'проверено'
  attachments?: TutorHomeworkAttachment[]
}

export interface CalendarHomeworkCreate {
  occurrence_start: string
  assignment_id?: number | null
  variant_id?: number | null
  title?: string | null
  comment?: string | null
  text?: string | null
  due_at?: string | null
  status?: 'задано' | 'сдано' | 'проверено'
}

export type CalendarHomeworkUpdate = Partial<Omit<CalendarHomeworkCreate, 'occurrence_start'>>

export interface CalendarItem {
  id: string
  event_id: number | null
  kind: 'lesson' | 'assignment'
  title: string
  event_type: string
  start_time: string
  end_time: string | null
  occurrence_start: string | null
  series_start_time: string | null
  series_end_time: string | null
  series_title: string | null
  series_meeting_url: string | null
  series_comment: string | null
  series_color: CalendarColor | null
  group_id: number | null
  group_name: string | null
  student_id: string | null
  student_name: string | null
  meeting_url: string | null
  comment: string | null
  color: CalendarColor
  recurrence_interval: number | null
  recurrence_unit: CalendarRecurrenceUnit | null
  recurrence_until: string | null
  recurrence_count: number | null
  soft_deadline: string | null
  deadline: string | null
  submitted_at: string | null
  submissions: { student_id: string, student_name: string, submitted_at: string }[]
  assignment_id: number | null
  homework: CalendarHomework[]
  lesson_type?: 'репетиторское' | 'нерепетиторское' | null
  lesson_status?: 'запланировано' | 'проведено' | 'отменено' | 'неявка_поздняя_отмена' | null
  duration_minutes?: number | null
}

export interface CalendarEventCreate {
  title: string
  event_type?: string
  starts_at: string
  ends_at?: string | null
  group_id?: number | null
  student_id?: string | null
  meeting_url?: string | null
  comment?: string | null
  color?: CalendarColor
  recurrence_interval?: number | null
  recurrence_unit?: CalendarRecurrenceUnit | null
  recurrence_until?: string | null
  recurrence_count?: number | null
  lesson_type?: 'репетиторское' | 'нерепетиторское' | null
  lesson_status?: 'запланировано' | 'проведено' | 'отменено' | 'неявка_поздняя_отмена' | null
  duration_minutes?: number | null
}

export type CalendarOccurrenceUpdate = Required<Pick<CalendarEventCreate, 'title' | 'event_type' | 'starts_at'>>
  & Pick<CalendarEventCreate, 'ends_at' | 'meeting_url' | 'comment' | 'color'>

export type CalendarEventUpdate = Partial<Omit<CalendarEventCreate, 'group_id' | 'student_id'>>

export interface GroupStudent {
  id: string
  username: string
}

export interface GroupDetailResponse extends GroupResponse {
  students: GroupStudent[]
}

export interface GroupJournalLesson {
  event_id: number
  occurrence_start: string
  original_occurrence_start: string
  ends_at: string | null
  title: string
  event_type: string
}

export interface GroupJournalRecord {
  student_id: string
  calendar_event_id: number
  occurrence_start: string
  attendance: 'present' | 'absent' | 'late' | 'excused' | 'sick' | 'not_marked'
  grade: number | null
}

export interface GroupJournalHomework {
  id: number
  event_id: number
  occurrence_start: string
  assignment_id: number | null
  variant_id: number | null
  title: string | null
}

export interface GroupJournalHomeworkStatus {
  homework_id: number
  student_id: string
  total_tasks: number
  solved_tasks: number
  submitted: boolean
  on_time: boolean
  score?: number | null
  mode?: AssignmentMode
  finished?: boolean
  is_finished?: boolean
  status?: 'finished' | 'in_progress' | 'not_started'
  is_draft?: boolean
  is_live_only?: boolean
  stat_eligible?: boolean
}

/** Колонка оценок за конкретное занятие (occurrence). */
export interface JournalGradeColumn {
  id: string
  event_id: number
  occurrence_start: string
  title: string
  sort_order: number
  min_value: number | null
  max_value: number | null
  assignment_id: number | null
  source_kind: 'manual' | 'assignment'
  effective_min_value: number
  effective_max_value: number
}

/** Ручная оценка ученика в дополнительной колонке. */
export interface JournalGradeCell {
  column_id: string
  student_id: string
  value: number | null
  source: 'manual' | 'assignment'
  updated_at: string | null
}

/** Вычисленный результат по колонке, привязанной к Assignment. */
export interface JournalAssignmentResult {
  column_id: string
  student_id: string
  score: number | null
  max_score: number | null
  attempt_id: string | null
  finished_at: string | null
  status: 'not_started' | 'in_progress' | 'live_only' | 'finished'
  mode: AssignmentMode | null
  is_live_only: boolean
}

export interface GroupJournal {
  group: { id: number, name: string }
  period_from: string
  period_to: string
  scale: { min_value: number, max_value: number }
  students: GroupStudent[]
  lessons: GroupJournalLesson[]
  records: GroupJournalRecord[]
  homework: GroupJournalHomework[]
  homework_status: GroupJournalHomeworkStatus[]
  grade_columns?: JournalGradeColumn[]
  grade_cells?: JournalGradeCell[]
  assignment_results?: JournalAssignmentResult[]
}

/** Табличный журнал одного ученика (индивидуальный + групповые занятия). */
export interface StudentJournalTable {
  student: { id: string, username: string }
  period_from: string
  period_to: string
  scale: { min_value: number, max_value: number }
  lessons: GroupJournalLesson[]
  records: GroupJournalRecord[]
  homework: GroupJournalHomework[]
  homework_status: GroupJournalHomeworkStatus[]
  grade_columns?: JournalGradeColumn[]
  grade_cells?: JournalGradeCell[]
  assignment_results?: JournalAssignmentResult[]
}

export interface VariantResponse {
  id: number
  external_kim: number | null
  title: string
  is_public: boolean
  author_id: string | null
  author_username?: string | null
  tasks_count: number
  created_at?: string | null
  /** Код предмета (Этап 1): informatics / history / social_studies. */
  subject?: string
  /** exam — полный вариант, topic — подборка. */
  kind?: 'exam' | 'topic'
  year?: number | null
  /** Источник варианта: kompege / manual / json_import / fipi. */
  source?: string
  /** Настройки дополнительных каналов сдачи по умолчанию для заданий. */
  submission_config?: SubmissionConfigInput | null
  /** false — черновик (есть задания без ответов), назначать нельзя. */
  is_published: boolean
}

/** Общее условие (stimulus) задания — текст источника, схема, таблица. */
export interface StimulusPreview {
  id: string
  kind: string
  title: string | null
  /** Подпись номерной группы («19–21»); null — выводится из состава. */
  numbers?: string | null
  content: string
}

/** Создание варианта вручную в конструкторе (Этап 2). */
export interface VariantCreate {
  subject: string
  title: string
  kind?: 'exam' | 'topic'
  year?: number | null
  is_public?: boolean
  submission_config?: SubmissionConfig | null
}

/**
 * Дополнительные каналы сдачи задания (docs/student-submissions.md).
 * В БД можно хранить только включённые блоки; сервер дополняет умолчаниями.
 */
export type SubmissionReviewPolicy = 'auto' | 'advisory' | 'manual'

export interface SubmissionCommentConfig {
  enabled: boolean
  required: boolean
  max_length: number
  prompt: string
}

export interface SubmissionFilesConfig {
  enabled: boolean
  required: boolean
  max_count: number
  max_bytes: number
  allowed_types: string[]
  allowed_extensions: string[]
}

export interface SubmissionCodeConfig {
  enabled: boolean
  required: boolean
  language: string
  starter_code: string
  max_bytes: number
  mode: 'manual' | 'auto'
}

export interface SubmissionConfig {
  review_policy: SubmissionReviewPolicy
  comment: SubmissionCommentConfig
  files: SubmissionFilesConfig
  code: SubmissionCodeConfig
}

/**
 * Частичный конфиг, как он хранится в БД: только явно заданные ключи.
 * Остальное наследуется от варианта и умолчаний сервера, поэтому поля
 * необязательны (docs/student-submissions.md).
 */
export interface SubmissionConfigInput {
  review_policy?: SubmissionReviewPolicy
  comment?: Partial<SubmissionCommentConfig>
  files?: Partial<SubmissionFilesConfig>
  code?: Partial<SubmissionCodeConfig>
}

/** Вложение ответа ученика (фото решения, PDF, скриншот). */
export interface AnswerAttachment {
  id: string
  media_id: string
  filename: string
  content_type: string
  size: number
  kind: string
  caption: string | null
  url: string
}

/** Создание задания в конструкторе (Этап 2). */
export interface TaskCreate {
  exam_number: number
  part?: number | null
  max_score?: number | null
  answer_type?: string
  text?: string
  key?: string
  comment?: string | null
  solve_text?: string | null
  answer_spec?: Record<string, unknown> | null
  scoring_config?: Record<string, unknown> | null
  submission_config?: SubmissionConfig | null
  stimulus_id?: string | null
  /** Переиспользовать существующее задание вместо создания нового. */
  task_id?: string | null
}

/** Загруженный медиафайл (Этап 2, собственное хранилище, ТЗ раздел 7). */
export interface MediaResponse {
  id: string
  filename: string
  content_type: string
  size: number
  subject: string | null
  variant_id: number | null
  /** Заполнен для файлов сдачи (вложения ответа). */
  answer_id?: string | null
  scope?: string
  url: string
}

export interface ImportVariantJsonResponse {
  test_template_id: number
  title: string
  subject: string
  tasks_count: number
  stimuli_count: number
}

/** Общее условие (полное представление из /api/v1/stimuli). */
export interface StimulusResponse {
  id: string
  subject: string
  kind: string
  title: string | null
  /** Подпись номерной группы («19–21»); null — выводится из состава. */
  numbers: string | null
  /** Порядковый номер группы в базе знаний («Группа №3»). */
  kb_number: number | null
  content: string
  author_id: string | null
  is_public: boolean
  created_at?: string | null
}

export interface StimulusCreate {
  subject: string
  kind?: string
  title?: string | null
  numbers?: string | null
  content?: string
  is_public?: boolean
}

/** Область видимости вариантов на вкладке «Варианты». */
export type VariantScope = 'shared' | 'personal'

export interface TaskFilePreview {
  id: string
  name: string
  relative_url: string
  /** Заполнен для файлов, загруженных в собственное хранилище. */
  media_asset_id?: string | null
}

export interface TaskPreview {
  task_id: string
  order: number
  number: number
  text: string
  key: string
  comment: string | null
  solve_text: string | null
  is_hidden: boolean
  /** false — задание-черновик (не заполнен ответ). */
  is_published: boolean
  external_guid?: string | null
  files: TaskFilePreview[]
  /** Предметная модель (Этап 2): номер задания профиля, часть, тип ответа. */
  subject?: string
  exam_number?: number | null
  part?: number
  max_score?: number | null
  answer_type?: string
  answer_spec?: Record<string, unknown> | null
  scoring_config?: Record<string, unknown> | null
  submission_config?: SubmissionConfigInput | null
  stimulus_id?: string | null
  /** Автор задания: править может только он (или администратор). */
  author_id?: string | null
}

export interface VariantDetailResponse {
  id: number
  external_kim: number | null
  title: string
  is_public: boolean
  author_id: string | null
  author_username?: string | null
  tasks_count: number
  tasks: TaskPreview[]
  subject?: string
  kind?: 'exam' | 'topic'
  year?: number | null
  source?: string
  submission_config?: SubmissionConfigInput | null
  /** false — черновик (есть задания без ответов), назначать нельзя. */
  is_published: boolean
}

/** Краткое представление общего условия внутри задания базы знаний. */
export interface StimulusRef {
  id: string
  kind: string
  title: string | null
  /** Подпись номерной группы («19–21»); null — выводится из состава. */
  numbers?: string | null
  /** Порядковый номер группы в базе знаний («Группа №3»). */
  kb_number?: number | null
  content: string
  /** Автор группы: править состав может только он (или администратор). */
  author_id?: string | null
}

/**
 * Задание базы знаний (ТЗ, раздел 8): хранится независимо от варианта.
 * Дублирование `id`/`task_id` позволяет переиспользовать форму задания.
 */
export interface KnowledgeTask {
  id: string
  task_id: string
  subject: string
  number: number
  /** Порядковый номер задания в базе знаний («№17»). */
  kb_number: number | null
  exam_number: number | null
  part: number
  max_score: number | null
  answer_type: string
  is_free_response: boolean
  text: string
  key: string
  comment: string | null
  solve_text: string | null
  is_hidden: boolean
  /** false — задание-черновик (не заполнен ответ). */
  is_published: boolean
  external_guid?: string | null
  answer_spec: Record<string, unknown> | null
  scoring_config: Record<string, unknown> | null
  submission_config: SubmissionConfigInput | null
  stimulus_id: string | null
  stimulus: StimulusRef | null
  author_id: string | null
  author_username: string | null
  external_task_id: number | null
  /** Файлы задания: внешние kompege и загруженные вложения. */
  files: TaskFilePreview[]
  uses_count: number
  created_at: string | null
}

/** Создание задания в базе знаний (без варианта). */
export interface KnowledgeTaskCreate {
  subject: string
  exam_number?: number | null
  is_free_response?: boolean
  part?: number | null
  max_score?: number | null
  answer_type?: string
  text?: string
  key?: string
  comment?: string | null
  solve_text?: string | null
  answer_spec?: Record<string, unknown> | null
  scoring_config?: Record<string, unknown> | null
  submission_config?: SubmissionConfig | null
  stimulus_id?: string | null
}

/** Сборка варианта из выбранных заданий базы знаний. */
export interface VariantFromTasksCreate {
  subject: string
  title: string
  kind?: 'exam' | 'topic'
  year?: number | null
  is_public?: boolean
  submission_config?: SubmissionConfig | null
  task_ids: string[]
}

export interface KnowledgeBulkAddResponse {
  added: number
  tasks_count: number
}

export interface ImportVariantResponse {
  test_template_id: number
  external_kim: number | null
  title: string
  tasks_count: number
  already_existed: boolean
}

/** Предмет ФИПИ, доступный для импорта (только со встроенным профилем). */
export interface FipiSubjectOption {
  subject: string
  fipi: string
  label: string
}

export interface FipiQkindOption {
  value: string
  label: string
}

export interface FipiOptionsResponse {
  subjects: FipiSubjectOption[]
  qkinds: FipiQkindOption[]
}

/** Импорт подборки напрямую с ege.fipi.ru в базу знаний — сервер скачивает задания сам. */
export interface FipiImportRequest {
  subject: string
  /** Коды КЭС через запятую; пусто — все темы. */
  theme?: string
  /** Тип задания ФИПИ (ILI_*); пусто — все типы. */
  qkind?: string
  /** Номер задания в банке ФИПИ, например 4F4A4E; тема и тип тогда не нужны. */
  qid?: string
  limit?: number
}

export interface FipiImportResponse {
  subject: string
  imported: number
  reused: number
  skipped: number
  drafts: number
  /** Сколько заданий реально скачано из банка в этом запросе. */
  fetched: number
  /** Сколько заданий всего по фильтру на ege.fipi.ru. */
  total_in_bank: number | null
}

export interface KompegeTaskImportRequest {
  task_id: number
  subject: string
  add_to_variant_id?: number | null
}

export interface KompegeTaskImportResponse {
  task_id: string
  external_task_id: number | null
  subject: string
  text_preview: string
}

export interface TaskUpdate {
  key?: string
  text?: string
  comment?: string
  solve_text?: string
  is_hidden?: boolean
  /** Опубликовать задание (для автопроверки нужен заполненный ключ). */
  is_published?: boolean
  /** Предметные поля конструктора (Этап 2). */
  exam_number?: number
  part?: number
  max_score?: number
  answer_type?: string
  answer_spec?: Record<string, unknown> | null
  scoring_config?: Record<string, unknown> | null
  submission_config?: SubmissionConfig | null
  stimulus_id?: string | null
}

export interface RubricElement {
  label: string
  accepted?: string[]
}

export interface RubricCriterion {
  /** ID критерия в БД (нужен экрану проверки Части 2). */
  id?: string | null
  code?: string | null
  title: string
  max_points: number
  mode: 'checklist' | 'deduction'
  elements?: RubricElement[]
  scale?: Record<string, number>
  cancel_on_wrong?: boolean
  penalty?: Record<string, unknown> | null
  notes?: string | null
}

export interface RubricPayload {
  reference_answer?: string | null
  guidance?: string | null
  typical_reasons?: string[]
  criteria: RubricCriterion[]
}

export interface RubricResponse {
  task_id?: string | null
  subject?: string | null
  max_score?: number | null
  exists: boolean
  reference_answer?: string | null
  guidance?: string | null
  typical_reasons?: string[]
  criteria: RubricCriterion[]
}

export interface TaskResponse {
  id: string
  external_task_id: number | null
  number: number
  text: string
  key: string
  comment: string | null
  solve_text: string | null
  is_hidden: boolean
  /** false — задание-черновик (не заполнен ответ). */
  is_published: boolean
  external_guid?: string | null
  /** Предметная модель (Этап 2). */
  subject?: string
  exam_number?: number | null
  part?: number
  max_score?: number | null
  answer_type?: string
  answer_spec?: Record<string, unknown> | null
  scoring_config?: Record<string, unknown> | null
  stimulus_id?: string | null
}

export interface DeleteVariantResponse {
  message: string
  variant_id: number
  deleted_attempts: number
}

export interface AssignmentResponse {
  id: number
  created_at: string
  test_template_id: number
  variant_title: string | null
  /** Номер КИМ (из внешнего источника) — для шапки станции КЕГЭ. */
  external_kim?: number | null
  group_id: number | null
  group_name: string | null
  student_id: string | null
  student_username: string | null
  assigned_by: string
  start_time: string | null
  deadline: string | null
  soft_deadline?: string | null
  /** Длительность в минутах; null — без ограничения. Дефолта по предмету нет. */
  duration_minutes?: number | null
  max_attempts: number | null
  show_answers: boolean
  /** Показывать ли ученику авторское решение после сдачи. */
  show_solution: boolean
  /** С какой попытки показывать решение. */
  solution_from_attempt: number
  /** Показывать ли ученику результаты ручной проверки Части 2 (ТЗ, 10.4). */
  show_review: boolean
  /** Разрешить менять ответы Части 2 после сдачи (ТЗ, 11). */
  allow_resubmit_part2: boolean
  mode: AssignmentMode
  /** Полная имитация бланка регистрации (только для simulation). */
  full_simulation?: boolean
  /** Показывать ли вводный слайд с соглашениями. */
  show_intro: boolean
  /** Предмет варианта — для цветовой индикации в аналитике. */
  subject?: string | null
}

/**
 * Режим прохождения: тренажёр (проверка по заданиям), проверочная (ответы
 * в конце) или имитация экзамена на станции КЕГЭ (полноэкранный сценарий
 * с регистрацией, инструкцией и активацией).
 */
export type AssignmentMode = 'trainer' | 'exam' | 'simulation'

export interface AssignmentCreate {
  test_template_id: number
  group_id?: number
  student_id?: string
  start_time?: string | null
  soft_deadline?: string | null
  deadline?: string | null
  /** Длительность в минутах; null — без ограничения. Дефолта по предмету нет. */
  duration_minutes?: number | null
  max_attempts?: number | null
  show_answers?: boolean
  show_solution?: boolean
  solution_from_attempt?: number
  show_review?: boolean
  allow_resubmit_part2?: boolean
  mode?: AssignmentMode
  full_simulation?: boolean
  show_intro?: boolean
}

/** Массовое назначение одного варианта нескольким целям. */
export interface AssignmentBulkCreate {
  test_template_id: number
  group_ids?: number[]
  student_ids?: string[]
  start_time?: string | null
  soft_deadline?: string | null
  deadline?: string | null
  /** Длительность в минутах; null — без ограничения. Дефолта по предмету нет. */
  duration_minutes?: number | null
  max_attempts?: number | null
  show_answers?: boolean
  show_solution?: boolean
  solution_from_attempt?: number
  show_review?: boolean
  allow_resubmit_part2?: boolean
  mode?: AssignmentMode
  full_simulation?: boolean
  show_intro?: boolean
}

export interface AssignmentBulkResponse {
  count: number
  assignments: AssignmentResponse[]
}

export interface AssignmentUpdate {
  start_time?: string | null
  soft_deadline?: string | null
  deadline?: string | null
  /** Длительность в минутах; null — без ограничения. Дефолта по предмету нет. */
  duration_minutes?: number | null
  max_attempts?: number | null
  show_answers?: boolean
  show_solution?: boolean
  solution_from_attempt?: number
  show_review?: boolean
  allow_resubmit_part2?: boolean
  mode?: AssignmentMode
  full_simulation?: boolean
  show_intro?: boolean
}

export interface AttemptFile {
  id: string
  name: string
  relative_url: string
}

export interface AttemptTask {
  order: number
  task_id: string
  number: number
  text: string
  files: AttemptFile[]
  /** Сохранённый ранее ответ (при возобновлении попытки), иначе пусто. */
  user_answer?: string
  /** Статус проверки сохранённого ответа (только режим тренажёра). */
  status?: AnswerStatus | null
  /** Часть экзамена: 1 — краткий ответ, 2 — развёрнутый. */
  part?: number
  /** Тип ответа — какой виджет рисовать (matching, multi_select, …). */
  answer_type?: string
  answer_spec?: Record<string, unknown> | null
  /** Общее условие группы заданий (текст источника и т.п.). */
  stimulus?: StimulusPreview | null
  /** Структурированный ответ Части 2 (подполя, план). */
  payload?: Record<string, unknown> | null
  /** Дополнительные каналы сдачи (docs/student-submissions.md). */
  submission_config?: SubmissionConfig | null
  comment?: string | null
  code?: string | null
  code_language?: string | null
  attachments?: AnswerAttachment[]
}

export interface StartedAttempt {
  attempt_id: string
  assignment_id?: number | null
  test_template_id?: number
  mode?: AssignmentMode
  /** Порядковый номер попытки по этому назначению (1, 2, …). */
  attempt_number?: number
  started_at: string
  /** true, если попытка была возобновлена, а не создана заново. */
  resumed?: boolean
  /** Номер бланка регистрации (полная имитация станции КЕГЭ). */
  registration_blank_number?: string | null
  tasks: AttemptTask[]
}

export interface AttemptSubmitItem {
  task_id: string
  user_answer: string
  payload?: Record<string, unknown> | null
  comment?: string | null
  code?: string | null
  code_language?: string | null
}

export interface AttemptResult {
  message: string
  attempt_id: string
  correct_answers: number
  partial_answers?: number
  total_tasks: number
  score: number | null
  max_score?: number
  /** Тестовый балл по шкале перевода (ТЗ, раздел 12); null — шкалы нет. */
  test_score?: number | null
  finished_at: string
  /** Контрольная сумма (КЕГЭ), формат xx-xx-xx-xx-xx. */
  checksum?: string | null
}

/** Результат проверки одного задания в режиме тренажёра. */
export interface CheckAnswerResult {
  task_id: string
  status: AnswerStatus
  is_correct: boolean
  points: number
  max_points: number
  correct_key: string | null
  attempt_score: number
  solve_text?: string | null
}

export type AnswerStatus = 'correct' | 'partial' | 'incorrect' | 'на_проверке'

/** Статус ручной проверки попытки (ТЗ, раздел 11). */
export type AttemptReviewStatus = 'awaiting_review' | 'reviewed'

/** Баллы по одному критерию рубрики (результат проверки). */
export interface ReviewCriterionScore {
  id: string
  criterion_id: string | null
  criterion_code?: string | null
  criterion_title?: string | null
  max_points: number
  points: number
  /** Сумма снятых баллов по замечаниям совпадает с максимумом минус балл. */
  deducted?: number
  /** Признак согласованности журнала замечаний с баллами критерия. */
  reconciled?: boolean
  /** Отмеченные элементы эталона (checklist): индексы в `elements`. */
  checked_elements?: number[]
}

/** Комментарий и/или снятие баллов к выделенному фрагменту. */
export interface ReviewAnnotation {
  id: string
  criterion_id: string | null
  criterion_title?: string | null
  element_index?: number | null
  element_label?: string | null
  /** Сколько баллов снято замечанием (положительное число). */
  points_delta: number
  reason?: string | null
  comment?: string | null
  /** Подпись подполя ответа, к которому относится фрагмент. */
  field?: string | null
  start?: number | null
  end?: number | null
  quote?: string | null
  /** Цитата больше не совпадает с текущим текстом ответа. Не подсвечивается. */
  quote_stale?: boolean
  /** Привязка к изображению-вложению ответа (рамка в нормализованных координатах). */
  attachment_id?: string | null
  image_x?: number | null
  image_y?: number | null
  image_width?: number | null
  image_height?: number | null
}

/** Проверка ответа (черновик или завершённая). */
export interface ReviewResult {
  id: string
  status: 'draft' | 'done'
  total_score: number | null
  comment?: string | null
  reviewer_id?: string | null
  completed_at?: string | null
  reopen_count?: number
  /** Optimistic-locking версия проверки. */
  version?: number
  criterion_scores: ReviewCriterionScore[]
  annotations: ReviewAnnotation[]
  events?: ReviewEvent[]
}

export interface ReviewEvent {
  id: string
  event_type: string
  actor_id?: string | null
  annotation_id?: string | null
  payload?: Record<string, unknown> | null
  created_at: string
}

export interface ReviewHistoryResponse {
  total: number
  limit: number
  offset: number
  items: ReviewEvent[]
}

export interface AttemptTaskDetail {
  task_id: string
  order: number
  number: number
  exam_number?: number | null
  text: string
  key: string | null
  user_answer: string | null
  is_correct: boolean | null
  status: AnswerStatus | null
  points: number | null
  max_points: number
  files: AttemptFile[]
  part?: number
  answer_type?: string
  answer_spec?: Record<string, unknown> | null
  stimulus?: StimulusPreview | null
  /** Структурированный ответ Части 2 (подполя, план). */
  payload?: Record<string, unknown> | null
  /** Дополнительные каналы сдачи (docs/student-submissions.md). */
  comment?: string | null
  code?: string | null
  code_language?: string | null
  attachments?: AnswerAttachment[]
  submission_config?: SubmissionConfig | null
  /** Результат ручной проверки Части 2 (ТЗ, 10.4). */
  review?: ReviewResult | null
  /** Эталонный ответ рубрики (показывается при `show_answers`). */
  reference_answer?: string | null
  /** Авторское решение (показывается при `show_solution` и нужной попытке). */
  solve_text?: string | null
}

export interface AttemptDetail {
  attempt_id: string
  assignment_id: number | null
  test_template_id: number
  is_finished: boolean
  score: number | null
  /** Тестовый балл по шкале перевода (ТЗ, раздел 12); null — шкалы нет. */
  test_score?: number | null
  correct_answers: number
  partial_answers?: number
  total_tasks: number
  max_score?: number
  answers_revealed: boolean
  /** Разрешено ли показывать авторские решения в этой попытке. */
  solutions_revealed?: boolean
  review_revealed?: boolean
  review_status?: AttemptReviewStatus | null
  /** Номер этой попытки по назначению. */
  attempt_number?: number
  /** С какой попытки назначение разрешает решение. */
  solution_from_attempt?: number
  started_at: string
  finished_at: string | null
  /** Контрольная сумма (КЕГЭ), формат xx-xx-xx-xx-xx. */
  checksum?: string | null
  /** Номер бланка регистрации (полная имитация станции КЕГЭ). */
  registration_blank_number?: string | null
  tasks: AttemptTaskDetail[]
}

export interface AttemptSummary {
  attempt_id: string
  assignment_id: number | null
  test_template_id: number
  variant_title: string | null
  mode: AssignmentMode | null
  /** Порядковый номер попытки по назначению. */
  attempt_number?: number
  is_finished: boolean
  score: number | null
  max_score: number | null
  /** Тестовый балл по шкале перевода (ТЗ, раздел 12); null — шкалы нет. */
  test_score?: number | null
  /** Разрешено дописывать/переписывать ответы Части 2 после сдачи (ТЗ, 11). */
  allow_resubmit_part2?: boolean
  review_status?: AttemptReviewStatus | null
  started_at: string
  finished_at: string | null
  /** Контрольная сумма (КЕГЭ), формат xx-xx-xx-xx-xx. */
  checksum?: string | null
}

/** Строка очереди проверки: Часть 2 и ответы Части 1 для комментария (ТЗ, раздел 10.1). */
export interface ReviewQueueItem {
  answer_id: string
  attempt_id: string
  assignment_id: number | null
  test_template_id: number
  variant_title: string | null
  student_id: string
  student_username: string | null
  group_id: number | null
  group_name: string | null
  task_id: string
  task_number: number
  order: number
  part: number
  subject: string | null
  max_score: number
  answered_at: string | null
  submitted_at: string | null
  review_status: 'none' | 'draft' | 'done'
  has_attachments?: boolean
  has_code?: boolean
  has_comment?: boolean
  waiting_hours?: number
}

export interface ReviewQueueResponse {
  total: number
  pending: number
  reviewed: number
  pending_part2?: number
  reviewed_part2?: number
  part1_comments?: number
  items: ReviewQueueItem[]
}

/** Условие задания на экране проверки. */
export interface ReviewTaskInfo {
  task_id: string
  order: number
  number: number
  part: number
  exam_number?: number | null
  answer_type: string
  answer_spec?: Record<string, unknown> | null
  text: string
  /** Правильный ответ и авторское решение доступны только teacher/admin. */
  key?: string | null
  solve_text?: string | null
  stimulus?: StimulusPreview | null
  files: AttemptFile[]
  max_score: number
}

/** Ответ ученика на экране проверки. */
export interface ReviewAnswerInfo {
  payload?: Record<string, unknown> | null
  user_answer?: string | null
  answered_at?: string | null
  comment?: string | null
  code?: string | null
  code_language?: string | null
  attachments?: AnswerAttachment[]
  status?: 'correct' | 'partial' | 'incorrect' | 'на_проверке'
  points?: number
  max_points?: number
}

/** Полное состояние экрана проверки (ТЗ, раздел 10.2). */
export interface ReviewDetail {
  answer_id: string
  attempt_id: string
  assignment_id: number | null
  test_template_id: number
  variant_title: string | null
  student_id: string
  student_username: string | null
  show_review: boolean
  task: ReviewTaskInfo
  answer: ReviewAnswerInfo
  rubric: RubricResponse
  review: ReviewResult | null
}

export interface ReviewCriterionScorePayload {
  criterion_id?: string | null
  criterion_code?: string | null
  criterion_title?: string | null
  max_points: number
  points: number
  /** Отмеченные элементы эталона (checklist): индексы в `elements`. */
  checked_elements?: number[]
}

export interface ReviewAnnotationPayload {
  /** ID существующего замечания: backend обновляет его, не создавая дубль. */
  id?: string | null
  criterion_id?: string | null
  criterion_title?: string | null
  element_index?: number | null
  element_label?: string | null
  points_delta: number
  reason?: string | null
  comment?: string | null
  field?: string | null
  start?: number | null
  end?: number | null
  quote?: string | null
  quote_stale?: boolean
  attachment_id?: string | null
  image_x?: number | null
  image_y?: number | null
  image_width?: number | null
  image_height?: number | null
  version?: number
}

export interface ReviewSavePayload {
  comment?: string | null
  criterion_scores: ReviewCriterionScorePayload[]
  annotations?: ReviewAnnotationPayload[]
  answer_status?: 'correct' | 'partial' | 'incorrect' | null
  answer_points?: number | null
  allow_mismatch?: boolean
  version?: number
}

export interface NotificationItem {
  id: string
  kind: string
  title: string
  body: string | null
  entity_type: string | null
  entity_id: string | null
  read_at: string | null
  created_at: string
}

export interface NotificationListResponse {
  items: NotificationItem[]
  unread: number
}

export interface AnalyticsTaskMeta {
  order: number
  number: number
  max_points: number
  /** Ключ задания для подсказки в матрице аналитики. */
  correct_answer: string
}

export interface AnalyticsSubmission {
  row_key?: string
  key?: string
  id?: string
  attempt_id: string | null
  /** Последняя попытка ученика (для live-статуса); может отличаться от attempt_id. */
  live_attempt_id?: string | null
  latest_attempt_mode?: AssignmentMode | null
  latest_is_finished?: boolean
  latest_is_draft?: boolean
  latest_is_live_only?: boolean
  latest_stat_eligible?: boolean
  assignment_id: number
  assignment_group_id?: number | null
  group_id: number | null
  group_name: string | null
  student_id: string
  username: string
  mode: AssignmentMode | null
  score: number | null
  /** Максимум только оценённых заданий (pending и no_answer исключены). */
  graded_max_score?: number | null
  /** Тестовый балл по шкале перевода (ТЗ, раздел 12); null — шкалы нет. */
  test_score: number | null
  started_at: string | null
  finished_at: string | null
  is_finished: boolean
  is_draft?: boolean
  stat_eligible?: boolean
  is_live_only?: boolean
  has_attempt: boolean
  attempts_count: number
  period_attempts_count?: number
  selected_attempts_count?: number
  all_time_attempts_count?: number
  finished_attempts_count?: number
  draft_attempts_count?: number
  live_attempts_count?: number
  stat_eligible_attempts_count?: number
  finished_count?: number
  draft_count?: number
  live_count?: number
  stat_eligible_count?: number
  execution_time_minutes: number | null
  statuses: Record<string, AnswerStatus>
  /** Баллы по позициям варианта: заказ (order) → балл; null — нет оценки. */
  points: Record<string, number | null>
  /** Последний сохранённый ответ по позиции варианта (для незавершённых попыток). */
  answers: Record<string, string>
  status?: AnalyticsRowStatus
  result_status?: AnalyticsRowStatus
  live_status?: AnalyticsRowStatus
  /** Физический статус попытки (`finished_at`), отдельно от result/live. */
  physical_status?: AnalyticsRowStatus
  pending_count?: number
  raw_score_percent?: number | null
  cells?: Record<string, VariantOverviewCell>
}

export interface AssignmentAnalytics {
  assignment_id: number
  test_template_id: number
  variant_title: string | null
  mode: AssignmentMode
  group_id: number | null
  group_name?: string | null
  deadline: string | null
  max_score: number
  tasks: AnalyticsTaskMeta[]
  assigned_count?: number
  submissions_count: number
  submissions: AnalyticsSubmission[]
}

/** Аналитика по варианту (всем его назначениям): последняя попытка каждого ученика. */
export interface VariantAnalytics {
  test_template_id: number
  variant_title: string | null
  /** Выбранная группа или null, если показаны все группы. */
  group_id: number | null
  /** Режим, если он одинаков у всех назначений, иначе null. */
  mode: AssignmentMode | null
  max_score: number
  subject: string
  tasks: AnalyticsTaskMeta[]
  assigned_count: number
  submissions_count: number
  submissions: AnalyticsSubmission[]
}

/** Правило выбора попытки в разборе варианта (ТЗ №3, этап 1). */
export type AttemptRule = 'last_finished' | 'best_finished' | 'first_finished' | 'all'

/** Фильтр live-статуса строки в разборе варианта. */
export type AnalyticsStatusFilter = 'all' | 'not_started' | 'in_progress' | 'finished' | 'pending_review'

/** Фильтр режима назначений: control = exam + simulation, trainer отдельно. */
export type AnalyticsModeFilter = 'control' | 'exam' | 'simulation' | 'trainer' | 'all'

/** Статус ячейки матрицы «ученики × задания». */
export type AnalyticsCellStatus = AnswerStatus | 'no_answer'

/** Live-статус строки/ученика в срезе. */
export type AnalyticsRowStatus = 'not_started' | 'in_progress' | 'finished' | 'pending_review'

/** Область фильтра варианта: все назначения / назначение / группа / без группы / ученики. */
export type AnalyticsOverviewScope = 'all' | 'assignment' | 'group' | 'without_group' | 'students'

export interface VariantOverviewParams {
  assignmentId?: number
  groupId?: number
  withoutGroup?: boolean
  studentIds?: string[]
  attemptRule?: AttemptRule
  bestByTask?: boolean
  status?: AnalyticsStatusFilter
  mode?: AnalyticsModeFilter
  dateFrom?: string
  dateTo?: string
  page?: number
  pageSize?: number
}

export interface VariantOverviewContext {
  test_template_id: number
  variant_title: string | null
  subject: string
  assignment_id: number | null
  group_id: number | null
  without_group: boolean
  student_ids: string[]
  status: AnalyticsStatusFilter
  mode: AnalyticsModeFilter
  date_from: string | null
  date_to: string | null
}

export interface VariantOverviewDenominator {
  assignments_count: number
  students_count: number
  /** Legacy-сумма: все попытки периода для last/best/first, число строк для all. */
  attempts_count: number
  /** Все попытки учеников по назначениям в выбранном периоде. */
  period_attempts_count: number
  /** Сколько попыток реально выбрано в расчёт строк после status-фильтра. */
  selected_attempts_count: number
  /** Все попытки среза за всё время (не только выбранные правилом/периодом). */
  attempts_all_time_count?: number
  /** Физически завершённые попытки (finished_at есть). */
  finished_attempts_count?: number
  /** Черновики тренажёра (незавершённые, но stat-eligible). */
  draft_attempts_count?: number
  /** Live-only незавершённые exam/simulation (не входят в статистику). */
  live_attempts_count?: number
  /** Попытки в статистических метриках: завершённые + черновики тренажёра. */
  stat_eligible_attempts_count?: number
  finished_count?: number
  draft_count?: number
  live_count?: number
  stat_eligible_count?: number
  rows_count: number
  /** Строки, попавшие в расчёт tasks/mastery/distribution после status-фильтра. */
  metrics_rows_count?: number
}

export interface VariantOverviewFunnelStep {
  count: number
  total: number
}

export interface VariantOverviewFunnel {
  assigned: VariantOverviewFunnelStep
  started: VariantOverviewFunnelStep
  /** Live-статус: последняя попытка ученика ещё не завершена. */
  in_progress: VariantOverviewFunnelStep
  /** Физически завершённые строки. */
  finished: VariantOverviewFunnelStep
  /** Черновики тренажёра (учтены в статистике). */
  trainer_drafts: VariantOverviewFunnelStep
  /** Live-only незавершённые exam/simulation (не в зачёте). */
  live: VariantOverviewFunnelStep
  /** Строки/попытки, входящие в статистические метрики. */
  stat_eligible: VariantOverviewFunnelStep
  pending_review: VariantOverviewFunnelStep
  reviewed: VariantOverviewFunnelStep
}

export interface VariantOverviewTask {
  order: number
  number: number
  max_points: number
  correct_answer: string | null
  earned_points: number
  max_points_total: number
  raw_score_percent: number | null
  correct_count: number
  partial_count: number
  incorrect_count: number
  no_answer_count: number
  pending_count: number
  /** Оценка владения (mastery) — отдельно от raw_score_percent. */
  mastery_percent: number | null
}

export interface VariantOverviewCell {
  status: AnalyticsCellStatus
  points: number | null
  max_points: number
  /** Для best_by_task всегда null: агрегат не является реальной попыткой. */
  attempt_id: string | null
  answered_at: string | null
  answer: string | null
}

export interface VariantOverviewMatrixStudent {
  row_key: string
  student_id: string
  username: string
  group_id: number | null
  group_name: string | null
  /** Исходная группа назначения (в срезе «без группы» group_id/group_name = null). */
  assignment_group_id?: number | null
  assignment_id: number
  attempt_id: string | null
  /** Метаданные физически последней попытки: отличает trainer-черновик от live-only. */
  latest_attempt_mode?: AssignmentMode | null
  latest_is_finished?: boolean
  latest_is_draft?: boolean
  latest_is_live_only?: boolean
  latest_stat_eligible?: boolean
  /** Live-статус последней попытки (совпадает с `status`). */
  status: AnalyticsRowStatus
  /** Статус выбранной для оценки попытки (может быть pending_review у trainer-черновика). */
  result_status?: AnalyticsRowStatus
  live_status?: AnalyticsRowStatus
  /** Физический статус попытки (`finished_at`), отдельно от result/live. */
  physical_status?: AnalyticsRowStatus
  is_finished?: boolean
  stat_eligible?: boolean
  is_draft?: boolean
  is_live_only?: boolean
  attempts_count?: number
  period_attempts_count?: number
  selected_attempts_count?: number
  finished_attempts_count?: number
  draft_attempts_count?: number
  live_attempts_count?: number
  stat_eligible_attempts_count?: number
  /** Решено номеров варианта / всего номеров; может отсутствовать в старых ответах API. */
  solved_count?: number
  total_tasks_count?: number
}

export interface VariantOverviewMatrixTask {
  order: number
  number: number
  max_points: number
  correct_answer?: string | null
}

export interface VariantOverviewMatrix {
  students: VariantOverviewMatrixStudent[]
  tasks: VariantOverviewMatrixTask[]
  cells: Record<string, Record<string, VariantOverviewCell>>
}

export interface VariantOverviewDistributionBucket {
  bucket: string
  count: number
  total: number
}

export interface VariantOverviewDistribution {
  primary: VariantOverviewDistributionBucket[]
  test: VariantOverviewDistributionBucket[]
  total_finished: number
}

export interface VariantOverviewStudent {
  row_key: string
  student_id: string
  username: string
  group_id: number | null
  group_name: string | null
  assignment_id: number
  /** Исходная группа назначения (в срезе «без группы» group_id/group_name = null). */
  assignment_group_id?: number | null
  attempt_id: string | null
  /** Последняя попытка ученика; может отличаться от выбранной attempt_id. */
  live_attempt_id?: string | null
  /** Метаданные физически последней попытки: отличает trainer-черновик от live-only. */
  latest_attempt_mode?: AssignmentMode | null
  latest_is_finished?: boolean
  latest_is_draft?: boolean
  latest_is_live_only?: boolean
  latest_stat_eligible?: boolean
  attempts_count: number
  /** Все попытки ученика по назначению в выбранном периоде (включая незавершённые). */
  period_attempts_count: number
  /** Сколько попыток реально взято в расчёт строки. */
  selected_attempts_count: number
  all_time_attempts_count?: number
  /** Физически завершённые попытки строки. */
  finished_attempts_count: number
  /** Черновики тренажёра (учтены в статистике). */
  draft_attempts_count: number
  /** Live-only незавершённые exam/simulation (не в статистике). */
  live_attempts_count: number
  /** Попытки в статистике: завершённые + черновики тренажёра. */
  stat_eligible_attempts_count: number
  finished_count: number
  draft_count: number
  live_count: number
  stat_eligible_count: number
  /** Выбранная попытка входит в статистические метрики. */
  stat_eligible: boolean
  is_draft: boolean
  is_live_only: boolean
  is_finished: boolean
  score: number | null
  max_score: number
  /** Максимум оценённых заданий для raw-процента (pending исключён). */
  graded_max_score?: number | null
  raw_score_percent: number | null
  test_score: number | null
  execution_time_minutes: number | null
  /** Live-статус последней попытки (совпадает с `status`). */
  status: AnalyticsRowStatus
  /** Статус выбранной для оценки попытки (может отличаться от live при новой in_progress). */
  result_status?: AnalyticsRowStatus
  live_status?: AnalyticsRowStatus
  /** Физический статус попытки (`finished_at`), отдельно от result/live. */
  physical_status?: AnalyticsRowStatus
  /** Число ячеек/ответов строки на ручной проверке. */
  pending_count?: number
  started_at: string | null
  finished_at: string | null
}

export interface VariantOverviewPagination {
  page: number
  page_size: number
  total_rows: number
  total_pages: number
}

/** Основной контракт разбора варианта: GET /api/v1/analytics/variants/{id}/overview. */
export interface VariantOverviewResponse {
  context: VariantOverviewContext
  attempt_rule: AttemptRule
  best_by_task: boolean
  denominator: VariantOverviewDenominator
  funnel: VariantOverviewFunnel
  tasks: VariantOverviewTask[]
  matrix: VariantOverviewMatrix
  distribution: VariantOverviewDistribution
  students: VariantOverviewStudent[]
  pagination: VariantOverviewPagination
  test_template_id: number
  variant_title: string | null
  subject: string
  group_id: number | null
  mode: AssignmentMode | null
  max_score: number
  assigned_count: number
  submissions_count: number
  submissions: AnalyticsSubmission[]
}

/** Статистика по одному критерию Части 2 (ТЗ, раздел 12). */
export interface CriteriaStat {
  task_number: number
  criterion_code: string | null
  criterion_title: string | null
  max_points: number
  points: number
  loss: number
  loss_share_percent: number
  reviews_count: number
}

export interface CriteriaAnalytics {
  subject: string
  assignment_id: number | null
  test_template_id: number | null
  group_id: number | null
  reviews_count: number
  total_loss: number
  criteria: CriteriaStat[]
}

/** Срез по типовым причинам снятия баллов. */
export interface CriteriaReason {
  reason: string
  count: number
  points_delta: number
  share_percent: number
}

export interface CriteriaReasons {
  subject: string
  assignment_id: number | null
  test_template_id: number | null
  group_id: number | null
  total_annotations: number
  reasons: CriteriaReason[]
}

/** Баллы по критерию в одной проверке (динамика ученика). */
export interface StudentCriteriaPoint {
  criterion_code: string | null
  criterion_title: string | null
  max_points: number
  points: number
}

export interface StudentCriteriaEntry {
  attempt_id: string
  test_template_id: number
  variant_title: string | null
  subject: string
  finished_at: string | null
  score: number | null
  test_score: number | null
  criteria: StudentCriteriaPoint[]
}

export interface StudentCriteriaAnalytics {
  student_id: string
  username: string
  subject: string | null
  points: StudentCriteriaEntry[]
}

/** Одна попытка в карточке успеваемости ученика (ТЗ, раздел 12). */
export interface StudentAnalyticsAttempt {
  attempt_id: string
  test_template_id: number
  variant_title: string | null
  subject: string | null
  mode: AssignmentMode
  score: number | null
  test_score: number | null
  /** Максимум первичных баллов варианта. */
  max_score: number | null
  /** Время решения в минутах (только для физически завершённых попыток). */
  execution_time_minutes: number | null
  started_at: string
  finished_at: string | null
  is_finished: boolean
  is_draft: boolean
  stat_eligible: boolean
  is_live_only: boolean
  status: 'finished' | 'in_progress'
}

/** Группа ученика в сводке (только свои группы учителя). */
export interface AnalyticsStudentGroup {
  id: number
  name: string
}

/** Успеваемость ученика: все его попытки и средний первичный балл. */
export interface StudentAnalytics {
  student_id: string
  username: string
  groups: AnalyticsStudentGroup[]
  total_attempts: number
  finished_attempts: number
  stat_eligible_attempts_count: number
  draft_attempts_count: number
  live_attempts_count: number
  average_score: number
  average_test_score: number | null
  attempts: StudentAnalyticsAttempt[]
}

/** Строка сводки по ученикам для вкладки «Ученики». */
export interface AnalyticsStudentRow {
  student_id: string
  username: string
  is_active: boolean
  groups: AnalyticsStudentGroup[]
  attempts_count: number
  finished_attempts: number
  stat_eligible_attempts_count: number
  draft_attempts_count: number
  live_attempts_count: number
  variants_count: number
  average_score: number | null
  average_test_score: number | null
  average_execution_time_minutes: number | null
  last_score: number | null
  last_test_score: number | null
  last_activity: string | null
  subjects: string[]
}

export interface AnalyticsStudentsResponse {
  group_id: number | null
  subject: string | null
  students_count: number
  students: AnalyticsStudentRow[]
}

/** Индивидуальный журнал ученика (/students/{id}/journal). */
export interface StudentJournalResult {
  attempt_id: string
  assignment_id: number | null
  date: string
  subject: string
  variant: { id: number, title: string | null }
  score: number | null
  finished: boolean
  is_finished?: boolean
  mode?: AssignmentMode
  status?: 'finished' | 'in_progress' | 'not_started'
  is_draft?: boolean
  stat_eligible?: boolean
  is_live_only?: boolean
}
export interface StudentJournalTaskNumber {
  number: number
  solved: number
  correct: number
  total: number
  correct_share: number
  /** Опционально: старые публичные снимки отчёта могли быть созданы до появления поля. */
  pending_count?: number
}
export interface StudentJournalTaskActivity {
  date: string
  number: number
  answer_type: string
  solved: number
  correct: number
  total: number
  pending_count?: number
}
export interface StudentJournalDuration {
  attempt_id: string
  seconds: number
}
export interface StudentJournalHomework {
  id: number
  occurrence_start: string
  assigned: boolean
  submitted: boolean
  on_time: boolean
  total_tasks?: number
  solved_tasks?: number
  score: number | null
  mode?: AssignmentMode
  finished?: boolean
  is_finished?: boolean
  status?: 'finished' | 'in_progress' | 'not_started'
  is_draft?: boolean
  stat_eligible?: boolean
  is_live_only?: boolean
}
export interface StudentJournalAttendance {
  calendar_event_id: number
  occurrence_start: string
  attendance: 'present' | 'absent' | 'late' | 'excused' | 'sick' | 'not_marked'
  grade: number | null
}
export interface StudentJournalDynamicsPoint {
  date: string
  score: number | null
  attempt_id?: string
  mode?: AssignmentMode
  finished?: boolean
  is_finished?: boolean
  status?: 'finished' | 'in_progress' | 'not_started'
  stat_eligible?: boolean
}
/** Дневные счётчики по всем попыткам периода (включая незавершённые live-only). */
export interface StudentJournalDailyDynamicsPoint {
  date: string
  tasks_solved: number
  tasks_correct: number
}

export interface StudentJournal {
  results: StudentJournalResult[]
  task_numbers: StudentJournalTaskNumber[]
  task_activity?: StudentJournalTaskActivity[]
  dynamics: StudentJournalDynamicsPoint[]
  /** Необязательное: старые snapshots/ответы могли не содержать поле. */
  daily_dynamics?: StudentJournalDailyDynamicsPoint[]
  homework: StudentJournalHomework[]
  durations: StudentJournalDuration[]
  attendance: StudentJournalAttendance[]
  lesson_work: {
    records: StudentJournalAttendance[]
    scale: { min: number, max: number }
    /** Каноническое имя (backend). */
    grade_columns?: JournalGradeColumn[]
    grade_cells?: JournalGradeCell[]
    /** Алиасы для обратной совместимости со старыми снапшотами. */
    columns?: JournalGradeColumn[]
    cells?: JournalGradeCell[]
    assignment_results?: JournalAssignmentResult[]
  }
  parent_message: string | null
}
export type JournalSection = 'results' | 'task_numbers' | 'dynamics' | 'homework'
  | 'durations' | 'attendance' | 'lesson_work' | 'lesson_grades' | 'parent_message'
export interface StudentReportListItem {
  id: string
  period_from: string
  period_to: string
  expires_at: string | null
  revoked_at: string | null
  hidden_at?: string | null
  sections_visibility?: Partial<Record<JournalSection, boolean>>
  created_at?: string | null
}
export interface StudentReportCreate {
  period_from?: string
  period_to?: string
  expires_at?: string | null
  sections_visibility: Partial<Record<JournalSection, boolean>>
}
export interface StudentReportCreated {
  id: string
  token: string
  expires_at: string | null
}
export interface StudentPublicReport {
  student: { id: string }
  period: { from: string, to: string }
  comparison_period: { from: string, to: string }
  generated_at: string
  visibility: Record<JournalSection, boolean>
  comparison?: Partial<StudentJournal>
  scale?: { min: number, max: number }
  results?: StudentJournalResult[]
  task_numbers?: StudentJournalTaskNumber[]
  dynamics?: StudentJournalDynamicsPoint[]
  daily_dynamics?: StudentJournalDailyDynamicsPoint[]
  homework?: StudentJournalHomework[]
  durations?: StudentJournalDuration[]
  attendance?: StudentJournalAttendance[]
  lesson_work?: StudentJournal['lesson_work']
  parent_message?: string | null
}

/** Агрегат по одному номеру задания в решениях ученика. */
export interface StudentTaskStat {
  subject: string
  task_number: number
  total_answers: number
  correct_answers: number
  partial_answers: number
  incorrect_answers: number
  pending_answers: number
  success_rate_percent: number
  points_earned: number
  points_max: number
  score_ratio_percent: number
}

export interface StudentTasksAnalytics {
  student_id: string
  username: string
  subject: string | null
  total_answers: number
  correct_answers: number
  partial_answers: number
  incorrect_answers: number
  pending_answers: number
  tasks: StudentTaskStat[]
}

/** Строка шкалы перевода: первичный балл → тестовый балл. */
export interface ScoreScaleRow {
  primary_score: number
  test_score: number
}

export interface ScoreScale {
  subject: string
  year: number
  max_primary_score: number | null
  rows: ScoreScaleRow[]
}

export interface ScoreScaleConvert {
  subject: string
  year: number
  primary_score: number
  test_score: number | null
}

export type StudentCategory = 'regular' | 'private'
export type StudentPaymentType = 'per_lesson' | 'subscription' | 'private_group'

export interface StudentSource {
  id: number
  name: string
  note: string | null
  created_by_id: string | null
  created_at: string
}

export interface StudentSourceCreate {
  name: string
  note?: string | null
}

export interface StudentProfile {
  student_id: string
  username: string
  source_id: number | null
  source: StudentSource | null
  source_note: string | null
  category: StudentCategory
  private_basis: string | null
  payment_type: StudentPaymentType | null
  payment_note: string | null
  private_group_id: number | null
  private_group_name: string | null
  created_at: string | null
  updated_at: string | null
}

export interface StudentProfileUpdate {
  source_id?: number | null
  source_note?: string | null
  category: StudentCategory
  private_basis?: string | null
  payment_type?: StudentPaymentType | null
  payment_note?: string | null
  private_group_id?: number | null
}

export interface StudentCredentials {
  id: string
  username: string
  is_active: boolean
  must_change_password: boolean
  category: StudentCategory
  payment_type: StudentPaymentType | null
  source_name: string | null
  private_group_id: number | null
}

export interface StudentCredentialsList {
  total: number
  items: StudentCredentials[]
}

/** Универсальный ответ backend'а на действия вида «удалено/добавлено». */
export interface MessageResponse {
  message: string
  [key: string]: unknown
}

export interface DeleteUserResponse {
  message: string
  deleted: boolean
  is_active: boolean
}

export interface PasswordPolicy {
  length: number
  digits: boolean
  lowercase: boolean
  uppercase: boolean
  symbols: boolean
}

export interface UserCreate {
  username: string
  password?: string
  role: RoleName
  generate_password: boolean
  password_policy?: PasswordPolicy
  /** Предметы учителя (только для роли teacher): список кодов (Этап 1). */
  subjects?: string[] | null
}

export interface BulkStudent {
  username: string
  password?: string
}

export interface BulkCreateStudents {
  students: BulkStudent[]
  role: RoleName
  generate_password: boolean
  password_policy?: PasswordPolicy
}

export interface BulkCreatedItem {
  id: string
  username: string
  role: string
  password: string | null
}

export interface BulkCreateResponse {
  created_count: number
  items: BulkCreatedItem[]
}

export interface UserUpdate {
  username?: string
  role?: RoleName
  is_active?: boolean
  password?: string
}

/** Пара «логин + пароль», которую учитель передаёт ученику. */
export interface CredentialPair {
  username: string
  password: string | null
}

export const defaultPasswordPolicy: PasswordPolicy = {
  length: 10,
  digits: true,
  lowercase: true,
  uppercase: true,
  symbols: false
}

/** Уровень доверия к оценке номера (по объёму данных). */
export type MasteryConfidence = 'low' | 'medium' | 'high'

/** Строка отчёта «успешность по номерам заданий». */
export interface TaskMasteryNumber {
  task_number: number
  samples: number
  effective_samples: number
  correct: number
  partial: number
  incorrect: number
  pending: number
  raw_success_percent: number | null
  score_ratio_percent: number | null
  baseline_percent: number | null
  mastery_percent: number
  delta_percent: number
  confidence: MasteryConfidence
  wilson_interval: [number | null, number | null]
  trend_percent: number | null
  last_activity: string | null
  weak_students: TaskMasteryStudent[]
}

export interface TaskMasteryStudent {
  student_id: string
  username: string
  samples: number
  mastery_percent: number
  delta_percent: number
  confidence: MasteryConfidence
}

export interface TaskMasteryResponse {
  subject: string
  scope: {
    kind: 'subject' | 'group' | 'student'
    group_id: number | null
    student_id: string | null
    student_username: string | null
  }
  filters: {
    date_from: string | null
    date_to: string | null
    modes: string[]
    include_drafts: boolean
    attempt_rule?: 'all' | AttemptRule
    prior_strength: number
    half_life_days: number
  }
  totals: {
    students: number
    answers: number
    pending_answers: number
  }
  numbers: TaskMasteryNumber[]
}

/** Параметры запроса отчёта по номерам заданий. */
export interface TaskMasteryParams {
  subject: string
  scope: 'subject' | 'group' | 'student'
  groupId?: number
  studentId?: string
  dateFrom?: string
  dateTo?: string
  modes?: string[]
  includeDrafts?: boolean
  attemptRule?: 'all' | AttemptRule
}

// --- Динамика (ТЗ №3, этап 2): GET /api/v1/analytics/dynamics ---
//
// Фактический контракт backend (`build_dynamics_report`). Каждая точка `attempts[]` —
// реальная stat-eligible попытка (завершённая или черновик тренажёра); пересдачи одного варианта связываются ключом серии
// `(student_id, subject, test_template_id)` независимо от `assignment_id`, поэтому
// `assignment_id` сохраняется в каждой точке. `attempt_rule` только отмечает
// выбранные точки (`selected_by_rule`), а агрегаты считаются суммами баллов.

/** Область динамики: один ученик или группа (взаимоисключающие). */
export type DynamicsScope = 'student' | 'group'

/** Гранулярность групповой динамики по времени (UTC): день или ISO-неделя (пн). */
export type DynamicsPeriodGranularity = 'day' | 'week'

/** Параметры запроса динамики. */
export interface DynamicsParams {
  subject: string
  studentId?: string
  groupId?: number
  testTemplateId?: number
  assignmentId?: number
  mode?: AnalyticsModeFilter
  attemptRule?: AttemptRule
  dateFrom?: string
  dateTo?: string
  /** Только для области «группа»: день (по умолчанию) или неделя. */
  periodGranularity?: DynamicsPeriodGranularity
}

/** Контекст выполненного запроса: какие фильтры реально применены. */
export interface DynamicsContext {
  subject: string
  test_template_id: number | null
  variant_title: string | null
  student_id: string | null
  group_id: number | null
  assignment_id: number | null
  /** Запрошенный фильтр режима (`control` = exam + simulation). */
  mode: AnalyticsModeFilter
  /** Раскрытие фильтра в режимы назначений. */
  modes: AssignmentMode[]
  attempt_rule: AttemptRule
  date_from: string | null
  date_to: string | null
  /** Гранулярность групповой time-series, фактически применённая backend. */
  period_granularity?: DynamicsPeriodGranularity
  /** Формат ключа серии, например `student_id:subject:test_template_id`. */
  series_key_format: string
}

/** Знаменатели динамики: кого и сколько посчитали, что осталось на проверке. */
export interface DynamicsDenominator {
  /** Stat-eligible точки среза (завершённые + черновики тренажёра), по одной на точку линии. */
  attempts_count: number
  /** Физически завершённые попытки периода. */
  finished_attempts_count?: number
  /** Черновики тренажёра периода (учтены в статистике). */
  trainer_draft_attempts_count?: number
  /** Live-only незавершённые exam/simulation периода (не в зачёте). */
  live_attempts_count?: number
  /** Попытки периода в статистике: завершённые + черновики тренажёра. */
  stat_eligible_attempts_count?: number
  finished_count?: number
  draft_count?: number
  live_count?: number
  stat_eligible_count?: number
  /** Попытки, выбранные правилом `attempt_rule` для метрик. */
  selected_attempts_count: number
  /** Число серий пересдач (ученик + предмет + вариант). */
  series_count: number
  students_count: number
  variants_count: number
  /** Наблюдений в graded-знаменателе (pending исключён). */
  graded_observations: number
  /** Наблюдений на проверке: не входят в graded-знаменатель. */
  pending_observations: number
  /** Число периодов group_time_series (включая пустые). */
  periods_count?: number
}

/** Точка линии: одна реальная stat-eligible попытка (завершённая или черновик тренажёра). */
export interface DynamicsAttemptPoint {
  attempt_id: string
  /** Ключ серии `(student_id, subject, test_template_id)`. */
  series_key: string
  student_id: string
  username: string
  assignment_id: number | null
  assignment_group_id: number | null
  group_name: string | null
  test_template_id: number
  variant_title: string | null
  subject: string
  mode: AssignmentMode | null
  attempt_number: number | null
  started_at: string | null
  finished_at: string | null
  /** Завершённость физическая (`finished_at` есть); trainer-черновик может быть stat-eligible. */
  is_finished: boolean
  is_draft: boolean
  status: 'finished' | 'in_progress'
  stat_eligible: boolean
  execution_time_minutes: number | null
  /** Набранные баллы по оценённым заданиям. */
  score: number
  /** Максимум оценённых заданий: pending исключён. */
  graded_max_score: number
  /** Максимум варианта. */
  max_score: number | null
  /** Сырой процент набранных баллов; отдельно от mastery. */
  raw_score_percent: number | null
  graded_count: number
  pending_count: number
  /** Правило выбора попытки отметило точку как выбранную. */
  selected_by_rule: boolean
}

/** Показатель одного ученика внутри групповой серии варианта. */
export interface DynamicsGroupSeriesStudent {
  student_id: string
  username: string
  attempts_count: number
  score: number
  graded_max_score: number
  graded_count: number
  pending_count: number
  raw_score_percent: number | null
}

/** Агрегат группы по одному варианту: считается по показателям учеников. */
export interface DynamicsGroupSeriesRow {
  test_template_id: number
  variant_title: string | null
  attempts_count: number
  /** Ученики с оценёнными попытками — знаменатель avg_student_raw_score_percent. */
  students_count: number
  /** Все ученики с выбранными попытками варианта, включая только pending. */
  participants_count: number
  first_finished_at: string | null
  last_finished_at: string | null
  earned_points: number
  max_points_total: number
  /** Сырой процент по сумме баллов всех выбранных попыток. */
  raw_score_percent: number | null
  /** Средний сырой процент по ученикам (каждый ученик весит одинаково). */
  avg_student_raw_score_percent: number | null
  pending_count: number
  students: DynamicsGroupSeriesStudent[]
}

/** Групповой агрегат: ключ области, подпись, метрика линии и серии по вариантам. */
export interface DynamicsGroupSeries {
  key: string
  title: string | null
  /** Метрика линии агрегата, выбранная backend. */
  metric: 'avg_student_raw_score_percent'
  attempts_count: number
  /** Ученики с оценёнными попытками — знаменатель среднего по ученикам. */
  students_count: number
  /** Все ученики с выбранными попытками, включая только pending. */
  participants_count: number
  series: DynamicsGroupSeriesRow[]
}

/**
 * Строка тепловой карты заданий.
 *
 * Ключ `key` = `subject:test_template_id:task_id:position`, поэтому одинаковые
 * номера из разных вариантов и предметов не сливаются, а повтор задания в одном
 * варианте различается позицией. `number` — номер для подписи.
 */
export interface DynamicsHeatmapTask {
  key: string
  subject: string
  test_template_id: number
  variant_title: string | null
  task_id: string
  position: number
  number: number
  max_points: number
  earned_points: number
  max_points_total: number
  raw_score_percent: number | null
  /** Оценка владения — отдельно от raw_score_percent. */
  mastery_percent: number | null
  pending_count: number
  /** Наблюдений в graded-знаменателе (без pending). */
  graded_count: number
  no_answer_count: number
  correct_count: number
  partial_count: number
  incorrect_count: number
  students_count: number
  attempts_count: number
}

export interface DynamicsTaskHeatmap {
  key_format: string
  graded_observations: number
  pending_observations: number
  tasks: DynamicsHeatmapTask[]
}

/**
 * Точка групповой time-series за период (UTC).
 *
 * Периоды идут подряд без пропуска пустых: у пустого периода `started = 0`,
 * `completed = 0`, `attempts = 0`, `students_count = 0`,
 * `participants_count = 0`, а `avg_score` и `completion_rate` равны `null`.
 *
 * Формулы backend (`build_dynamics_report`):
 * - `completion_rate` = `completed / started * 100` (округление 1 знак), где
 *   `started`/`completed` считаются по попыткам, начатым в периоде, правило
 *   `attempt_rule` не применяется;
 * - `attempts` — stat-eligible попытки (завершённые + черновики тренажёра),
 *   выбранные правилом `attempt_rule`;
 * - `students_count` — ученики с оценёнными (`graded_count > 0`) выбранными
 *   попытками периода — знаменатель `avg_score`;
 * - `participants_count` — все участники периода с выбранными попытками,
 *   включая учеников только с `на_проверке` (в знаменатель `avg_score` не входят);
 * - `avg_score` = среднее по ученикам от их сырого процента за период
 *   (`sum(earned) / sum(graded max) * 100`), каждый ученик весит одинаково.
 */
export interface DynamicsGroupTimePoint {
  /** Начало периода: день UTC или понедельник ISO-недели (YYYY-MM-DD). */
  period_start: string
  /** Начало следующего периода (исключительная граница, YYYY-MM-DD). */
  period_end: string
  /** Начатые попытки периода (знаменатель completion_rate). */
  started: number
  /** Физически завершённые попытки периода (числитель completion_rate). */
  completed: number
  /** Черновики тренажёра периода (учтены в статистике). */
  trainer_drafts: number
  /** Live-only незавершённые exam/simulation периода (не входят в статистику). */
  live: number
  /** Попытки периода в статистике: завершённые + черновики тренажёра. */
  stat_eligible: number
  /** `completed / started * 100` (0..100) или null без начатых попыток. */
  completion_rate: number | null
  /** Stat-eligible попытки, выбранные правилом `attempt_rule`. */
  attempts: number
  /** Выбранные попытки с оценёнными заданиями (основа avg_score). */
  scored_attempts: number
  /** Ученики с оценёнными выбранными попытками периода — знаменатель avg_score. */
  students_count: number
  /** Все участники периода с выбранными попытками, включая только pending. */
  participants_count: number
  /** Средний по ученикам сырой процент (0..100) или null без оценённых. */
  avg_score: number | null
}

/** Ответ GET /api/v1/analytics/dynamics. */
export interface DynamicsResponse {
  context: DynamicsContext
  /** Гранулярность групповой time-series, применённая backend. */
  period_granularity?: DynamicsPeriodGranularity
  denominator: DynamicsDenominator
  attempts: DynamicsAttemptPoint[]
  group_series: DynamicsGroupSeries
  /** Групповая time-series по периодам (пустые периоды включены). */
  group_time_series: DynamicsGroupTimePoint[]
  task_heatmap: DynamicsTaskHeatmap
}

// --- Кабинет репетитора (MVP): /api/v1/tutor/* --------------------------------
// Все даты — «наивный» UTC бэкенда; на клиенте форматируются через utils/datetime.

export type TutorTab = 'lessons' | 'payments' | 'packages' | 'homework' | 'settings'
export type TutorTargetKind = 'student' | 'group'
export type TutorBalanceType = 'individual' | 'group'
export type TutorValidityType = 'unlimited' | 'days' | 'months'
export type TutorExpiredPaymentPolicy = 'warning_only' | 'block_deduction' | 'ignore_in_balance'
export type TutorLessonType = 'репетиторское' | 'нерепетиторское'
export type TutorLessonStatus = 'запланировано' | 'проведено' | 'отменено' | 'неявка_поздняя_отмена'
export type TutorAttendanceStatus
  = | 'не отмечен'
    | 'был'
    | 'не был'
    | 'предупредил_уважительная_причина'
    | 'болеет'
    | 'present'
    | 'absent'
    | 'late'
    | 'excused'
    | 'sick'
    | 'not_marked'
export type TutorHomeworkStatus = 'задано' | 'сдано' | 'проверено'

/** Остаток цели: оплачено − списано; отрицательный остаток показывается как долг. */
export interface TutorBalance {
  paid: number
  deducted: number
  remaining: number
  debt: number
  teacher_id?: string
  student_id?: string | null
  group_id?: number | null
  /** Бэкенд может вернуть баланс как поле `balance` ответа. */
  balance?: TutorBalance
}

export interface TutorSettingsResponse {
  teacher_id: string
  expired_payment_policy: TutorExpiredPaymentPolicy
  deducting_statuses: TutorLessonStatus[]
}

export interface TutorSettingsUpdate {
  expired_payment_policy?: TutorExpiredPaymentPolicy
  deducting_statuses?: TutorLessonStatus[]
}

export interface TutorPackage {
  id: string
  teacher_id?: string
  name: string
  balance_type: TutorBalanceType
  lessons_count: number
  package_price: number | null
  participant_price: number | null
  duration_minutes: number | null
  validity_type: TutorValidityType
  validity_value: number | null
  is_active: boolean
  created_at?: string | null
  updated_at?: string | null
}

export interface TutorPackageCreate {
  name: string
  balance_type: TutorBalanceType
  lessons_count: number
  package_price?: number | null
  participant_price?: number | null
  duration_minutes?: number | null
  validity_type: TutorValidityType
  validity_value?: number | null
  is_active?: boolean
}

export type TutorPackageUpdate = Partial<TutorPackageCreate>

export interface TutorPayment {
  id: string
  teacher_id?: string
  student_id: string | null
  student_name?: string | null
  group_id: number | null
  group_name?: string | null
  package_id: string | null
  package_name?: string | null
  paid_at: string
  lessons_count: number
  amount: number | null
  valid_until: string | null
  comment: string | null
  /** Флаг бэкенда необязателен: срок можно проверить и по valid_until. */
  is_expired?: boolean
  created_at?: string | null
}

export interface TutorPaymentCreate {
  student_id?: string | null
  group_id?: number | null
  package_id?: string | null
  paid_at: string
  lessons_count: number
  amount?: number | null
  valid_until?: string | null
  comment?: string | null
}

export type TutorPaymentUpdate = Partial<TutorPaymentCreate>

export interface TutorLesson {
  id: string
  teacher_id?: string
  student_id: string | null
  student_name?: string | null
  group_id: number | null
  group_name?: string | null
  starts_at: string
  duration_minutes: number | null
  lesson_type: TutorLessonType
  status: TutorLessonStatus
  topic: string | null
  comment: string | null
  created_at?: string | null
  event_id?: number | null
  occurrence_start?: string | null
  recurrence_unit?: 'day' | 'week' | 'month' | null
}

export interface TutorLessonCreate {
  student_id?: string | null
  group_id?: number | null
  starts_at: string
  duration_minutes?: number | null
  lesson_type?: TutorLessonType
  status?: TutorLessonStatus
  topic?: string | null
  comment?: string | null
}

export type TutorLessonUpdate = Partial<TutorLessonCreate> & {
  occurrence_start?: string | null
  scope?: 'series' | 'occurrence'
}

export interface TutorAttendanceRecord {
  id?: string
  student_id: string
  student_name?: string | null
  attendance: TutorAttendanceStatus
  comment: string | null
}

/** Ответ attendance может быть массивом или объектом с полем items. */
export interface TutorAttendanceResponse {
  lesson_id?: string
  items: TutorAttendanceRecord[]
}

export interface TutorAttendanceBulkUpdate {
  items: Array<{
    student_id: string
    attendance: TutorAttendanceStatus
    comment?: string | null
  }>
}

/** Вложение к домашнему заданию (файл, до 20 МБ). */
export interface TutorHomeworkAttachment {
  id: string
  filename: string
  content_type: string
  size: number
  url: string
}

export interface TutorHomework {
  id: string
  teacher_id?: string
  student_id: string | null
  student_name?: string | null
  group_id: number | null
  group_name?: string | null
  lesson_id: string | null
  lesson_title?: string | null
  text: string
  assignment_id: number | null
  assignment_title?: string | null
  due_at: string | null
  status: TutorHomeworkStatus
  /** Комментарий в rich-text (HTML). */
  comment: string | null
  attachments?: TutorHomeworkAttachment[]
  created_at?: string | null
  event_id?: number | null
  occurrence_start?: string | null
  title?: string | null
}

export interface TutorHomeworkCreate {
  student_id?: string | null
  group_id?: number | null
  lesson_id?: string | null
  text: string
  assignment_id?: number | null
  due_at?: string | null
  status?: TutorHomeworkStatus
  /** Комментарий в rich-text (HTML). */
  comment?: string | null
  event_id?: number | null
  occurrence_start?: string | null
  title?: string | null
}

export type TutorHomeworkUpdate = Partial<TutorHomeworkCreate>

export interface TutorOverviewResponse {
  balance: TutorBalance
  lessons?: TutorLesson[]
  payments?: TutorPayment[]
  homework?: TutorHomework[]
  attendance?: TutorAttendanceRecord[]
}

export interface TutorStudentOverviewResponse extends TutorOverviewResponse {
  student_id?: string
  student_name?: string | null
}

export interface TutorGroupOverviewResponse extends TutorOverviewResponse {
  group_id?: number
  group_name?: string | null
  students?: GroupStudent[]
}

/** Фильтры хранятся на странице кабинета, чтобы не сбрасываться при смене вкладки. */
export interface TutorPeriodFilters {
  dateFrom: string
  dateTo: string
}

export interface TutorLessonsFilters extends TutorPeriodFilters {
  studentId: string
  groupId: number | null
  status: TutorLessonStatus | ''
  lessonType: TutorLessonType | ''
}

export interface TutorPaymentsFilters extends TutorPeriodFilters {
  studentId: string
  groupId: number | null
}

export interface TutorHomeworkFilters extends TutorPeriodFilters {
  studentId: string
  groupId: number | null
  status: TutorHomeworkStatus | ''
}
