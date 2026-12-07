"""
Rich Message UI builders for the main menu (/start), Instructions,
Default Settings, and My Files.
"""
from __future__ import annotations

from math import ceil
from typing import Any

import settings
from ..db import MediaRecord, UserSettings
from ..media.probe import format_duration
from ..rich import (
    blockquote,
    bold,
    btn,
    button_row,
    code,
    disabled_btn,
    heading,
    kv_table,
    paragraph,
    photo_block,
    rich_message,
)


def build_start_menu() -> dict[str, Any]:
    quote_text = (
        "❖ Отправьте мне любой музыкальный файл 🎧\n"
        "❖ видео 🎥\n"
        "❖ или голосовое сообщение 🗣️\n"
        "❖ и я сделаю из них mp3/голосовое/кружок, поменяю теги и обложку, "
        "вырежу нужный фрагмент и многое другое"
    )
    return rich_message(
        [
            heading("Спасибо за использование бота для работы с mp3! 🙌", size=3),
            blockquote([paragraph(quote_text)]),
            button_row([btn("📚 Инструкция", "m:help")]),
            button_row([btn("⚙️ Настройки", "m:set"), btn("📼 Мои файлы", "m:files:0")]),
        ]
    )


def build_instructions_menu() -> dict[str, Any]:
    return rich_message(
        [
            heading("📚 Инструкции", size=3),
            paragraph("Выберите нужный раздел."),
            button_row([btn("Как пользоваться", "m:help:use")]),
            button_row([btn("Как переслать без имени бота", "m:help:fwd")]),
            button_row([btn("🔙 Назад", "m:home")]),
        ]
    )


def build_instruction_how_to_use() -> dict[str, Any]:
    return rich_message(
        [
            heading("📖 Как пользоваться", size=3),
            blockquote(
                [
                    paragraph(
                        [
                            bold("1. Аудио и голосовые"),
                            "\nОтправьте MP3, FLAC, M4A, WAV или голосовое — откроется ",
                            bold("Аудиоредактор"),
                            ". Можно поменять формат (MP3 ↔ Голосовое), добавить Bassboost, "
                            "Мастеринг, Slowed+Reverb, 8D, изменить скорость, вырезать фрагмент "
                            "и отредактировать теги с обложкой.",
                        ]
                    )
                ]
            ),
            blockquote(
                [
                    paragraph(
                        [
                            bold("2. Видео и кружки"),
                            "\nОтправьте видео или кружок — откроется ",
                            bold("Видеоредактор"),
                            ". Доступны конвертация в кружок, видео, GIF, голосовое или MP3, "
                            "обрезка, скорость, фильтры, поворот, зеркало, замена звука, Bassboost "
                            "и эффекты в конце.",
                        ]
                    )
                ]
            ),
            blockquote(
                [
                    paragraph(
                        [
                            bold("3. Быстрые пресеты"),
                            "\nСохраните своего исполнителя, название и обложку в ",
                            bold("⚙️ Настройках"),
                            " — затем применяйте их в один клик кнопкой «⚙️ Мои настройки» в аудиоредакторе.",
                        ]
                    )
                ]
            ),
            button_row([btn("🔙 Назад", "m:help")]),
        ]
    )


def build_instruction_forward_without_bot() -> dict[str, Any]:
    return rich_message(
        [
            heading("🕵️ Как переслать без имени бота", size=3),
            blockquote(
                [
                    paragraph(
                        [
                            "1. Нажмите ",
                            bold("Переслать"),
                            " на готовом треке, голосовом, видео или кружке.\n"
                            "2. Выберите нужный чат, но пока не отправляйте.\n"
                            "3. Нажмите на плашку пересылаемого сообщения над полем ввода.\n"
                            "4. Выберите ",
                            bold("«Скрыть имя отправителя»"),
                            " и отправьте — сообщение придёт без упоминания бота!",
                        ]
                    )
                ]
            ),
            button_row([btn("🔙 Назад", "m:help")]),
        ]
    )


def build_settings_menu(settings: UserSettings) -> dict[str, Any]:
    cover_status = "установлена" if settings.default_cover_path else "нет"
    return rich_message(
        [
            heading("⚙️ Настройки по умолчанию", size=3),
            kv_table(
                [
                    ("🎤 Исполнитель", settings.default_artist or "нет"),
                    ("🎵 Название", settings.default_title or "нет"),
                    ("🖼 Обложка", cover_status),
                ]
            ),
            button_row([btn("🎤 Исполнитель", "m:set:art"), btn("🎵 Название", "m:set:tit")]),
            button_row([btn("🖼 Обложка", "m:set:cov")]),
            button_row([btn("🔙 Назад", "m:home")]),
        ]
    )


def build_settings_prompt(
    field: str,
    settings: UserSettings,
    *,
    cover_media: str | None = None,
) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = []
    if field == "art":
        blocks.append(heading("🎤 Исполнитель по умолчанию", size=3))
        blocks.append(kv_table([("Сейчас", settings.default_artist or "нет")]))
        blocks.append(paragraph("Пришлите имя исполнителя текстовым сообщением."))
        if settings.default_artist:
            blocks.append(button_row([btn("🗑 Очистить", "m:set:clr_art", style="danger")]))
    elif field == "tit":
        blocks.append(heading("🎵 Название по умолчанию", size=3))
        blocks.append(kv_table([("Сейчас", settings.default_title or "нет")]))
        blocks.append(paragraph("Пришлите название трека текстовым сообщением."))
        if settings.default_title:
            blocks.append(button_row([btn("🗑 Очистить", "m:set:clr_tit", style="danger")]))
    else:
        if cover_media:
            blocks.append(photo_block(cover_media))
        blocks.append(heading("🖼 Обложка по умолчанию", size=3))
        blocks.append(paragraph("Пришлите картинку (фото), которая будет подставляться как обложка по умолчанию."))
        if settings.default_cover_path:
            blocks.append(button_row([btn("🗑 Удалить обложку", "m:set:clr_cov", style="danger")]))

    blocks.append(button_row([btn("⬅️ Назад", "m:set")]))
    return rich_message(blocks)


def _format_file_label(rec: MediaRecord) -> str:
    dur = format_duration(rec.duration)
    if rec.kind in ("video", "video_note"):
        name = rec.original_name
        if len(name) > 36:
            name = name[:35] + "…"
        return f"🎞 {name}"
    if rec.kind == "voice":
        return f"🎤 Голосовое · {dur}"
    if rec.artist and rec.title:
        label = f"{rec.artist} - {rec.title}"
    elif rec.title:
        label = rec.title
    else:
        label = rec.original_name
    if len(label) > 36:
        label = label[:35] + "…"
    return f"🎵 {label} · {dur}"


def build_my_files_menu(
    records: list[MediaRecord],
    total: int,
    page: int,
    *,
    page_size: int = settings.FILES_PAGE_SIZE,
) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = [heading("📼 Мои файлы", size=3)]

    if not records:
        blocks.append(paragraph("Пока нет загруженных файлов. Отправьте аудио, видео, голосовое или кружок!"))
    else:
        for rec in records:
            blocks.append(button_row([btn(_format_file_label(rec), f"m:open:{rec.id}")]))
        blocks.append(paragraph(f"Всего файлов: {total}"))

        total_pages = max(1, ceil(total / page_size))
        if total_pages > 1:
            prev_b = btn("⬅️", f"m:files:{page - 1}") if page > 0 else disabled_btn()
            next_b = btn("➡️", f"m:files:{page + 1}") if page + 1 < total_pages else disabled_btn()
            blocks.append(button_row([prev_b, disabled_btn(f"{page + 1}/{total_pages}"), next_b]))

    blocks.append(button_row([btn("🔙 Назад", "m:home")]))
    return rich_message(blocks)
