<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'

const blankSampleUrl = '/img/blank.png'

/**
 * Полноэкранный сценарий станции КЕГЭ:
 * 1) номер бланка регистрации (13 цифр);
 * 2) инструкция (собственные страницы, не копия kompege);
 * 3) подтверждение бланка и номера КИМ;
 * 4) код активации.
 *
 * Компонент не работает с API: после верного кода он отдаёт номер бланка
 * родительской странице, а она запускает попытку.
 */
const props = withDefaults(defineProps<{
  kimNumber: string
  subjectTitle?: string
  starting?: boolean
  error?: string
}>(), {
  subjectTitle: 'Единый государственный экзамен',
  starting: false,
  error: ''
})

const emit = defineEmits<{
  started: [payload: { blankNumber: string }]
}>()

const ACTIVATION_CODE = '1597'

const stage = ref(1)
// Возврат из подтверждения сразу к вводу номера — инструкцию не показываем.
const skipInstruction = ref(false)

const blank1 = ref('')
const blank2 = ref('')
const blank3 = ref('')
const blank1Ref = ref<HTMLInputElement | null>(null)
const blank2Ref = ref<HTMLInputElement | null>(null)
const blank3Ref = ref<HTMLInputElement | null>(null)

const instructionPage = ref(0)
const activationCode = ref('')
const activationError = ref('')
const showCodeHint = ref(false)

const blankNumber = computed(() => `${blank1.value}${blank2.value}${blank3.value}`)
const blankComplete = computed(() => blankNumber.value.length === 13)
const kim = computed(() => (props.kimNumber || '').replace(/\D/g, ''))

const instructionPages = [
  {
    title: 'Общие сведения',
    paragraphs: [
      'Экзаменационная работа выполняется на станции КЕГЭ. Все действия участника фиксируются, поэтому работайте внимательно и не закрывайте окно до завершения экзамена.',
      'Внимательно прочитайте инструкцию до конца. На каждом шаге можно вернуться назад, если данные введены неверно.'
    ]
  },
  {
    title: 'Вход в систему',
    paragraphs: [
      'Проверьте номер бланка регистрации и номер КИМ. Эти данные уже указаны в вашем бланке и не могут быть изменены после подтверждения.',
      'Если вы ошиблись при вводе номера бланка, вернитесь на шаг назад и исправьте его.'
    ]
  },
  {
    title: 'Задания с кратким ответом',
    paragraphs: [
      'Ответ записывается в поле ввода без пробелов и лишних символов. Для заданий с таблицей заполните все ячейки.',
      'Для заданий с выбором нескольких вариантов отметьте все нужные цифры. Порядок цифр в таком ответе не важен.'
    ]
  },
  {
    title: 'Задания с развёрнутым ответом',
    paragraphs: [
      'Развёрнутый ответ вводится в специальные подполя: текст, список или план. Сохраняйте ответ перед переходом к другому заданию.',
      'Решение проверяется преподавателем по критериям, поэтому формулируйте ответ полно и по существу.'
    ]
  },
  {
    title: 'Навигация по заданиям',
    paragraphs: [
      'Слева расположена панель номеров заданий. Заполненные задания выделены цветом, текущее задание подсвечено.',
      'Перемещаться между заданиями можно стрелками, клавишами ← и → или через панель номеров.'
    ]
  },
  {
    title: 'Дополнительные материалы',
    paragraphs: [
      'Если к заданию приложены файлы, они доступны в условии. При необходимости можно приложить собственное решение: фото, скан или текстовый файл.',
      'Комментарий к ответу не заменяет сам ответ и не влияет на автоматическую проверку.'
    ]
  },
  {
    title: 'Сохранение ответов',
    paragraphs: [
      'После ввода ответа нажмите «Сохранить ответ». Сохранённый ответ отображается в панели и не теряется при переходе между заданиями.',
      'Если соединение прервётся, ответ останется на этом устройстве и будет отправлен повторно.'
    ]
  },
  {
    title: 'Завершение экзамена',
    paragraphs: [
      'Следите за таймером в верхней части экрана. Когда время закончится, все сохранённые ответы отправятся автоматически.',
      'Досрочно завершить экзамен можно кнопкой «Завершить экзамен досрочно». После подтверждения изменить ответы уже нельзя.',
      'После завершения вы увидите первичный и тестовый баллы, а также таблицу ответов по каждому заданию.'
    ]
  }
] as const

const currentInstruction = computed(() => instructionPages[instructionPage.value] ?? instructionPages[0])
const instructionLast = computed(() => instructionPage.value >= instructionPages.length - 1)

function digitsOnly(value: string, limit: number): string {
  return value.replace(/\D/g, '').slice(0, limit)
}

watch(blank1, (value) => {
  blank1.value = digitsOnly(value, 1)
  if (blank1.value.length === 1) {
    blank2Ref.value?.focus()
  }
})
watch(blank2, (value) => {
  blank2.value = digitsOnly(value, 6)
  if (blank2.value.length === 6) {
    blank3Ref.value?.focus()
  }
})
watch(blank3, (value) => {
  blank3.value = digitsOnly(value, 6)
})

function nextFromBlank(): void {
  if (!blankComplete.value) {
    return
  }
  stage.value = skipInstruction.value ? 3 : 2
  skipInstruction.value = false
}

function nextInstruction(): void {
  if (instructionLast.value) {
    stage.value = 3
    return
  }
  instructionPage.value += 1
}

function prevInstruction(): void {
  if (instructionPage.value > 0) {
    instructionPage.value -= 1
  }
}

function changeBlank(): void {
  stage.value = 1
  skipInstruction.value = true
  nextTick(() => blank3Ref.value?.focus())
}

function confirmData(): void {
  stage.value = 4
  activationError.value = ''
  nextTick(() => {
    document.getElementById('activation-input')?.focus()
  })
}

function toggleCodeHint(): void {
  showCodeHint.value = !showCodeHint.value
}

function activate(): void {
  if (props.starting) {
    return
  }
  showCodeHint.value = false
  if (activationCode.value.trim() !== ACTIVATION_CODE) {
    activationError.value = 'Неверный код активации. Проверьте код и попробуйте снова.'
    activationCode.value = ''
    return
  }
  activationError.value = ''
  emit('started', { blankNumber: blankNumber.value })
}

function backToConfirm(): void {
  stage.value = 3
  activationCode.value = ''
  activationError.value = ''
}

function goBackStage(): void {
  if (stage.value === 2) {
    stage.value = 1
    return
  }
  if (stage.value === 3) {
    stage.value = 2
    instructionPage.value = instructionPages.length - 1
    return
  }
  if (stage.value === 4) {
    stage.value = 3
    activationCode.value = ''
    activationError.value = ''
  }
}
</script>

<template>
  <div class="exam-stage">
    <!-- Шаг 1. Номер бланка регистрации -->
    <section
      v-if="stage === 1"
      class="stage"
    >
      <header class="stage-header">
        <p class="header-text">
          {{ subjectTitle }}
        </p>
      </header>

      <div class="content stage1-content">
        <div class="half">
          <p class="lead">
            Введите номер вашего бланка регистрации
          </p>
          <img
            :src="blankSampleUrl"
            alt="Образец бланка регистрации"
            class="blank-sample"
          >
          <div class="blank-inputs">
            <input
              ref="blank1Ref"
              v-model="blank1"
              type="text"
              inputmode="numeric"
              maxlength="1"
              class="blank-small"
              aria-label="Первая цифра номера бланка"
              autofocus
            >
            <input
              ref="blank2Ref"
              v-model="blank2"
              type="text"
              inputmode="numeric"
              maxlength="6"
              class="blank-medium"
              aria-label="Следующие шесть цифр номера бланка"
            >
            <input
              ref="blank3Ref"
              v-model="blank3"
              type="text"
              inputmode="numeric"
              maxlength="6"
              class="blank-medium"
              aria-label="Последние шесть цифр номера бланка"
            >
          </div>
          <p class="hint">
            На данном этапе необходимо ввести с клавиатуры номер бланка регистрации
            и нажать «Далее». Кнопка станет доступна после ввода 13 цифр.
          </p>
        </div>

        <div class="half blank-preview">
          <p class="hint">
            Номер бланка регистрации указан в верхней части вашего бланка.
          </p>
          <div class="blank-mock">
            <div class="blank-mock__row">
              <span>БЛАНК РЕГИСТРАЦИИ</span>
              <span>ЕГЭ</span>
            </div>
            <div class="blank-mock__number">
              <span
                v-for="(digit, index) in 13"
                :key="index"
                class="blank-mock__cell"
              >{{ blankNumber[index] ?? '' }}</span>
            </div>
            <p class="blank-mock__caption">
              Впишите номер в поля слева
            </p>
          </div>
        </div>
      </div>

      <button
        v-if="blankComplete"
        type="button"
        class="next"
        @click="nextFromBlank"
      >
        Далее
      </button>
    </section>

    <!-- Шаг 2. Инструкция -->
    <section
      v-else-if="stage === 2"
      class="stage"
    >
      <header class="stage-header">
        <p class="header-text">
          Инструкция
        </p>
      </header>

      <div class="content stage2-content">
        <div class="instruction-card">
          <p class="instruction-counter">
            Страница {{ instructionPage + 1 }} из {{ instructionPages.length }}
          </p>
          <h2 class="instruction-title">
            {{ currentInstruction.title }}
          </h2>
          <p
            v-for="(paragraph, index) in currentInstruction.paragraphs"
            :key="index"
            class="instruction-text"
          >
            {{ paragraph }}
          </p>
        </div>

        <button
          v-if="instructionPage > 0"
          type="button"
          class="instruction-arrow instruction-arrow--left"
          aria-label="Предыдущая страница инструкции"
          @click="prevInstruction"
        >
          ←
        </button>
        <button
          v-if="!instructionLast"
          type="button"
          class="instruction-arrow instruction-arrow--right"
          aria-label="Следующая страница инструкции"
          @click="nextInstruction"
        >
          →
        </button>
      </div>

      <button
        v-if="instructionLast"
        type="button"
        class="next"
        @click="nextInstruction"
      >
        Далее
      </button>
    </section>

    <!-- Шаг 3. Подтверждение данных -->
    <section
      v-else-if="stage === 3"
      class="stage"
    >
      <header class="stage-header">
        <p class="header-text">
          Регистрация участника
        </p>
      </header>

      <div class="content stage3-content">
        <h2 class="data-title">
          БЛАНК РЕГИСТРАЦИИ
        </h2>
        <div class="data-form">
          <input
            type="text"
            class="ch-1"
            :value="blankNumber.substring(0, 1)"
            disabled
          >
          <input
            type="text"
            class="ch-6"
            :value="blankNumber.substring(1, 7)"
            disabled
          >
          <input
            type="text"
            class="ch-6"
            :value="blankNumber.substring(7, 13)"
            disabled
          >
          <button
            type="button"
            class="edit-btn"
            @click="changeBlank"
          >
            ИЗМЕНИТЬ
          </button>
        </div>

        <h2 class="data-title">
          НОМЕР КИМ
        </h2>
        <div class="data-form">
          <input
            type="text"
            class="ch-4"
            :value="kim.substring(0, 4)"
            disabled
          >
          <input
            type="text"
            class="ch-3"
            :value="kim.substring(4, 7)"
            disabled
          >
          <input
            type="text"
            class="ch-3"
            :value="kim.substring(7, 10)"
            disabled
          >
        </div>

        <div class="popup">
          <ul>
            <li>
              <span class="numb">1</span>
              <span>Сверьте номер бланка регистрации с номером на вашем бланке.</span>
            </li>
            <li>
              <span class="numb">2</span>
              <span>Если вы ошиблись, нажмите «Изменить» справа от номера бланка.</span>
            </li>
            <li>
              <span class="numb">3</span>
              <span>Если номер верный, подтвердите данные и перейдите к активации.</span>
            </li>
          </ul>
        </div>
      </div>

      <div class="stage-footer">
        <button
          type="button"
          class="correct-btn"
          @click="confirmData"
        >
          ДАННЫЕ КОРРЕКТНЫ
        </button>
        <span class="warning-icon">
          !
        </span>
        <div class="warning-text">
          <strong>Внимание!</strong><br>
          В режиме имитации подтвердите корректность данных самостоятельно,
          нажав кнопку «Данные корректны».
        </div>
      </div>

      <button
        type="button"
        class="back-link"
        @click="goBackStage"
      >
        ← Назад к инструкции
      </button>
    </section>

    <!-- Шаг 4. Активация -->
    <section
      v-else
      class="stage"
    >
      <header class="stage-header">
        <p class="header-text">
          Активация экзамена
        </p>
      </header>

      <div class="content stage4-content">
        <h2 class="data-title">
          БЛАНК РЕГИСТРАЦИИ
        </h2>
        <div class="data-form">
          <input
            type="text"
            class="ch-1"
            :value="blankNumber.substring(0, 1)"
            disabled
          >
          <input
            type="text"
            class="ch-6"
            :value="blankNumber.substring(1, 7)"
            disabled
          >
          <input
            type="text"
            class="ch-6"
            :value="blankNumber.substring(7, 13)"
            disabled
          >
          <button
            type="button"
            class="edit-btn"
            @click="changeBlank"
          >
            ИЗМЕНИТЬ
          </button>
        </div>

        <h2 class="data-title">
          НОМЕР КИМ
        </h2>
        <div class="data-form">
          <input
            type="text"
            class="ch-4"
            :value="kim.substring(0, 4)"
            disabled
          >
          <input
            type="text"
            class="ch-3"
            :value="kim.substring(4, 7)"
            disabled
          >
          <input
            type="text"
            class="ch-3"
            :value="kim.substring(7, 10)"
            disabled
          >
        </div>

        <div class="popup">
          <ul>
            <li>
              <span class="numb">1</span>
              <span>Введите код активации, сообщённый организатором в аудитории.</span>
            </li>
            <li>
              <span class="numb">2</span>
              <span>Нажмите «Начать экзамен» после объявления о начале экзамена.</span>
            </li>
          </ul>
        </div>

        <div class="activation-footer">
          <span class="warning-icon">
            !
          </span>
          <div class="warning-text">
            Код активации сообщает организатор в аудитории.<br>
            В режиме имитации введите <strong>1597</strong>.
          </div>
        </div>
      </div>

      <div class="activation">
        <button
          type="button"
          class="activation-help"
          @click="toggleCodeHint"
        >
          Забыли код активации?
        </button>
        <input
          id="activation-input"
          v-model="activationCode"
          type="text"
          class="activation-input"
          inputmode="numeric"
          maxlength="8"
          placeholder="ВВЕДИТЕ КОД АКТИВАЦИИ ЭКЗАМЕНА"
          @keyup.enter="activate"
        >
        <button
          type="button"
          class="actn-btn"
          :disabled="starting"
          @click="activate"
        >
          {{ starting ? 'Запуск…' : 'Начать экзамен' }}
        </button>
      </div>

      <p
        v-if="activationError || error"
        class="stage-error"
        role="alert"
      >
        {{ activationError || error }}
      </p>

      <p
        v-else-if="showCodeHint"
        class="code-hint"
      >
        В режиме имитации код активации — 1597.
      </p>

      <button
        type="button"
        class="back-link"
        @click="backToConfirm"
      >
        ← Назад к подтверждению
      </button>
    </section>
  </div>
</template>

<style scoped>
.exam-stage {
  box-sizing: border-box;
  width: 100%;
  height: 100%;
  min-height: 100dvh;
  background: #f3f7fc;
  color: #1e325a;
  font-family: inherit;
}

.stage {
  position: relative;
  box-sizing: border-box;
  width: 100%;
  min-height: 100dvh;
  padding: 30px;
}

.stage-header {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  width: 100%;
  height: 60px;
  border-bottom: 3px solid #2ca1c0;
}

.header-text {
  margin: 0;
  font-size: 32px;
  font-weight: 200;
}

.content {
  box-sizing: border-box;
  width: min(1000px, 100%);
  margin: 0 auto;
}

.stage1-content {
  display: flex;
  gap: 24px;
  padding-top: 80px;
}

.half {
  float: left;
  box-sizing: border-box;
  width: 50%;
}

.lead {
  margin: 0 0 16px;
  font-size: 20px;
  font-weight: 600;
}

.blank-sample {
  max-width: 100%;
  height: auto;
  border-radius: 8px;
  margin-bottom: 12px;
}

.blank-inputs {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
}

.blank-inputs input {
  box-sizing: border-box;
  border: 1px solid #bcbcbc;
  border-radius: 4px;
  outline: none;
  padding: 8px 10px;
  text-align: center;
  font-size: 32px;
  letter-spacing: 3px;
  background: #fff;
}

.blank-inputs input:focus {
  border-color: #2ca1c0;
  box-shadow: 0 0 0 3px rgb(44 161 192 / 15%);
}

.blank-small {
  width: 56px;
}

.blank-medium {
  width: 178px;
}

.hint {
  max-width: 420px;
  margin: 18px 0 0;
  color: #5b6b85;
  font-size: 14px;
  line-height: 1.55;
  text-align: justify;
}

.blank-preview {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  padding-top: 8px;
}

.blank-mock {
  width: 100%;
  max-width: 440px;
  margin-top: 22px;
  border: 2px solid #1e325a;
  background: #fff;
  padding: 16px;
}

.blank-mock__row {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1px;
}

.blank-mock__number {
  display: grid;
  grid-template-columns: repeat(13, 1fr);
  gap: 3px;
  margin-top: 14px;
}

.blank-mock__cell {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 38px;
  border: 1px solid #8aa0bd;
  background: #f8fbff;
  font-size: 18px;
  font-weight: 600;
}

.blank-mock__caption {
  margin: 12px 0 0;
  color: #5b6b85;
  font-size: 12px;
  text-align: center;
}

.next {
  position: absolute;
  right: 30px;
  bottom: 30px;
  display: block;
  width: 135px;
  height: 36px;
  border: none;
  background: linear-gradient(#2ca1c0, #0c81a0);
  color: #fff;
  cursor: pointer;
  font-size: 15px;
  font-weight: 600;
}

.next:hover {
  filter: brightness(1.06);
}

.stage2-content {
  position: relative;
  padding-top: 20px;
}

.instruction-card {
  box-sizing: border-box;
  width: min(760px, 100%);
  min-height: 460px;
  margin: 0 auto;
  border: 1px solid #d5e0ee;
  border-radius: 8px;
  background: #fff;
  padding: 28px 32px;
  box-shadow: 0 10px 28px rgb(30 50 90 / 6%);
}

.instruction-counter {
  margin: 0 0 14px;
  color: #2ca1c0;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.4px;
  text-transform: uppercase;
}

.instruction-title {
  margin: 0 0 18px;
  color: #1e325a;
  font-size: 26px;
  font-weight: 600;
}

.instruction-text {
  margin: 0 0 14px;
  color: #34455f;
  font-size: 17px;
  line-height: 1.65;
  text-align: justify;
}

.instruction-arrow {
  position: absolute;
  top: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 50px;
  height: 50px;
  margin-top: -25px;
  border: 2px solid #2ca1c0;
  border-radius: 50%;
  background: #fff;
  color: #2ca1c0;
  cursor: pointer;
  font-size: 25px;
  line-height: 1;
}

.instruction-arrow--left {
  left: 30px;
}

.instruction-arrow--right {
  right: 30px;
}

.stage3-content,
.stage4-content {
  padding-top: 12px;
}

.data-title {
  display: block;
  margin: 0;
  padding-top: 15px;
  font-size: 18px;
  font-weight: 700;
}

.data-form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-top: 8px;
}

.data-form input[type='text'] {
  box-sizing: border-box;
  border: 1px solid #bcbcbc;
  border-radius: 2px;
  outline: none;
  padding: 5px;
  background: #fff;
  color: #1e325a;
  text-align: center;
  letter-spacing: 3px;
  font-size: 40px;
}

.ch-1 {
  width: 50px;
}

.ch-3 {
  width: 115px;
}

.ch-4 {
  width: 140px;
}

.ch-6 {
  width: 200px;
}

.edit-btn {
  height: 50px;
  margin-left: 5px;
  border: 0;
  outline: none;
  background: #f7555d;
  color: #fff;
  cursor: pointer;
  padding: 8px 30px;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: 2px;
}

.correct-btn {
  border: 0;
  outline: none;
  background: #23af53;
  color: #fff;
  cursor: pointer;
  padding: 10px 34px;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: 1px;
}

.actn-btn {
  border: 0;
  outline: none;
  background: #2ca1c0;
  color: #fff;
  cursor: pointer;
  padding: 10px 34px;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: 1px;
}

.actn-btn:disabled,
.correct-btn:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

.popup {
  box-sizing: border-box;
  width: min(800px, 100%);
  margin-top: 26px;
  border: 1px solid #d5e0ee;
  border-radius: 6px;
  background: #fff;
  padding: 4px 18px 14px;
}

.popup ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

.popup li {
  display: flex;
  align-items: center;
  gap: 14px;
  padding-top: 16px;
  color: #34455f;
  font-size: 15px;
  line-height: 1.45;
}

.numb {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 60px;
  height: 54px;
  border-radius: 30px;
  background: #2ca1c0;
  color: #fff;
  font-size: 28px;
}

.stage-footer {
  position: absolute;
  bottom: 30px;
  left: 30px;
  display: flex;
  align-items: center;
  gap: 14px;
  max-width: calc(100% - 60px);
}

.warning-icon {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border: 2px solid #f0a51e;
  border-radius: 50%;
  color: #d88a00;
  font-size: 20px;
  font-weight: 700;
}

.warning-text {
  color: #5b6b85;
  font-size: 13px;
  line-height: 1.45;
}

.warning-text strong {
  color: #1e325a;
}

.activation {
  position: absolute;
  right: 30px;
  bottom: 30px;
  display: flex;
  align-items: center;
}

.activation-help {
  border: 0;
  background: none;
  color: #2ca1c0;
  cursor: pointer;
  font-size: 12px;
  text-decoration: underline;
}

.activation-input {
  box-sizing: border-box;
  width: 270px;
  margin: 0 10px;
  border: 1px solid #2ca1c0;
  outline: none;
  padding: 8px 6px;
  color: #1e325a;
  text-align: center;
  font-size: 18px;
  letter-spacing: 1px;
}

.activation-input:focus {
  box-shadow: 0 0 0 3px rgb(44 161 192 / 18%);
}

.activation-footer {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-top: 24px;
}

.stage-error {
  position: absolute;
  right: 30px;
  bottom: 86px;
  max-width: 540px;
  margin: 0;
  color: #d33a44;
  font-size: 13px;
  text-align: right;
}

.code-hint {
  position: absolute;
  right: 30px;
  bottom: 86px;
  max-width: 540px;
  margin: 0;
  color: #0c81a0;
  font-size: 13px;
  text-align: right;
}

.back-link {
  position: absolute;
  bottom: 84px;
  left: 30px;
  border: 0;
  background: none;
  color: #2ca1c0;
  cursor: pointer;
  font-size: 13px;
}

@media (max-width: 900px) {
  .stage {
    padding: 18px;
  }

  .header-text {
    font-size: 24px;
  }

  .stage1-content {
    flex-direction: column;
    padding-top: 30px;
  }

  .half {
    width: 100%;
  }

  .blank-medium {
    width: 140px;
  }

  .instruction-card {
    min-height: 0;
    padding: 22px;
  }

  .instruction-arrow {
    display: none;
  }

  .data-form input[type='text'] {
    font-size: 28px;
  }

  .ch-3 {
    width: 80px;
  }

  .ch-4 {
    width: 100px;
  }

  .ch-6 {
    width: 140px;
  }

  .popup {
    margin-top: 18px;
  }

  .stage-footer,
  .activation {
    position: static;
    margin-top: 24px;
    max-width: none;
  }

  .activation {
    flex-wrap: wrap;
    gap: 10px;
  }

  .activation-input {
    flex: 1 1 220px;
    width: auto;
    margin: 0;
  }

  .back-link,
  .stage-error {
    position: static;
    display: block;
    margin-top: 16px;
    text-align: left;
  }
}
</style>
