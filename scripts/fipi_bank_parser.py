"""Парсер открытого банка заданий ЕГЭ (ege.fipi.ru/bank).

Что важно знать про сайт (проверено вживую, декабрь 2026):

1. ``bank/index.php?proj=<PROJ>`` — только оболочка: шапка, панель фильтров и
   ``<iframe id="questions_container" src="questions.php?...">``.
   Сами задания отдаёт ``bank/questions.php`` — обычный HTML в **windows-1251**.

2. Список заданий хранится в **сессии на сервере**, а не в URL:
   * ``POST questions.php`` c ``search=1, proj, pagesize, theme, qkind, ...``
     включает поиск и фиксирует проект/фильтр (возвращает 1-ю страницу);
   * листание — ``GET questions.php?proj=<PROJ>&page=<N>&pagesize=<K>``,
     где ``page`` с нуля, ``pagesize`` максимум 100 (больше сервер режет).
   * общее количество отдаётся inline-скриптом ``setQCount(1678, 1, 100)``.

3. Разметка страницы — плоский список соседних блоков в ``<body>``:
   * ``<div class="qblock" id="qXXXXXX">`` — задание, ``id`` = номер задания;
     развёрнутые ответы дополнительно получают класс ``qblock hide-form``;
   * ``<div id="iXXXXXX">`` — панель «СВОЙСТВА ЗАДАНИЯ» (КЭС, тип ответа, номер);
   * ``<div class="qblock">`` **без id и без формы** — «стимул»: общий текст/файлы
     для следующих заданий (русский язык, часть 2 и т.п.). Внутри него скрипт
     ``files_location='../../docs/<PROJ>/docs/<GUID>/'`` задаёт каталог картинок.

4. Картинки в текст вставляются не тегом ``<img>``, а вызовом
   ``document.write(ShowPictureQ('docs/...jpg'))`` (путь от корня сайта) либо
   ``ShowPicture('file.png')`` (путь от ``files_location`` стимула).

5. Ответы нигде не публикуются: ``solve.php`` возвращает только 1/2/3
   (решено/неверно/верно) на отправленный вариант.

Запуск::

    python scripts/fipi_bank_parser.py --list-subjects
    python scripts/fipi_bank_parser.py --proj Обществознание --pages 2 --dump soc.json
    python scripts/fipi_bank_parser.py --proj "Русский язык" --qkind ILI_EXT_TXTPARTCHOICE --pages 1

Стандартная библиотека, без внешних зависимостей.
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any, Iterator

BASE = "https://ege.fipi.ru/bank/"
ROOT = "https://ege.fipi.ru/"  # qfiles_location='../../' относительно /bank/
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) fipi-bank-parser/1.1"

# proj-коды из <li id='p_...'> на bank/
PROJECTS: dict[str, str] = {
    "Английский язык": "4B53A6CB75B0B5E1427E596EB4931A2A",
    "Биология": "CA9D848A31849ED149D382C32A7A2BE4",
    "География": "20E79180061DB32845C11FC7BD87C7C8",
    "Информатика и ИКТ": "B9ACA5BBB2E19E434CD6BEC25284C67F",
    "Испанский язык": "8C65A335D93D9DA047C42613F61416F3",
    "История": "068A227D253BA6C04D0C832387FD0D89",
    "Китайский язык": "F6298F3470D898D043E18BC680F60434",
    "Литература": "4F431E63B9C9B25246F00AD7B5253996",
    "Математика. Базовый уровень": "E040A72A1A3DABA14C90C97E0B6EE7DC",
    "Математика. Профильный уровень": "AC437B34557F88EA4115D2F374B0A07B",
    "Немецкий язык": "B5963A8D84CF9020461EAE42F37F541F",
    "Обществознание": "756DF168F63F9A6341711C61AA5EC578",
    "Русский язык": "AF0ED3F2557F8FFC4C06F80B6803FD26",
    "Физика": "BA1F39653304A5B041B656915DC36B38",
    "Французский язык": "5BAC840990A3AF0A4EE80D1B5A1F9527",
    "Химия": "EA45D8517ABEB35140D0D83E76F14A41",
    "Итоговое изложение": "FBCAFDDFA469AEBD4FAAED11E271A183",
}

# Значения фильтра qkind (набор зависит от предмета) -> подпись на сайте
QKINDS: dict[str, str] = {
    "ILI_STD_SELECTONE": "Выбор ответа",
    "ILI_STD_SELECTN": "Выбор ответов из предложенных вариантов",
    "ILI_STD_SHORT": "Краткий ответ",
    "ILI_EXT_VSHORT": "Краткий ответ (с псевдо-дистракторами)",
    "ILI_STD_FULL": "Развернутый ответ",
    "ILI_EXT_ALTFULL": "Развернутый альтернативный",
    "ILI_EXT_SEQUENCE": "Последовательность",
    "ILI_STD_SEQUENCE": "Последовательность 2",
    "ILI_EXT_DISTRIB": "Распределение",
    "ILI_EXT_TXTPARTCHOICE": "Расстановка терминов",
    "ILI_EXT_ACCORD": "Установление соответствия",
    "ILI_STD_ACCORD": "Установление соответствия 2",
}

# Подпись «Тип ответа» -> машинный вид ответа
ANSWER_KINDS: dict[str, str] = {
    "Выбор ответа": "single",
    "Выбор ответов из предложенных вариантов": "multiple",
    "Краткий ответ": "text",
    "Краткий ответ (с псевдо-дистракторами)": "text",
    "Развернутый ответ": "extended",
    "Развернутый альтернативный": "extended",
    "Установление соответствия": "matching",
    "Установление соответствия 2": "matching",
    "Последовательность": "sequence",
    "Последовательность 2": "sequence",
    "Распределение": "distribution",
    "Расстановка терминов": "term_placement",
}

_LETTERS = "А-ЯЁA-Z"


# ---------------------------------------------------------------- утилиты HTML
def clean_html(fragment: str) -> str:
    """Убирает пустые <span>, якоря и лишние пробелы, не ломая структуру."""
    fragment = re.sub(r"<span>\s*</span>", "", fragment)
    fragment = re.sub(r"<a\s+name=\"[^\"]*\"></a>", "", fragment)
    fragment = re.sub(r"[ \t]+", " ", fragment)
    fragment = re.sub(r"\s*\n\s*", "\n", fragment)
    return fragment.strip()


def to_text(fragment: str) -> str:
    """HTML -> plain text."""
    fragment = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?i)<br\s*/?>", "\n", fragment)
    fragment = re.sub(r"(?i)</(p|div|tr|li|table|h\d)>", "\n", fragment)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    text = html_lib.unescape(fragment).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def _abs(base: str, path: str) -> str:
    return urllib.parse.urljoin(base, path.replace(". ", ".").strip())


def extract_images(fragment: str, files_location: str = "") -> list[dict[str, Any]]:
    """Extract images from ShowPicture(...) and <img> tags."""
    stimulus_base = urllib.parse.urljoin(BASE, files_location) if files_location else BASE
    images: list[dict[str, Any]] = []
    for m in re.finditer(
        r"(ShowPicture[A-Za-z0-9]*)\s*\(\s*'([^']*)'\s*(?:,\s*'([^']*)')?", fragment
    ):
        func, first, second = m.group(1), m.group(2), m.group(3)
        if func.startswith("ShowPictureQ"):
            base, src, thumb = ROOT, first, None
        elif func in ("ShowPicture", "ShowPictureBL", "ShowPictureBL2"):
            base, src, thumb = stimulus_base, first, None
        else:
            base, src, thumb = stimulus_base, first, second
        if not re.search(r"\.(jpe?g|png|gif|svg|bmp|webp)$", src, re.I):
            continue
        images.append({"url": _abs(base, src), "thumb": _abs(base, thumb) if thumb else None})
    for m in re.finditer(r"(?i)<img[^>]+src=['\"]([^'\"]+)['\"]", fragment):
        src = m.group(1)
        if src.startswith("data:") or re.search(r"/(img|icons)/", src):
            continue
        images.append({"url": _abs(stimulus_base, src), "thumb": None})
    return images


def extract_files(fragment: str, files_location: str = "") -> list[dict[str, Any]]:
    """Extract downloadable files (window.open links, file links)."""
    stimulus_base = urllib.parse.urljoin(BASE, files_location) if files_location else BASE
    files: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add_url(url: str):
        if not url or url.startswith("javascript:") or url.startswith("#") or url.startswith("data:"):
            return
        if url.startswith("http://") or url.startswith("https://"):
            abs_url = url
        elif url.startswith("/"):
            abs_url = urllib.parse.urljoin(ROOT, url)
        else:
            abs_url = _abs(stimulus_base, url)
        if abs_url in seen:
            return
        seen.add(abs_url)
        fname = abs_url.rsplit("/", 1)[-1].split("?", 1)[0] or "file"
        files.append({"url": abs_url, "name": fname})

    for m in re.finditer(r"window\.open\(\s*['\"]([^'\"]+)['\"]", fragment):
        add_url(m.group(1))
    for m in re.finditer(r"(?i)href=['\"]([^'\"]+\.(?:zip|rar|7z|doc|docx|xls|xlsx|pdf|txt|csv|odt|ods|ppt|pptx))['\"]", fragment):
        add_url(m.group(1))
    return files

def extract_items(fragment: str) -> list[dict[str, str]]:
    """Позиции с метками: А)…/1)… из условия (соответствие, последовательность).

    Поддерживает варианты вёрстки:
      * ``<td><b>А)</b></td><td>текст</td>``            (соответствие, последовательность)
      * ``<td><p class=MsoNormal>А)</p></td><td>…``     (распределение)
      * ``<p class=MsoNormal>А)&nbsp;текст…</p>``       (расстановка терминов)
      * ``<p class=MsoNormal>…(А)__________…</p>``      (пропуски в терминах)
    """
    items: list[dict[str, str]] = []
    for m in re.finditer(
        rf"<td[^>]*>\s*<b>([{_LETTERS}]|\d{{1,2}})\)</b>(?:&nbsp;)?\s*</td>\s*<td[^>]*>(.*?)</td>",
        fragment, re.S,
    ):
        items.append({"label": m.group(1), "html": clean_html(m.group(2)),
                      "text": to_text(m.group(2))})
    for m in re.finditer(
        rf"<td[^>]*>\s*<p[^>]*>\s*([{_LETTERS}]|\d{{1,2}})\)\s*</p>\s*</td>\s*<td[^>]*>(.*?)</td>",
        fragment, re.S,
    ):
        items.append({"label": m.group(1), "html": clean_html(m.group(2)),
                      "text": to_text(m.group(2))})
    for m in re.finditer(
        rf"<p[^>]*>\s*\(?([{_LETTERS}])\)(?:&nbsp;|\s)*(.*?)</p>", fragment, re.S,
    ):
        items.append({"label": m.group(1), "html": clean_html(m.group(2)),
                      "text": to_text(m.group(2))})
    for m in re.finditer(
        r"<td[^>]*>\s*(\d{1,2})\)(?:&nbsp;|\s)*</td>\s*<td[^>]*>(.*?)</td>", fragment, re.S,
    ):
        items.append({"label": m.group(1), "html": clean_html(m.group(2)),
                      "text": to_text(m.group(2))})
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for it in items:
        if it["label"] in seen or not it["text"]:
            continue
        seen.add(it["label"])
        unique.append(it)
    return unique


def extract_answer_fields(variants: str) -> list[dict[str, Any]]:
    """Поля ввода ответа в блоке вариантов: select'ы соответствия, text, checkbox."""
    fields: list[dict[str, Any]] = []
    for m in re.finditer(r"(?is)<table[^>]*class='answer-table'[^>]*>(.*?)</table>", variants):
        group_html = m.group(1)
        head = re.search(r"<b>([^<]+)</b>", group_html)
        group = to_text(head.group(1)) if head else None
        for s in re.finditer(r"(?is)<select[^>]*name=['\"]?(ans\d+)['\"]?[^>]*>(.*?)</select>",
                             group_html):
            choices = [html_lib.unescape(v) for v in re.findall(r"<option[^>]*value=['\"]?(\d+)", s.group(2))]
            fields.append({"name": s.group(1), "type": "select", "choices": choices, "group": group})
    if not fields:
        for s in re.finditer(r"(?is)<select[^>]*name=['\"]?(ans\d+)['\"]?[^>]*>(.*?)</select>", variants):
            choices = [html_lib.unescape(v) for v in re.findall(r"<option[^>]*value=['\"]?(\d+)", s.group(2))]
            fields.append({"name": s.group(1), "type": "select", "choices": choices, "group": None})
    for t in re.finditer(r"(?is)<input[^>]*type=['\"]?text['\"]?[^>]*>", variants):
        name = re.search(r"name=['\"]?(\w+)", t.group(0))
        fields.append({"name": name.group(1) if name else "answer", "type": "text",
                       "choices": [], "group": None})
    for c in re.finditer(r"(?is)<input[^>]*type=['\"]?(checkbox|radio)['\"]?[^>]*>", variants):
        name = re.search(r"name=['\"]?(\w+)", c.group(0))
        value = re.search(r"value=['\"]?([^'\" >]+)", c.group(0))
        if name and name.group(1).startswith("test"):
            fields.append({"name": name.group(1), "type": c.group(1),
                           "choices": [value.group(1)] if value else [], "group": None})
    return fields


# ------------------------------------------------------------------- парсинг
_SPLIT_RE = re.compile(r'(?=<div class="qblock)')
_FILES_LOC_RE = re.compile(r"files_location\s*=\s*'([^']*)'")
_GUID_RE = re.compile(r"name=['\"]guid['\"]\s+value=['\"]([0-9A-Fa-f]{32})['\"]")
_NUM_RE = re.compile(r"<div class=\"qblock[^\"]*\"\s+id='q([^']+)'")


def parse_block(block: str, proj: str, stimulus: dict[str, Any] | None) -> dict[str, Any]:
    """Разбирает один ``<div class="qblock">`` — задание или стимул."""
    number_m = _NUM_RE.search(block)
    number = number_m.group(1) if number_m else None
    guid_m = _GUID_RE.search(block)
    guid = guid_m.group(1) if guid_m else None

    hint_m = re.search(r'<div id="hint"[^>]*>([\s\S]*?)</div>', block)
    hint = to_text(hint_m.group(1)) if hint_m else ""
    kim_pos_m = re.search(r"Задание\s*№\s*(\d+)", hint)

    is_stimulus = number is None and "<form" not in block
    if is_stimulus:
        files_location = (_FILES_LOC_RE.search(block).group(1) if _FILES_LOC_RE.search(block) else "")
        body_m = re.search(r"<script[^>]*>[\s\S]*?</script>\s*([\s\S]*)", block)
        body = clean_html(body_m.group(1) if body_m else block)
        return {
            "kind": "stimulus",
            "proj": proj,
            "hint": hint,
            "html": body,
            "text": to_text(body),
            "files_location": files_location,
            "raw": block,
        }

    answer_type = ""
    m = re.search(r"Тип ответа:</td>\s*<td>([\s\S]*?)</td>", block)
    if m:
        answer_type = to_text(m.group(1))

    kes: list[str] = []
    m = re.search(r"КЭС:</td>\s*<td class=\"param-row\">([\s\S]*?)</td>", block)
    if m:
        kes = [to_text(d) for d in re.findall(r"<div>([\s\S]*?)</div>", m.group(1))]
        if not kes:
            kes = [to_text(m.group(1))]

    # Условие — содержимое ячейки cell_0 до строки с вариантами ответа
    statement_html, variants_html = "", ""
    start = block.find("class='cell_0'")
    if start != -1:
        start = block.find(">", start) + 1
        end = block.find('<TR bgcolor="#FFFFFF">', start)
        if end == -1:
            end = block.find("</form>", start)
        statement_html = clean_html(block[start:end])
        vstart = block.find('<a name="variants"></a>', end)
        vend = block.find("class='submit-block'", vstart)
        if vstart != -1 and vend != -1:
            variants_html = block[vstart:vend]

    options: list[dict[str, Any]] = []
    for row in re.finditer(r"<tr[^>]*class='active-distractor'[^>]*>([\s\S]*?)</tr>", variants_html):
        cells = re.findall(r"<td[^>]*>([\s\S]*?)</td>", row.group(1))
        body = cells[-1] if cells else row.group(1)
        label = re.search(r"<b>(\d+)\)</b>", row.group(1))
        options.append({
            "n": int(label.group(1)) if label else len(options) + 1,
            "html": clean_html(body),
            "text": to_text(body),
            "has_image": bool(extract_images(body)),
        })

    fl = stimulus["files_location"] if stimulus else ""
    gaps = re.findall(r"\(([А-ЯЁA-Z])\)\s*_{2,}", statement_html)
    return {
        "kind": "task",
        "proj": proj,
        "number": number,
        "guid": guid,
        "kim_position": int(kim_pos_m.group(1)) if kim_pos_m else None,
        "hint": hint,
        "answer_type": answer_type,
        "answer_kind": ANSWER_KINDS.get(answer_type, "unknown"),
        "kes": kes,
        "statement_html": statement_html,
        "statement_text": to_text(statement_html),
        "options": options,
        "items": extract_items(statement_html),
        "gaps": gaps,
        "answer_fields": extract_answer_fields(variants_html),
        "images": extract_images(statement_html + variants_html, fl),
        "files": extract_files(statement_html + variants_html, fl),
        "stimulus": ({"text": stimulus["text"], "html": stimulus["html"],
                      "files_location": stimulus["files_location"], "hint": stimulus["hint"]}
                     if stimulus else None),
        "url": f"{BASE}index.php?proj={proj}",
    }


class FipiBank:
    """Клиент банка. Cookie-сессия обязательна: фильтр живёт на сервере."""

    def __init__(self, proj: str, *, pagesize: int = 100, delay: float = 0.5,
                 insecure: bool = True, timeout: float = 60.0) -> None:
        self.proj = PROJECTS.get(proj, proj)
        self.pagesize = max(1, min(100, pagesize))  # сервер режет всё, что > 100
        self.delay = delay
        self.timeout = timeout
        ctx = ssl._create_unverified_context() if insecure else ssl.create_default_context()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar()),
            urllib.request.HTTPSHandler(context=ctx),
        )
        self._opener.addheaders = [("User-Agent", UA), ("Accept-Language", "ru-RU,ru")]
        self.total: int | None = None

    def _read(self, req: urllib.request.Request) -> str:
        with self._opener.open(req, timeout=self.timeout) as resp:
            return resp.read().decode("windows-1251", errors="replace")

    def search(self, *, theme: str = "", qkind: str = "", solved: str = "",
               favorite: str = "", qid: str = "", blind: str = "") -> str:
        """POST questions.php: включает поиск и фиксирует фильтр в сессии."""
        data = {
            "search": "1", "pagesize": str(self.pagesize), "proj": self.proj,
            "theme": theme, "qkind": qkind, "qlevel": "", "qsstruct": "", "qpos": "",
            "qid": qid, "zid": "", "solved": solved, "favorite": favorite, "blind": blind,
        }
        page = self._read(urllib.request.Request(
            BASE + "questions.php", data=urllib.parse.urlencode(data).encode()))
        m = re.search(r"setQCount\((\d+)", page)
        self.total = int(m.group(1)) if m else 0
        return page

    def page(self, n: int) -> str:
        qs = urllib.parse.urlencode({"proj": self.proj, "page": n, "pagesize": self.pagesize})
        return self._read(urllib.request.Request(BASE + "questions.php?" + qs))

    @staticmethod
    def split_blocks(page: str) -> list[str]:
        return [p for p in _SPLIT_RE.split(page) if p.startswith('<div class="qblock')]

    def blocks(self, max_pages: int | None = None, **filters: str) -> Iterator[dict[str, Any]]:
        """Все задания и стимулы подряд (стимул приходит перед своими заданиями)."""
        first = self.search(**filters)
        total_pages = -(-(self.total or 0) // self.pagesize) if self.total else 1
        if max_pages:
            total_pages = min(total_pages, max_pages)
        stimulus: dict[str, Any] | None = None
        for block in self.split_blocks(first):
            item = parse_block(block, self.proj, stimulus)
            if item["kind"] == "stimulus":
                stimulus = item
            yield item
        for n in range(1, total_pages):
            time.sleep(self.delay)
            blocks = self.split_blocks(self.page(n))
            if not blocks:
                break
            for block in blocks:
                item = parse_block(block, self.proj, stimulus)
                if item["kind"] == "stimulus":
                    stimulus = item
                yield item

    def tasks(self, **kw: Any) -> Iterator[dict[str, Any]]:
        for item in self.blocks(**kw):
            if item["kind"] == "task":
                yield item


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Парсер открытого банка заданий ЕГЭ (ege.fipi.ru/bank)")
    ap.add_argument("--proj", help="предмет (см. --list-subjects) или proj-код")
    ap.add_argument("--theme", default="", help="коды КЭС через запятую, напр. 1.1,1.2")
    ap.add_argument("--qkind", default="", help="тип задания, напр. ILI_STD_SHORT")
    ap.add_argument("--pages", type=int, default=1, help="сколько страниц (по 100 заданий)")
    ap.add_argument("--delay", type=float, default=0.5, help="пауза между запросами, сек")
    ap.add_argument("--verify-ssl", action="store_true",
                    help="проверять сертификат (нужен российский корневой CA Минцифры)")
    ap.add_argument("--dump", type=Path, help="куда сохранить JSON")
    ap.add_argument("--list-subjects", action="store_true", help="показать предметы и qkind")
    args = ap.parse_args(argv)

    if args.list_subjects:
        for name, proj in PROJECTS.items():
            print(f"{proj}  {name}")
        print("\nqkind:")
        for code, label in QKINDS.items():
            print(f"  {code:22} {label}")
        return 0
    if not args.proj:
        ap.error("нужен --proj (или --list-subjects)")

    bank = FipiBank(args.proj, delay=args.delay, insecure=not args.verify_ssl)
    try:
        items = list(bank.tasks(max_pages=args.pages, theme=args.theme, qkind=args.qkind))
    except ssl.SSLCertVerificationError:
        print("SSL: нет доверия к сертификату ege.fipi.ru (российский CA Минцифры). "
              "Установите корневой сертификат или уберите --verify-ssl.", file=sys.stderr)
        return 2

    by_type: dict[str, int] = {}
    for t in items:
        by_type[t["answer_type"] or "?"] = by_type.get(t["answer_type"] or "?", 0) + 1
    print(f"proj={bank.proj}  всего в банке: {bank.total}  забрано: {len(items)}")
    for name, n in sorted(by_type.items(), key=lambda kv: -kv[1]):
        print(f"  {n:5d}  {name}")
    if items:
        t = items[0]
        print(f"\nПример: {t['number']} | {t['answer_type']} | КЭС: {'; '.join(t['kes'])[:90]}")
        print("  ", (t["statement_text"][:280] + "...").replace("\n", " "))
        for opt in t["options"][:3]:
            print(f"   {opt['n']}) {opt['text'][:90]}")
        for it in t["items"][:4]:
            print(f"   {it['label']}) {it['text'][:70]}")
        if t["stimulus"]:
            print("   стимул:", t["stimulus"]["text"][:90].replace("\n", " "), "...")
        if t["images"]:
            print("   img:", t["images"][0]["url"])

    if args.dump:
        args.dump.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nJSON: {args.dump} ({args.dump.stat().st_size} байт)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
