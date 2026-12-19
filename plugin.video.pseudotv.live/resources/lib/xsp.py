#   Copyright (C) 2026 Lunatixz
#
#
# This file is part of PseudoTV Live.
#
# PseudoTV Live is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# PseudoTV Live is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with PseudoTV Live.  If not, see <http://www.gnu.org/licenses/>.
# -*- coding: utf-8 -*-

"""Kodi Smart Playlist (.xsp & inline ?xsp= URL) builder and parser for PseudoTV Live."""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote

from .kodi_compat import translate_path


def build_xsp_url(
    base_db_path: str,
    media_type: str,
    and_rules: list[dict[str, Any]] | None = None,
    or_rules: list[dict[str, Any]] | None = None,
    order_method: str = "random",
    order_dir: str = "ascending",
) -> str:
    """Construct a Kodi videodb:// or musicdb:// URL with an inline ?xsp= JSON filter."""
    xsp: dict[str, Any] = {
        "type": media_type,
        "rules": {},
        "order": {
            "direction": order_dir,
            "method": order_method,
            "ignorearticle": True,
            "useartistsortname": True,
        },
    }
    if and_rules:
        xsp["rules"]["and"] = and_rules
    if or_rules:
        xsp["rules"]["or"] = or_rules
    if not xsp["rules"]:
        del xsp["rules"]
    encoded = quote(json.dumps(xsp, separators=(",", ":")))
    sep = "&" if "?" in base_db_path else "?"
    return f"{base_db_path}{sep}xsp={encoded}"


def parse_xsp_xml(xml_text: str) -> dict[str, Any]:
    """Parse a Kodi .xsp XML file into {type, name, kodi_filter, sort, limit}."""
    root = ET.fromstring(xml_text)
    media_type = (root.attrib.get("type") or "movies").lower()
    name = (root.findtext("name") or "Smart Playlist").strip()
    match_mode = (root.findtext("match") or "all").strip().lower()
    limit_text = (root.findtext("limit") or "0").strip()
    limit = int(limit_text) if limit_text.isdigit() else 0

    order_el = root.find("order")
    sort_method = (order_el.text or "none").strip() if order_el is not None else "none"
    sort_dir = (order_el.attrib.get("direction", "ascending") if order_el is not None else "ascending")

    clauses: list[dict[str, Any]] = []
    for rule_el in root.findall("rule"):
        field = rule_el.attrib.get("field", "")
        operator = rule_el.attrib.get("operator", "contains")
        values = [v.text.strip() for v in rule_el.findall("value") if v.text and v.text.strip()]
        if not values and rule_el.text and rule_el.text.strip():
            values = [rule_el.text.strip()]
        if field and values:
            clauses.append({"field": field, "operator": operator, "value": values})

    kodi_filter: dict[str, Any] | None = None
    if len(clauses) == 1:
        kodi_filter = clauses[0]
    elif len(clauses) > 1:
        op_key = "or" if match_mode == "one" else "and"
        kodi_filter = {op_key: clauses}

    sort_obj = {"method": sort_method, "order": sort_dir} if sort_method != "none" else None
    return {
        "type": media_type,
        "name": name,
        "kodi_filter": kodi_filter,
        "sort": sort_obj,
        "limit": limit,
    }


def load_xsp_file(path: str) -> dict[str, Any] | None:
    """Read and parse a local or special:// .xsp file."""
    real_path = translate_path(path)
    if not os.path.isfile(real_path):
        return None
    try:
        with open(real_path, "r", encoding="utf-8", errors="replace") as fh:
            return parse_xsp_xml(fh.read())
    except Exception:
        return None
