<script setup lang="ts">
/**
 * Rich-редактор текста на TinyMCE Cloud (v8) — замена `RichTextEditor.vue`.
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
 * - формулы: LaTeX как обычный текст (`\( … \)`, `\[ … \]`), рендер — KaTeX
 *   на страницах вывода (`useResolvedHtml`, `TaskHtml`). Плагин Math не
 *   подключается: он премиальный и недоступен на бесплатном плане.
 *
 * Cloud API-ключ берётся из публичной runtime-конфигурации
 * (`runtimeConfig.public.tinymceApiKey`), т.е. из переменной окружения
 * `NUXT_PUBLIC_TINYMCE_API_KEY`.
 */
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { resolveMediaInElement, restoreMediaSrc } from '~/composables/useResolvedHtml'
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

/** Контейнер, в котором TinyMCE разворачивает свой iframe. */
const holder = ref<HTMLDivElement | null>(null)
/** Экземпляр редактора TinyMCE (без DOM-типов: SDK грузится с CDN). */
const editor = shallowRef<{ id: string, getContent: () => string, isDirty: () => boolean } | null>(null)
const ready = ref(false)
/** Ошибка инициализации (например, не задан ключ или CDN недоступен). */
const initError = ref('')
/** Текущая длина текста (символы без разметки) — для счётчика. */
const chars = ref(richTextCharCount(props.modelValue))

const apiKey = computed(() => String(config.public.tinymceApiKey || ''))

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

/** Панель условий задач: изображения, таблицы, ссылки, блоки кода. */
const FULL_TOOLBAR
  = 'undo redo | blocks | '
    + 'bold italic underline strikethrough | forecolor backcolor | '
    + 'alignleft aligncenter alignright alignjustify | '
    + 'bullist numlist outdent indent | link image media table | '
    + 'codesample blockquote | removeformat | fullscreen preview'

/** Панель ответов ученика: компактно, без блоков кода и медиа. */
const COMPACT_TOOLBAR
  = 'undo redo | '
    + 'bold italic underline strikethrough | '
    + 'bullist numlist | link table | removeformat'

const toolbar = computed(() => (props.compact ? COMPACT_TOOLBAR : FULL_TOOLBAR))

/** Загружает SDK TinyMCE с CDN один раз на страницу. */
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
    script.src = `https://cdn.tiny.cloud/1/${apiKey.value}/tinymce/8/tinymce.min.js`
    script.referrerPolicy = 'origin'
    script.onload = () => resolve()
    script.onerror = () => {
      // Загрузка не удалась — сбрасываем кэш, чтобы «Повторить» мог помочь.
      script.remove()
      sdkPromise = null
      reject(new Error('Не удалось загрузить TinyMCE с CDN'))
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

/** Абсолютный URL медиа — скрипт TinyMCE иногда требует абсолютный адрес. */
function mediaAbsoluteUrl(id: string): string {
  if (typeof window === 'undefined') {
    return `/api/v1/media/${id}`
  }
  return `${window.location.origin}/api/v1/media/${id}`
}

/**
 * Обрезает содержимое до `max` символов текста. TinyMCE считает символы
 * по тексту без разметки — как и `richTextCharCount` для лимита.
 */
function enforceMaxLength(): void {
  const current = editor.value
  if (!current || props.maxLength === undefined) {
    return
  }
  const tinymce = (window as unknown as { tinymce?: { get: (id: string) => unknown } }).tinymce
  const instance = tinymce?.get(current.id) as
    | { getContent: (opts?: { format?: string }) => string, setContent: (html: string, opts?: { format?: string }) => void }
    | undefined
  if (!instance) {
    return
  }
  const text = instance.getContent({ format: 'text' })
  if (text.length <= props.maxLength) {
    return
  }
  // Обрезка HTML по символам текста — приблизительная: сохраняем исходный
  // HTML, если точная обрезка невозможна (лимит в проекте задаётся редко).
  const html = instance.getContent()
  const clipped = clipHtmlToLength(html, props.maxLength)
  instance.setContent(clipped)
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
  const html = restoreMediaSrc(current.getContent())
  chars.value = richTextCharCount(html)
  // После вставки/загрузки картинок подменяем ссылки медиа на blob-URL,
  // чтобы изображения были видны в редакторе сразу.
  void resolveEditorMedia()
  if (props.maxLength !== undefined && chars.value > props.maxLength) {
    enforceMaxLength()
    const after = restoreMediaSrc(current.getContent())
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
  const tinymce = (window as unknown as { tinymce?: { get: (id: string) => { getBody: () => HTMLElement | null } | null } }).tinymce
  const body = tinymce?.get(current.id)?.getBody()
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

async function initEditor(): Promise<void> {
  if (!import.meta.client || !holder.value) {
    return
  }
  if (!apiKey.value) {
    initError.value = 'Не задан ключ TinyMCE (NUXT_PUBLIC_TINYMCE_API_KEY)'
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
    initError.value = 'Не удалось загрузить TinyMCE с CDN'
  }
}

async function runInit(): Promise<void> {
  const tinymce = (window as unknown as {
    tinymce: {
      init: (opts: Record<string, unknown>) => unknown
      get: (id: string) => { id: string, getContent: () => string, isDirty: () => boolean } | null
    }
  }).tinymce

  const targetId = `tinymce-${Math.random().toString(36).slice(2)}`
  if (holder.value) {
    holder.value.id = targetId
  }

  tinymce.init({
    target: holder.value,
    // Ключ лицензии не нужен: TinyMCE грузится с Tiny Cloud, где действует
    // коммерческая лицензия по API-ключу (см. документацию по license_key).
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
    base_url: '/api/v1/media',
    images_reuse_filename: true,
    setup: (instance: { id: string, on: (event: string, handler: () => void) => void, getContent: () => string, setContent: (html: string) => void, isDirty: () => boolean }) => {
      editor.value = instance
      instance.on('init', () => {
        ready.value = true
        // Контент мог прийти в `modelValue` до готовности редактора (SDK
        // грузится с CDN): watch в этом окне пропускается, поэтому
        // устанавливаем его здесь — иначе правка открывается пустой.
        const initial = props.modelValue ?? ''
        if (initial && instance.getContent() !== initial) {
          instance.setContent(initial)
        }
        chars.value = richTextCharCount(props.modelValue)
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
  const tinymce = (window as unknown as { tinymce?: { get: (id: string) => { getContent: () => string, setContent: (html: string) => void } | null } }).tinymce
  const instance = tinymce?.get(current.id)
  if (!instance) {
    return
  }
  if (restoreMediaSrc(instance.getContent()) !== (value ?? '')) {
    instance.setContent(value ?? '')
  }
  chars.value = richTextCharCount(value)
  void resolveEditorMedia()
})

/** Режим «только чтение» переключается без пересоздания редактора. */
watch(() => props.disabled, (disabled) => {
  const current = editor.value
  if (!current) {
    return
  }
  const tinymce = (window as unknown as { tinymce?: { get: (id: string) => { mode: { set: (mode: string) => void } } | null } }).tinymce
  tinymce?.get(current.id)?.mode.set(disabled ? 'readonly' : 'design')
})

/**
 * Повторная попытка запустить редактор после ошибки загрузки SDK.
 * Помогает, когда CDN был недоступен минуту назад.
 */
function retryInit(): void {
  initError.value = ''
  sdkPromise = null
  if (import.meta.client) {
    const existing = document.querySelector('script[src*="cdn.tiny.cloud"]')
    existing?.remove()
  }
  void initEditor()
}

/**
 * Запасной режим: TinyMCE не запустился (нет ключа или недоступен CDN), но
 * условие не должно пропадать — показываем его HTML в обычном поле ввода,
 * чтобы текст можно было прочитать и поправить вручную.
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
    </div>
  </div>
</template>
