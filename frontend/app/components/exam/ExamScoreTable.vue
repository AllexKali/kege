<script setup lang="ts">
import { computed } from 'vue'

import type { AttemptDetail, AttemptResult, AttemptTaskDetail } from '~/types/api'
import { formatAnswerLines } from '~/utils/answers'

/**
 * Итоговый экран станции КЕГЭ: первичный и тестовый баллы и таблица
 * ответов по каждому заданию (как на бланке результатов).
 */
const props = withDefaults(defineProps<{
  result: AttemptResult | null
  detail: AttemptDetail | null
  kimNumber?: string
  blankNumber?: string
  showAnswers?: boolean
  loading?: boolean
  fullSimulation?: boolean
}>(), {
  kimNumber: '',
  blankNumber: '',
  showAnswers: true,
  loading: false,
  fullSimulation: false
})

const emit = defineEmits<{ exit: [] }>()

const primaryScore = computed(() => {
  if (props.result?.score != null) {
    return props.result.score
  }
  if (props.detail?.score != null) {
    return props.detail.score
  }
  return 0
})

const maxPrimary = computed(() => {
  return props.result?.max_score
    ?? props.detail?.max_score
    ?? props.detail?.tasks.reduce((total, task) => total + task.max_points, 0)
    ?? props.result?.total_tasks
    ?? 0
})

const secondaryScore = computed(() => {
  return props.result?.test_score ?? props.detail?.test_score ?? null
})

const answeredCount = computed(() => {
  if (props.detail) {
    return props.detail.tasks.filter(task => (task.user_answer ?? '').trim() !== '').length
  }
  return props.result?.correct_answers ?? 0
})

const taskCount = computed(() => props.detail?.tasks.length ?? props.result?.total_tasks ?? 0)

const taskChunks = computed<AttemptTaskDetail[][]>(() => {
  const tasks = props.detail?.tasks ?? []
  return [tasks.slice(0, 18), tasks.slice(18)]
})

function taskPoints(task: AttemptTaskDetail): string {
  if (task.status === 'на_проверке' || task.points == null) {
    return '—'
  }
  return String(task.points)
}

function taskAnswer(task: AttemptTaskDetail): string {
  const text = formatAnswerLines(task.user_answer)
  return text || '—'
}

function taskKey(task: AttemptTaskDetail): string {
  return formatAnswerLines(task.key)
}

function statusClass(task: AttemptTaskDetail): string {
  switch (task.status) {
    case 'correct':
      return 'status-correct'
    case 'partial':
      return 'status-partial'
    case 'incorrect':
      return 'status-incorrect'
    case 'на_проверке':
      return 'status-pending'
    default:
      return ''
  }
}

function exit(): void {
  emit('exit')
}
</script>

<template>
  <div class="exam-result">
    <header class="result-header">
      <p class="result-header__title">
        Единый государственный экзамен
      </p>
      <p class="result-header__subtitle">
        Результаты экзамена
      </p>
    </header>

    <div class="result-content">
      <div class="result-card">
        <p class="kim-line">
          КИМ № {{ kimNumber || '—' }} БР № {{ blankNumber || '—' }}
        </p>
        <p class="answered-line">
          Дано ответов <strong>{{ answeredCount }}/{{ taskCount }}</strong>
        </p>
        <p
          v-if="result?.checksum"
          class="checksum-line"
        >
          Контрольная сумма: <strong>{{ result.checksum }}</strong>
        </p>
        <p
          v-if="fullSimulation && result?.checksum"
          class="checksum-hint"
        >
          Перенесите контрольную сумму на бумажный бланк.
        </p>

        <div class="summary">
          <div class="summary-left">
            <p class="summary-label">
              Результаты экзамена
            </p>
            <p class="summary-secondary">
              {{ secondaryScore ?? '—' }}/100
            </p>
            <p class="summary-primary">
              Первичный балл: {{ primaryScore }}/{{ maxPrimary }}
            </p>
          </div>

          <div class="summary-right">
            <div
              v-if="loading || !detail"
              class="result-loading"
            >
              <span class="spinner" />
              <span>Загружаем таблицу ответов…</span>
            </div>

            <div
              v-else
              class="result-tables"
            >
              <table
                v-for="(chunk, chunkIndex) in taskChunks"
                v-show="chunk.length"
                :key="chunkIndex"
                class="result-table"
              >
                <thead>
                  <tr>
                    <th>№</th>
                    <th>Балл</th>
                    <th>Ваш<br>ответ</th>
                    <th>Правильный<br>ответ</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="task in chunk"
                    :key="task.task_id"
                    :class="statusClass(task)"
                  >
                    <td class="cell-number">
                      {{ task.number }}
                    </td>
                    <td>{{ taskPoints(task) }}</td>
                    <td class="cell-answer">
                      {{ taskAnswer(task) }}
                    </td>
                    <td class="cell-answer">
                      <template v-if="showAnswers">
                        {{ taskKey(task) || '—' }}
                      </template>
                      <template v-else>
                        Ответ скрыт
                      </template>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <button
          type="button"
          class="exit-btn"
          @click="exit"
        >
          Завершить экзамен
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.exam-result {
  box-sizing: border-box;
  min-height: 100dvh;
  background: #f3f7fc;
  color: #1e325a;
}

.result-header {
  display: flex;
  align-items: center;
  gap: 20px;
  height: 60px;
  background: #1e325a;
  padding: 0 20px;
}

.result-header__title {
  margin: 0;
  color: #fff;
  font-size: 20px;
  font-weight: 300;
}

.result-header__subtitle {
  margin: 0;
  color: #a8c7f6;
  font-size: 14px;
}

.result-content {
  width: min(1200px, 100%);
  margin: 0 auto;
  padding: 28px 16px 40px;
}

.result-card {
  border: 1px solid #d5e0ee;
  border-radius: 8px;
  background: #fff;
  padding: 20px;
  box-shadow: 0 12px 32px rgb(30 50 90 / 8%);
}

.kim-line {
  margin: 0;
  font-size: 26px;
  font-weight: 300;
  text-align: center;
}

.answered-line {
  margin: 8px 0 0;
  color: #5b6b85;
  font-size: 15px;
  text-align: center;
}

.answered-line strong {
  color: #1e325a;
}

.summary {
  display: flex;
  gap: 22px;
  margin-top: 24px;
}

.summary-left {
  flex: 0 0 210px;
  text-align: center;
}

.summary-label {
  margin: 0;
  color: #7a879b;
  font-size: 13px;
  letter-spacing: 0.4px;
  text-transform: uppercase;
}

.summary-secondary {
  margin: 22px 0 8px;
  color: #1e325a;
  font-size: 48px;
  font-weight: 600;
  line-height: 1;
}

.summary-primary {
  margin: 0;
  color: #5b6b85;
  font-size: 15px;
}

.summary-right {
  flex: 1 1 auto;
  min-width: 0;
}

.result-tables {
  display: flex;
  gap: 12px;
}

.result-table {
  width: 50%;
  border-collapse: collapse;
  border: 1px solid #9aa9bc;
  background: #fff;
  font-size: 12px;
}

.result-table th {
  border: 1px solid #9aa9bc;
  background: #eef4fb;
  padding: 5px 4px;
  color: #1e325a;
  font-weight: 600;
  text-align: center;
}

.result-table td {
  border: 1px solid #b9c5d4;
  padding: 5px 6px;
  text-align: center;
  vertical-align: top;
}

.result-table tr.status-correct td {
  background: #effaf2;
}

.result-table tr.status-partial td {
  background: #fff8e8;
}

.result-table tr.status-incorrect td {
  background: #fff0f1;
}

.result-table tr.status-pending td {
  background: #f6f4ff;
}

.cell-number {
  font-weight: 700;
}

.cell-answer {
  max-width: 160px;
  text-align: left;
  white-space: pre-line;
  overflow-wrap: anywhere;
}

.result-loading {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 30px 0;
  color: #5b6b85;
  font-size: 14px;
}

.spinner {
  width: 18px;
  height: 18px;
  border: 2px solid #c9d8ea;
  border-top-color: #2ca1c0;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.exit-btn {
  display: block;
  margin: 28px auto 4px;
  border: none;
  outline: none;
  background: linear-gradient(#2ca1c0, #0c81a0);
  padding: 10px 24px;
  color: #fff;
  cursor: pointer;
  font-size: 16px;
}

.checksum-hint {
  margin: 6px 0 0;
  color: #5b6b85;
  font-size: 13px;
  text-align: center;
}

.exit-btn:hover {
  filter: brightness(1.06);
}

@media (max-width: 900px) {
  .summary {
    flex-direction: column;
  }

  .summary-left {
    flex: none;
  }

  .result-tables {
    flex-direction: column;
  }

  .result-table {
    width: 100%;
  }
}
</style>
