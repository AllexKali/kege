<script setup lang="ts">
/**
 * Rich-редактор текста на TinyMCE (v8, community) — замена `RichTextEditor.vue`.
 *
 * Значение — HTML-строка: так хранится текст заданий и подполя развёрнутого
 * ответа Части 2. API компонента совпадает со старым редактором
 * (`modelValue`, `placeholder`, `disabled`, `maxLength`, `ariaLabel`,
 * `compact` и событие `update:modelValue`), поэтому он подключается
 * в существующие места без правок вызывающего кода.
 *
 * Возможности (важно для заданий ЕГЭ):
 * - изображения: вставка по ссылке, перетаскиванием и загрузкой файла
 *   в собственное хранилище медиа (`/api/v1/media`, см. `useConstructorApi`);
 * - таблицы: `table` — строки/столбцы, объединение ячеек, свойства;
 * - формулы: кнопка «∑» открывает MathLive-редактор, формула вставляется
 *   как нередактируемый блок с KaTeX-разметкой, а в модель и БД уходит
 *   обычный LaTeX (`\( … \)` / `\[ … \]`) — см. `utils/mathFormula.ts`.
 *   На страницах вывода тот же LaTeX рендерит KaTeX (`useResolvedHtml`,
 *   `TaskHtml`). Плагин Math не подключается: он премиальный.
 *
 * Cloud API-ключ не используется: SDK собирается локально из npm-пакета
 * `tinymce` и раздаётся со своего домена (`/tinymce/tinymce.min.js`, см.
 * `scripts/copy-tinymce.mjs`). Это работает офлайн и на любой машине, а
 * секретов в клиентском бандле нет.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { mediaAbsoluteUrl, resolveMediaInElement, restoreMediaSrc } from '~/composables/useResolvedHtml'
import {
  buildFormulaElement,
  MATH_FORMULA_CLASS,
  MATH_FORMULA_SELECTOR,
  readFormula,
  renderFormulasForEditor,
  restoreFormulasFromEditor
} from '~/utils/mathFormula'
import { richTextCharCount } from '~/utils/richText'

const props = withDefaults(defineProps<{
  modelValue?: string
  placeholder?: string
  disabled?: boolean
  /** Лимит длины текста (символы без разметки): счётчик и обрезка. */
  maxLength?: number
  ariaLabel?: string
  /** Компактная панель (без блоков кода и вставок) — для ответов. */
  compact?: boolean
  /** Вариант для привязки загружаемых медиафайлов (если редактор в конструкторе). */
  variantId?: number | null
}>(), {
  modelValue: '',
  placeholder: undefined,
  disabled: false,
  maxLength: undefined,
  ariaLabel: undefined,
  compact: false,
  variantId: null
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const config = useRuntimeConfig()
const api = useConstructorApi()

/**
 * Минимальный набор возможностей TinyMCE, который использует компонент.
 * SDK подключается отдельным скриптом, поэтому типы описываем здесь.
 */
interface TinyMceEditor {
  id: string
  getContent: (opts?: { format?: string }) => string
  setContent: (html: string, opts?: { format?: string }) => void
  getBody: () => HTMLElement | null
  getDoc: () => Document | null
  insertContent: (html: string) => void
  focus: () => void
  nodeChanged: () => void
  isDirty: () => boolean
  undoManager: { transact: (callback: () => void) => void }
  selection: {
    getRng: () => Range
    setRng: (range: Range) => void
  }
  ui: { registry: { addButton: (name: string, spec: Record<string, unknown>) => void } }
  on: (event: string, handler: () => void) => void
  mode: { set: (mode: string) => void }
}

/** Контейнер, в котором TinyMCE разворачивает свой iframe. */
const holder = ref<HTMLDivElement | null>(null)
/** Экземпляр редактора TinyMCE. */
const editor = shallowRef<TinyMceEditor | null>(null)
const ready = ref(false)
/** Ошибка инициализации (например, SDK не загрузился). */
const initError = ref('')
/** Текущая длина текста (символы без разметки) — для счётчика. */
const chars = ref(richTextCharCount(props.modelValue))

/** SDK раздаётся со своего домена — ключ и обращение к CDN не нужны. */
const sdkUrl = `${String(config.app.baseURL || '/').replace(/\/$/, '')}/tinymce/tinymce.min.js`
/** KaTeX для iframe редактора: у него своя голова документа (см. `copy-katex.mjs`). */
const katexCssUrl = `${String(config.app.baseURL || '/').replace(/\/$/, '')}/katex/katex.min.css`

/** Состояние диалога формулы. */
const mathOpen = ref(false)
const mathLatex = ref('')
const mathDisplay = ref(false)
/** Правка существующей формулы: элемент в теле редактора. */
const mathEditing = shallowRef<HTMLElement | null>(null)
/** Выделение на момент открытия диалога — чтобы вставить формулу в то же место. */
const mathRange = shallowRef<Range | null>(null)

/**
 * Базовый набор плагинов — только открытые (бесплатные) плагины TinyMCE:
 * на бесплатной подписке премиум-плагины недоступны.
 */
const BASE_PLUGINS = [
  'accordion',
  'advlist',
  'anchor',
  'autolink',
  'autoresize',
  'autosave',
  'charmap',
  'code',
  'codesample',
  'directionality',
  'emoticons',
  'fullscreen',
  'help',
  'image',
  'importcss',
  'insertdatetime',
  'link',
  'lists',
  'media',
  'nonbreaking',
  'pagebreak',
  'preview',
  'quickbars',
  'save',
  'searchreplace',
  'table',
  'visualblocks',
  'visualchars',
  'wordcount'
]

/** Панель условий задач: изображения, таблицы, ссылки, блоки кода, формулы. */
const FULL_TOOLBAR
  = 'undo redo | blocks | '
    + 'bold italic underline strikethrough | forecolor backcolor | '
    + 'alignleft aligncenter alignright alignjustify | '
    + 'bullist numlist outdent indent | link image media table kege_math | '
    + 'codesample blockquote | removeformat | fullscreen preview'

/** Панель ответов ученика: компактно, без блоков кода и медиа. */
const COMPACT_TOOLBAR
  = 'undo redo | '
    + 'bold italic underline strikethrough | '
    + 'bullist numlist | link table kege_math | removeformat'

const toolbar = computed(() => (props.compact ? COMPACT_TOOLBAR : FULL_TOOLBAR))

/** Загружает SDK TinyMCE со своего домена один раз на страницу. */
let sdkPromise: Promise<void> | null = null
function loadTinyMceSdk(): Promise<void> {
  if ((window as unknown as { tinymce?: unknown }).tinymce) {
    return Promise.resolve()
  }
  if (sdkPromise) {
    return sdkPromise
  }
  sdkPromise = new Promise<void>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = sdkUrl
    script.onload = () => resolve()
    script.onerror = () => {
      // Загрузка не удалась — сбрасываем кэш, чтобы «Повторить» мог помочь.
      script.remove()
      sdkPromise = null
      reject(new Error('Не удалось загрузить TinyMCE'))
    }
    document.head.appendChild(script)
  })
  return sdkPromise
}

/**
 * Загрузка изображений в собственное хранилище медиа: возвращает URL
 * `/api/v1/media/{id}`, который затем разрешается в blob-URL при выводе
 * (`useResolvedHtml`) и учитывает права доступа.
 */
async function uploadImage(blobInfo: { blob: () => Blob, filename: () => string }): Promise<string> {
  const blob = blobInfo.blob()
  // Сохраняем MIME-тип: backend пускает только изображения по белому списку,
  // а `File` без явного `type` отдаёт `application/octet-stream`.
  const file = new File([blob], blobInfo.filename(), { type: blob.type || 'image/png' })
  const asset = await api.uploadMedia(file, props.variantId ?? undefined)
  return mediaAbsoluteUrl(asset.id)
}

/**
 * HTML в том виде, в каком он хранится: стабильные ссылки медиа и LaTeX
 * в делимитерах вместо нередактируемых блоков формул.
 */
function getStoredHtml(): string {
  const current = editor.value
  if (!current) {
    return ''
  }
  return restoreFormulasFromEditor(restoreMediaSrc(current.getContent()))
}

/**
 * Обрезает содержимое до `max` символов текста. Обрезка идёт по хранимому
 * HTML, иначе в счётчик попал бы текст KaTeX-разметки.
 */
function enforceMaxLength(): void {
  const current = editor.value
  if (!current || props.maxLength === undefined) {
    return
  }
  const stored = getStoredHtml()
  if (richTextCharCount(stored) <= props.maxLength) {
    return
  }
  current.setContent(renderFormulasForEditor(clipHtmlToLength(stored, props.maxLength)))
  void resolveEditorMedia()
}

/** Грубая обрезка HTML до длины текста без разметки (по текстовым узлам). */
function clipHtmlToLength(html: string, max: number): string {
  if (typeof DOMParser === 'undefined') {
    return html
  }
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, 'text/html')
  let remaining = max
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT)
  const toTrim: Text[] = []
  let node = walker.nextNode() as Text | null
  while (node) {
    const length = node.data.length
    if (remaining <= 0) {
      toTrim.push(node)
    } else if (length > remaining) {
      node.data = node.data.slice(0, remaining)
      remaining = 0
    } else {
      remaining -= length
    }
    node = walker.nextNode() as Text | null
  }
  for (const textNode of toTrim) {
    textNode.remove()
  }
  return doc.body.innerHTML
}

function onEditorChange(): void {
  const current = editor.value
  if (!current) {
    return
  }
  const html = getStoredHtml()
  chars.value = richTextCharCount(html)
  // После вставки/загрузки картинок подменяем ссылки медиа на blob-URL,
  // чтобы изображения были видны в редакторе сразу.
  void resolveEditorMedia()
  if (props.maxLength !== undefined && chars.value > props.maxLength) {
    enforceMaxLength()
    const after = getStoredHtml()
    chars.value = richTextCharCount(after)
    emit('update:modelValue', after)
    return
  }
  emit('update:modelValue', html)
}

/**
 * Подменяет ссылки медиа в теле редактора на blob-URL, чтобы вставленные
 * картинки отображались сразу: эндпоинт `/api/v1/media/{id}` требует
 * `Authorization`, а обычный `<img src>` заголовок не отправляет.
 *
 * Перед сохранением исходные ссылки возвращаются (`restoreMediaSrc`), поэтому
 * в модели остаются стабильные `/api/v1/media/{id}`, а не временные blob-URL.
 */
let resolving = false
async function resolveEditorMedia(): Promise<void> {
  const current = editor.value
  if (!current || resolving) {
    return
  }
  const body = current.getBody()
  if (!body) {
    return
  }
  resolving = true
  try {
    await resolveMediaInElement(body)
  } finally {
    resolving = false
  }
}

/** Клик по формуле в тексте открывает её в диалоге правки. */
function onEditorMouseDown(event: MouseEvent): void {
  // Элемент живёт в iframe редактора (другой realm), поэтому `instanceof
  // Element` из основного окна даёт false — проверяем тип узла числом.
  const target = event.target as Node | null
  if (!target || target.nodeType !== 1) {
    return
  }
  const formula = (target as Element).closest(MATH_FORMULA_SELECTOR)
  if (!formula) {
    return
  }
  event.preventDefault()
  if (!props.disabled) {
    openFormulaEditor(formula as HTMLElement)
  }
}

/** Новая формула: диалог с пустым полем. */
function openFormulaDialog(): void {
  const current = editor.value
  if (!current || props.disabled) {
    return
  }
  mathEditing.value = null
  mathLatex.value = ''
  mathDisplay.value = false
  mathRange.value = current.selection.getRng().cloneRange()
  mathOpen.value = true
}

/** Правка существующей формулы. */
function openFormulaEditor(formula: HTMLElement): void {
  const { latex, display } = readFormula(formula)
  mathEditing.value = formula
  mathLatex.value = latex
  mathDisplay.value = display
  mathRange.value = null
  mathOpen.value = true
}

/** Вставка новой или замена отредактированной формулы. */
function submitFormula(value: { latex: string, display: boolean }): void {
  const current = editor.value
  if (!current) {
    return
  }
  const doc = current.getDoc()
  if (!doc) {
    return
  }
  const formula = buildFormulaElement(doc, value.latex, value.display)
  current.undoManager.transact(() => {
    const target = mathEditing.value
    if (target?.isConnected) {
      target.replaceWith(formula)
      return
    }
    if (mathRange.value) {
      current.selection.setRng(mathRange.value)
    }
    current.insertContent(formula.outerHTML)
  })
  closeFormulaDialog()
  current.nodeChanged()
  onEditorChange()
}

/** Удаление формулы из текста. */
function removeFormula(): void {
  const current = editor.value
  const target = mathEditing.value
  if (!current || !target) {
    return
  }
  current.undoManager.transact(() => target.remove())
  closeFormulaDialog()
  current.nodeChanged()
  onEditorChange()
}

function closeFormulaDialog(): void {
  mathOpen.value = false
  mathEditing.value = null
  mathRange.value = null
  editor.value?.focus()
}

async function initEditor(): Promise<void> {
  if (!import.meta.client || !holder.value) {
    return
  }
  try {
    await loadTinyMceSdk()
  } catch (err) {
    initError.value = err instanceof Error ? err.message : 'Не удалось загрузить TinyMCE'
    return
  }
  if ((window as unknown as { tinymce?: unknown }).tinymce) {
    try {
      await runInit()
      return
    } catch (err) {
      initError.value = err instanceof Error ? err.message : 'Не удалось запустить TinyMCE'
    }
  } else {
    initError.value = 'Не удалось загрузить TinyMCE'
  }
}

async function runInit(): Promise<void> {
  const tinymce = (window as unknown as {
    tinymce: {
      init: (opts: Record<string, unknown>) => unknown
    }
  }).tinymce

  const targetId = `tinymce-${Math.random().toString(36).slice(2)}`
  if (holder.value) {
    holder.value.id = targetId
  }

  tinymce.init({
    target: holder.value,
    // Self-hosted community-редакция распространяется по GPL — отдельный
    // лицензионный ключ не нужен, но TinyMCE требует явно указать лицензию.
    license_key: 'gpl',
    menubar: false,
    branding: false,
    promotion: false,
    plugins: BASE_PLUGINS,
    toolbar: toolbar.value,
    toolbar_mode: 'sliding',
    placeholder: props.placeholder || undefined,
    readonly: props.disabled,
    min_height: props.compact ? 96 : 240,
    autoresize_bottom_margin: 16,
    quickbars_selection_toolbar: 'bold italic underline | quicklink blockquote',
    quickbars_insert_toolbar: props.compact ? false : 'quickimage quicktable',
    contextmenu: 'link image table',
    convert_urls: false,
    paste_data_images: true,
    // Загрузка картинок в собственное хранилище медиа (кнопка и перетаскивание).
    automatic_uploads: true,
    images_upload_handler: async (blobInfo: { blob: () => Blob, filename: () => string }) => uploadImage(blobInfo),
    file_picker_types: 'image',
    images_reuse_filename: true,
    // KaTeX рисует длинные радикалы и скобки через SVG — без этого TinyMCE
    // вырезает `<svg>` из вставленной формулы и она ломается в редакторе.
    extended_valid_elements: 'svg[*],path[*],g[*],use[*]',
    // KaTeX-стили нужны и в iframe редактора, и в «Просмотре»: TinyMCE
    // подключает их из `content_css` в оба документа. `default` — штатные
    // стили содержимого TinyMCE (без него поедет типографика).
    content_css: ['default', katexCssUrl],
    // Оформление блоков формул внутри редактора и в «Просмотре».
    content_style: [
      `.${MATH_FORMULA_CLASS} { cursor: pointer; border-radius: 3px; }`,
      `.${MATH_FORMULA_CLASS}:hover { outline: 2px solid #6366f1; outline-offset: 1px; }`,
      `.${MATH_FORMULA_CLASS}[data-display="block"] { display: block; text-align: center; margin: 0.4em 0; }`,
      `.${MATH_FORMULA_CLASS} .katex-display { margin: 0; }`
    ].join('\n'),
    setup: (instance: TinyMceEditor) => {
      editor.value = instance
      // Кнопка «∑» на панели: открывает MathLive-диалог.
      instance.ui.registry.addButton('kege_math', {
        text: '∑',
        tooltip: 'Формула: LaTeX + MathLive',
        onAction: () => openFormulaDialog()
      })
      instance.on('init', () => {
        ready.value = true
        instance.getBody()?.addEventListener('mousedown', onEditorMouseDown)
        // Контент мог прийти в `modelValue` до готовности редактора (SDK
        // грузится отдельным скриптом): watch в этом окне пропускается,
        // поэтому устанавливаем его здесь — иначе правка открывается пустой.
        const initial = props.modelValue ?? ''
        if (initial && getStoredHtml() !== initial) {
          instance.setContent(renderFormulasForEditor(initial))
        }
        chars.value = richTextCharCount(initial)
        void resolveEditorMedia()
      })
      instance.on('input', () => onEditorChange())
      instance.on('change', () => onEditorChange())
      instance.on('blur', () => onEditorChange())
    }
  })
}

/**
 * Синхронизация внешнего значения с редактором (после инициализации и при
 * программном изменении `modelValue` извне).
 */
watch(() => props.modelValue, (value) => {
  const current = editor.value
  if (!current || !ready.value) {
    return
  }
  if (getStoredHtml() !== (value ?? '')) {
    current.setContent(renderFormulasForEditor(value ?? ''))
  }
  chars.value = richTextCharCount(value)
  void resolveEditorMedia()
})

/** Режим «только чтение» переключается без пересоздания редактора. */
watch(() => props.disabled, (disabled) => {
  editor.value?.mode.set(disabled ? 'readonly' : 'design')
})

/**
 * Повторная попытка запустить редактор после ошибки загрузки SDK.
 */
async function retryInit(): Promise<void> {
  initError.value = ''
  sdkPromise = null
  if (import.meta.client) {
    const existing = document.querySelector('script[src*="tinymce/tinymce.min.js"]')
    existing?.remove()
  }
  // Контейнер редактора рендерится только без ошибки — ждём обновления DOM,
  // иначе `initEditor` не найдёт `holder` и сразу выйдет.
  await nextTick()
  await initEditor()
}

/**
 * Запасной режим: TinyMCE не запустился (SDK не загрузился), но условие не
 * должно пропадать — показываем его HTML в обычном поле ввода, чтобы текст
 * можно было прочитать и поправить вручную.
 */
function onFallbackInput(event: Event): void {
  const target = event.target as HTMLTextAreaElement
  chars.value = richTextCharCount(target.value)
  emit('update:modelValue', target.value)
}

onMounted(() => {
  void initEditor()
})

onBeforeUnmount(() => {
  const current = editor.value
  if (current) {
    const tinymce = (window as unknown as { tinymce?: { remove: (instance: unknown) => void } }).tinymce
    tinymce?.remove(current)
    editor.value = null
  }
})
</script>

<template>
  <div
    class="w-full overflow-hidden rounded-md border border-default"
    :aria-label="ariaLabel"
  >
    <div class="flex items-center justify-end gap-2 border-b border-muted px-2 py-1">
      <span
        v-if="maxLength"
        class="shrink-0 font-mono text-xs tabular-nums"
        :class="chars > maxLength ? 'text-error' : 'text-muted'"
      >{{ chars }}/{{ maxLength }}</span>
    </div>
    <div
      v-if="initError"
      class="border-b border-default p-3"
    >
      <p class="text-sm text-error">
        {{ initError }}
      </p>
      <p class="mt-1 text-xs text-muted">
        Условие показано ниже как HTML — его можно прочитать и поправить вручную.
      </p>
      <button
        type="button"
        class="mt-2 rounded-md border border-default px-2 py-1 text-xs hover:bg-elevated"
        @click="retryInit"
      >
        Повторить загрузку редактора
      </button>
    </div>
    <textarea
      v-if="initError"
      :value="modelValue"
      :disabled="disabled"
      :placeholder="placeholder"
      class="min-h-40 w-full resize-y border-0 bg-transparent p-3 font-mono text-xs focus:outline-none"
      @input="onFallbackInput"
    />
    <div
      v-if="!initError"
      ref="holder"
      class="w-full"
    />

    <!-- Ленивая загрузка: MathLive (~800 КБ) подтягивается только при
         первом открытии диалога формулы. -->
    <LazyMathFormulaDialog
      v-if="mathOpen"
      :latex="mathLatex"
      :display="mathDisplay"
      :editing="mathEditing !== null"
      @submit="submitFormula"
      @remove="removeFormula"
      @cancel="closeFormulaDialog"
    />
  </div>
</template>
