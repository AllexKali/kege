const IMAGE_RE = /\.(png|jpe?g|gif|webp|svg|bmp|avif)$/i

/** Ссылка на скачивание файла задачи через наш backend (ленивая загрузка с kompege). */
export function fileDownloadUrl(id: string): string {
  const config = useRuntimeConfig()
  return `${config.public.apiBase}/api/v1/files/${id}`
}

/** Похоже ли имя файла на изображение (для инлайн-предпросмотра). */
export function isImageFile(name: string): boolean {
  return IMAGE_RE.test(name)
}

/** Расширение файла в нижнем регистре (без точки), либо пустая строка. */
export function fileExtension(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : ''
}
