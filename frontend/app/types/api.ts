// Типы ответов backend API (snake_case как в FastAPI-схемах).

export type RoleName = 'student' | 'teacher' | 'admin'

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

export interface GroupStudent {
  id: string
  username: string
}

export interface GroupDetailResponse extends GroupResponse {
  students: GroupStudent[]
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
}

/** Область видимости вариантов на вкладке «Варианты». */
export type VariantScope = 'shared' | 'personal'

export interface TaskFilePreview {
  id: string
  name: string
  relative_url: string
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
  files: TaskFilePreview[]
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
}

export interface ImportVariantResponse {
  test_template_id: number
  external_kim: number | null
  title: string
  tasks_count: number
  already_existed: boolean
}

export interface TaskUpdate {
  key?: string
  text?: string
  comment?: string
  solve_text?: string
  is_hidden?: boolean
}

export interface TaskResponse {
  id: string
  external_task_id: number
  number: number
  text: string
  key: string
  comment: string | null
  solve_text: string | null
  is_hidden: boolean
}

export interface DeleteVariantResponse {
  message: string
  variant_id: number
  deleted_attempts: number
}

export interface AssignmentResponse {
  id: number
  test_template_id: number
  variant_title: string | null
  group_id: number | null
  group_name: string | null
  student_id: string | null
  student_username: string | null
  assigned_by: string
  start_time: string | null
  deadline: string | null
  max_attempts: number | null
  show_answers: boolean
  mode: AssignmentMode
  created_at: string | null
}

/** Режим прохождения: тренажёр (проверка по заданиям) или проверочная (ответы в конце). */
export type AssignmentMode = 'trainer' | 'exam'

export interface AssignmentCreate {
  test_template_id: number
  group_id?: number
  student_id?: string
  start_time?: string | null
  deadline?: string | null
  max_attempts?: number | null
  show_answers?: boolean
  mode?: AssignmentMode
}

export interface AssignmentUpdate {
  start_time?: string | null
  deadline?: string | null
  max_attempts?: number | null
  show_answers?: boolean
  mode?: AssignmentMode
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
}

export interface StartedAttempt {
  attempt_id: string
  assignment_id?: number | null
  test_template_id?: number
  mode?: AssignmentMode
  started_at: string
  /** true, если попытка была возобновлена, а не создана заново. */
  resumed?: boolean
  tasks: AttemptTask[]
}

export interface AttemptSubmitItem {
  task_id: string
  user_answer: string
}

export interface AttemptResult {
  message: string
  attempt_id: string
  correct_answers: number
  partial_answers?: number
  total_tasks: number
  score: number | null
  max_score?: number
  finished_at: string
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
}

export type AnswerStatus = 'correct' | 'partial' | 'incorrect'

export interface AttemptTaskDetail {
  task_id: string
  order: number
  number: number
  text: string
  key: string | null
  user_answer: string | null
  is_correct: boolean | null
  status: AnswerStatus | null
  points: number | null
  max_points: number
  files: AttemptFile[]
}

export interface AttemptDetail {
  attempt_id: string
  assignment_id: number | null
  test_template_id: number
  is_finished: boolean
  score: number | null
  correct_answers: number
  partial_answers?: number
  total_tasks: number
  max_score?: number
  answers_revealed: boolean
  started_at: string
  finished_at: string | null
  tasks: AttemptTaskDetail[]
}

export interface AttemptSummary {
  attempt_id: string
  assignment_id: number | null
  test_template_id: number
  variant_title: string | null
  mode: 'trainer' | 'exam' | null
  is_finished: boolean
  score: number | null
  max_score: number | null
  started_at: string
  finished_at: string | null
}

export interface AnalyticsTaskMeta {
  order: number
  number: number
  max_points: number
}

export interface AnalyticsSubmission {
  attempt_id: string | null
  assignment_id: number
  group_id: number | null
  group_name: string | null
  student_id: string
  username: string
  mode: AssignmentMode
  score: number | null
  started_at: string | null
  finished_at: string | null
  is_finished: boolean
  has_attempt: boolean
  attempts_count: number
  execution_time_minutes: number | null
  statuses: Record<string, AnswerStatus>
}

export interface AssignmentAnalytics {
  assignment_id: number
  test_template_id: number
  variant_title: string | null
  mode: 'trainer' | 'exam'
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
  mode: 'trainer' | 'exam' | null
  max_score: number
  tasks: AnalyticsTaskMeta[]
  assigned_count: number
  submissions_count: number
  submissions: AnalyticsSubmission[]
}

export interface StudentCredentials {
  id: string
  username: string
  initial_password: string | null
  is_active: boolean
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
