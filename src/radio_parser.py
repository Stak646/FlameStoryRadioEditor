from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict


def normalize_path(value: str | None) -> str:
    text = str(value or "")
    text = text.replace('\\', '/').replace('./', '').strip()
    while text.startswith('/'):
        text = text[1:]
    return text


def slugify(value: str | None) -> str:
    text = str(value or '').strip().lower()
    text = re.sub(r'[^a-z0-9_\-\s]+', '', text)
    text = re.sub(r'[\s\-]+', '-', text).strip('-')
    return text or 'station'


def repair_json_like(text: str) -> str:
    fixed = text.replace('\ufeff', '').replace('\r\n', '\n')
    for _ in range(10):
        prev = fixed
        fixed = re.sub(r'([}\]"0-9])(\s*\n\s*["{\[])', r'\1,\2', fixed)
        fixed = re.sub(r',\s*([}\]])', r'\1', fixed)
        if fixed == prev:
            break
    return fixed


def validate_model(model: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(model, dict) or not isinstance(model.get('radio'), list):
        raise ValueError('Файл не похож на radio.dat: отсутствует массив radio[]')

    normalized = {'radio': []}
    for station in model.get('radio', []):
        if not isinstance(station, dict):
            continue
        station_name = str(station.get('name', '')).strip()
        station_display = str(station.get('displayName', station_name)).strip()
        station_icon = normalize_path(station.get('icon', ''))
        tracks = []
        for track in station.get('tracks', []) if isinstance(station.get('tracks'), list) else []:
            if not isinstance(track, dict):
                continue
            tracks.append(
                {
                    'name': str(track.get('name', '')).strip(),
                    'filename': normalize_path(track.get('filename', '')),
                    'volume': str(track.get('volume', '1.0')).strip() or '1.0',
                    'length': str(track.get('length', '0')).strip() or '0',
                }
            )
        normalized['radio'].append(
            {
                'name': station_name,
                'displayName': station_display,
                'icon': station_icon,
                'tracks': tracks,
            }
        )
    return normalized


def parse_radio_text(text: str) -> Dict[str, Any]:
    repaired = repair_json_like(text)
    model = json.loads(repaired)
    return validate_model(model)


def load_radio_file(path: str | Path) -> Dict[str, Any]:
    file_path = Path(path)
    return parse_radio_text(file_path.read_text(encoding='utf-8'))


def dumps_radio(model: Dict[str, Any]) -> str:
    validated = validate_model(model)
    return json.dumps(validated, ensure_ascii=False, indent=2)
