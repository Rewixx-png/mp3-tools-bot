"""
Typed builders for Telegram Bot API 10.5 Rich Messages (`InputRichMessage`,
`InputRichBlock*`, `RichText*`, `RichMessageButton`).
"""
from __future__ import annotations

from typing import Any

BLANK_BTN_TEXT = "\u2800"  # Braille blank: invisible, not stripped by Telegram API


# ── RichText helpers ──────────────────────────────────────────────────────────

def bold(text: Any) -> dict[str, Any]:
    return {"type": "bold", "text": text}


def italic(text: Any) -> dict[str, Any]:
    return {"type": "italic", "text": text}


def code(text: Any) -> dict[str, Any]:
    return {"type": "code", "text": text}


def underline(text: Any) -> dict[str, Any]:
    return {"type": "underline", "text": text}


def link(text: Any, url: str) -> dict[str, Any]:
    return {"type": "url", "text": text, "url": url}


# ── RichMessageButton builders ────────────────────────────────────────────────

def btn(
    text: str,
    callback_data: str,
    *,
    style: str | None = None,
) -> dict[str, Any]:
    """Callback button inside a Rich Message (`RichMessageButton`)."""
    encoded = callback_data.encode("utf-8")
    if not (1 <= len(encoded) <= 64):
        raise ValueError(f"callback_data must be 1-64 UTF-8 bytes, got {len(encoded)}: {callback_data!r}")
    obj: dict[str, Any] = {
        "text": text,
        "callback_data": callback_data,
    }
    if style:
        obj["style"] = style
    return obj


def toggle_btn(
    label: str,
    callback_data: str,
    *,
    active: bool,
) -> dict[str, Any]:
    """Button with checkmark + primary highlight when selected."""
    if active:
        return btn(f"✓ {label}", callback_data, style="primary")
    return btn(label, callback_data)


def disabled_btn(text: str = BLANK_BTN_TEXT, *, style: str | None = None) -> dict[str, Any]:
    """Non-interactive button (`DisabledButton`)."""
    obj: dict[str, Any] = {
        "text": text or BLANK_BTN_TEXT,
        "disabled": {},
    }
    if style:
        obj["style"] = style
    return obj


def url_btn(text: str, url: str, *, style: str | None = None) -> dict[str, Any]:
    obj: dict[str, Any] = {"text": text, "url": url}
    if style:
        obj["style"] = style
    return obj


def copy_btn(text: str, copy_text: str, *, style: str | None = None) -> dict[str, Any]:
    obj: dict[str, Any] = {"text": text, "copy_text": {"text": copy_text[:256]}}
    if style:
        obj["style"] = style
    return obj


# ── InputRichBlock builders ───────────────────────────────────────────────────

def photo_block(media: str, *, has_spoiler: bool = False) -> dict[str, Any]:
    """
    `InputRichBlockPhoto` where `media` is either `"attach://<name>"`
    (multipart upload) or an existing Telegram `file_id`.
    """
    photo: dict[str, Any] = {"type": "photo", "media": media}
    if has_spoiler:
        photo["has_spoiler"] = True
    return {"type": "photo", "photo": photo}


def heading(text: Any, size: int = 3) -> dict[str, Any]:
    """`InputRichBlockSectionHeading` (size 1=largest .. 6=smallest)."""
    return {"type": "heading", "text": text, "size": max(1, min(6, size))}


def paragraph(text: Any) -> dict[str, Any]:
    """`InputRichBlockParagraph`."""
    return {"type": "paragraph", "text": text}


def footer(text: Any) -> dict[str, Any]:
    """`InputRichBlockFooter`."""
    return {"type": "footer", "text": text}


def divider() -> dict[str, Any]:
    """`InputRichBlockDivider`."""
    return {"type": "divider"}


def blockquote(blocks: list[dict[str, Any]], *, credit: Any | None = None) -> dict[str, Any]:
    """`InputRichBlockBlockQuotation`."""
    obj: dict[str, Any] = {"type": "blockquote", "blocks": blocks}
    if credit is not None:
        obj["credit"] = credit
    return obj


def expandable_blockquote(blocks: list[dict[str, Any]], *, credit: Any | None = None) -> dict[str, Any]:
    """`InputRichBlockExpandableBlockQuotation` (Bot API 10.5 `blocks` schema)."""
    obj: dict[str, Any] = {"type": "expandable_blockquote", "blocks": blocks}
    if credit is not None:
        obj["credit"] = credit
    return obj


def kv_table(
    rows: list[tuple[Any, Any]],
    *,
    compact: bool = True,
    striped: bool = True,
    bordered: bool = False,
) -> dict[str, Any]:
    """Two-column key-value `InputRichBlockTable` (left label, right value)."""
    cells = [
        [
            {"text": k, "align": "left", "valign": "middle"},
            {"text": v, "align": "right", "valign": "middle"},
        ]
        for k, v in rows
    ]
    obj: dict[str, Any] = {"type": "table", "cells": cells}
    if compact:
        obj["is_compact"] = True
    if striped:
        obj["is_striped"] = True
    if bordered:
        obj["is_bordered"] = True
    return obj


def button_row(
    buttons: list[dict[str, Any]],
    *,
    align: str | None = None,
) -> dict[str, Any]:
    """`InputRichBlockButtons` (1-8 buttons in a single row inside the message)."""
    if not (1 <= len(buttons) <= 8):
        raise ValueError(f"InputRichBlockButtons requires 1-8 buttons, got {len(buttons)}")
    obj: dict[str, Any] = {"type": "buttons", "buttons": buttons}
    if align:
        obj["align"] = align
    return obj


def close_row(callback_data: str) -> dict[str, Any]:
    """Right-aligned `✕` dismiss button at the top of editor cards."""
    return button_row([btn("✕", callback_data)], align="right")


def rich_message(
    blocks: list[dict[str, Any]],
    *,
    skip_entity_detection: bool = True,
) -> dict[str, Any]:
    """Top-level `InputRichMessage` object using structured `blocks`."""
    obj: dict[str, Any] = {"blocks": blocks}
    if skip_entity_detection:
        obj["skip_entity_detection"] = True
    return obj


def extract_first_photo_file_id(message: dict[str, Any] | None) -> str | None:
    """
    Extract the largest `file_id` from the first `RichBlockPhoto` in a returned
    `Message.rich_message` so subsequent edits can reuse it without re-uploading.
    """
    if not isinstance(message, dict):
        return None
    rm = message.get("rich_message")
    if not isinstance(rm, dict):
        return None
    for block in rm.get("blocks", []):
        if isinstance(block, dict) and block.get("type") == "photo":
            photos = block.get("photo")
            if isinstance(photos, list) and photos:
                return photos[-1].get("file_id")
    return None
