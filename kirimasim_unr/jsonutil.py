"""Strict JSON reading, field checks, canonical encoding and hashing."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Iterable

from .errors import InputError

U32 = (1 << 32) - 1
U64 = (1 << 64) - 1


class _DuplicateKey(Exception):
    def __init__(self, key: str):
        super().__init__(key)
        self.key = key


class _Constant(Exception):
    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKey(key)
        result[key] = value
    return result


def _reject_constant(name: str) -> Any:
    raise _Constant(name)


def _finite(number: str) -> float:
    value = float(number)
    if not math.isfinite(value):
        raise _Constant(number)
    return value


def _check_utf8(value: Any) -> None:
    """Escaped lone UTF-16 surrogates decode in Python but cannot be published as UTF-8."""
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            item.encode("utf-8")
        elif isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def load_json(data: bytes, source: str) -> Any:
    """Parse UTF-8 JSON, rejecting duplicate keys, NaN and Infinity."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise InputError(source, None, f"UTF-8 として読めません（{error.start} バイト目）") from None
    if not text.strip():
        raise InputError(source, None, "空のファイルです")
    try:
        doc = json.loads(text, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant, parse_float=_finite)
        if "\\ud" in text or "\\uD" in text:
            _check_utf8(doc)
        return doc
    except _DuplicateKey as error:
        raise InputError(source, None, f"JSON のキー {error.key!r} が重複しています") from None
    except _Constant as error:
        raise InputError(source, None, f"JSON では使えない値 {error.name} があります") from None
    except json.JSONDecodeError as error:
        raise InputError(
            source, None, f"JSON として読めません（{error.lineno} 行 {error.colno} 列: {error.msg}）"
        ) from None
    except UnicodeEncodeError:
        raise InputError(source, None, "JSON に対になっていないサロゲートがあります") from None
    except ValueError:
        raise InputError(source, None, "JSON の整数の桁数が処理系の上限を超えています") from None
    except RecursionError:
        raise InputError(source, None, "JSON の入れ子が深すぎます") from None


class JsonError(Exception):
    """A tool's output that is not the strict JSON UNR accepts."""


def load_json_strict(data: bytes) -> Any:
    """``load_json`` for the outputs of other tools: raises JsonError, not InputError."""
    try:
        return load_json(data, "JSON")
    except InputError as error:
        raise JsonError(error.message) from None


def join(field: str | None, key: str | int) -> str:
    if isinstance(key, int):
        return f"{field}[{key}]"
    return f"{field}.{key}" if field else key


def require_object(
    value: Any,
    source: str,
    field: str | None,
    required: Iterable[str],
    optional: Iterable[str] = (),
    allow_unknown: bool = False,
) -> dict[str, Any]:
    """Check that ``value`` is an object with the given keys."""
    if type(value) is not dict:
        raise InputError(source, field or "（文書全体）", "JSON のオブジェクトではありません")
    required = tuple(required)
    for key in required:
        if key not in value:
            raise InputError(source, join(field, key), "必須の項目がありません")
    if not allow_unknown:
        known = set(required) | set(optional)
        for key in value:
            if key not in known:
                raise InputError(source, join(field, key), "未知の項目です")
    return value


def require_list(value: Any, source: str, field: str) -> list[Any]:
    if type(value) is not list:
        raise InputError(source, field, "JSON の配列ではありません")
    return value


def require_text(value: Any, source: str, field: str) -> str:
    if type(value) is not str:
        raise InputError(source, field, "文字列ではありません")
    if not value:
        raise InputError(source, field, "空の文字列です")
    return value


def require_uint(
    value: Any, source: str, field: str, limit: int = U64, minimum: int = 0
) -> int:
    """Check a JSON integer; booleans and floats are not integers."""
    if type(value) is bool:
        raise InputError(source, field, "真偽値は整数として扱いません")
    if type(value) is not int:
        raise InputError(source, field, "整数ではありません")
    if value < 0:
        raise InputError(source, field, "負の値です")
    if value > limit:
        if limit == U64:
            raise InputError(source, field, "符号なし64ビットの範囲を超えています")
        if limit == U32:
            raise InputError(source, field, "符号なし32ビットの範囲を超えています")
        raise InputError(source, field, f"{minimum}〜{limit} の範囲外です")
    if value < minimum:
        raise InputError(source, field, f"{minimum} 以上でなければなりません")
    return value


def canonical(value: Any) -> bytes:
    """UTF-8, sorted keys, no spaces, array order kept (spec IN-04)."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(value: Any) -> str:
    return sha256_hex(canonical(value))


def dump_document(value: Any) -> bytes:
    """The bytes of an output document: indented UTF-8 with a final newline."""
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
