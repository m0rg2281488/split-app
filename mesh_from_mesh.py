#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Скачивает расписание из МЭШ (school.mos.ru) и сохраняет в формате «Меш».

Запуск:
    python mesh_from_mesh.py

Перед запуском получите токен aupd_token:
    1. Войдите на https://school.mos.ru в браузере.
    2. Откройте DevTools (F12) -> Application/Хранилище -> Cookies -> school.mos.ru.
    3. Скопируйте значение cookie "aupd_token".
    4. Укажите его переменной окружения MESH_TOKEN или введите при запуске.

Скрипт пишет файл mesh-from-mesh.json рядом с собой. Затем в «Меше»
нажмите «Открыть копию» и выберите этот файл.
"""

import json
import os
import sys
import urllib.request
import urllib.parse
from datetime import date, timedelta

BASE = "https://school.mos.ru/api"
TOKEN_ENV = "MESH_TOKEN"


def ask_token():
    token = os.environ.get(TOKEN_ENV, "").strip()
    if token:
        return token
    try:
        token = input("Вставьте aupd_token из cookies school.mos.ru: ").strip()
    except EOFError:
        token = ""
    if not token:
        print("Токен не указан. Завершение.")
        sys.exit(1)
    return token


def request(token, path, params=None):
    url = BASE + "/" + path.lstrip("/")
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url)
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Cookie", "aupd_token=" + token)
    req.add_header("Accept", "application/json, text/plain, */*")
    req.add_header("X-mes-subsystem", "familypom")
    req.add_header("X-Mes-RoleId", "32")
    req.add_header("Client-Type", "diary-mobile")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def monday_of(d):
    return d - timedelta(days=d.weekday())


def main():
    token = ask_token()

    # 1. Профиль (колледж / СПО).
    family = request(token, "profeducation/family/mobile/v1/profile")
    profile = family.get("profile", {}) or {}
    student_id = profile.get("id")
    children = family.get("children") or []
    if children:
        idx = int(os.environ.get("CHILD_INDEX", "0"))
        idx = max(0, min(idx, len(children) - 1))
        student_id = children[idx].get("id")
        print("Выбран:", children[idx].get("first_name"), children[idx].get("last_name"))
    if not student_id:
        print("Не удалось определить id ученика.")
        sys.exit(1)

    # 2. Даты недели (пн-вс).
    base = date.today()
    if len(sys.argv) > 1:
        try:
            base = date.fromisoformat(sys.argv[1])
        except ValueError:
            print("Дата должна быть в формате ГГГГ-ММ-ДД")
            sys.exit(1)
    monday = monday_of(base)
    dates = [monday + timedelta(days=i) for i in range(7)]
    dates_str = ",".join(d.isoformat() for d in dates)

    # 3. Расписание (краткое).
    resp = request(token, "profeducation/family/mobile/v1/schedule/short", {
        "student_id": student_id,
        "dates": dates_str,
    })
    payload = resp.get("payload") or resp.get("response") or resp
    if not isinstance(payload, list):
        # Некоторые ответы оборачивают в report.data.payload
        payload = (resp.get("report", {}).get("data", {}).get("payload")) or []

    # 4. Сборка subjects + lessons в формате Меш.
    subject_ids = {}
    subjects = []
    lessons = []
    uid_counter = 0

    def new_id():
        nonlocal uid_counter
        uid_counter += 1
        return "m" + str(uid_counter)

    for day_obj in payload:
        day_date_str = day_obj.get("date")
        try:
            d = date.fromisoformat(day_date_str)
        except (TypeError, ValueError):
            continue
        day_idx = d.weekday()  # 0=Пн .. 6=Вс, совпадает с Меш
        for les in (day_obj.get("lessons") or []):
            subject_name = (les.get("subject_name") or "").strip()
            if not subject_name:
                continue
            if subject_name not in subject_ids:
                sid = new_id()
                subject_ids[subject_name] = sid
                subjects.append({"id": sid, "name": subject_name})
            # время
            bt = les.get("begin_time")
            et = les.get("end_time")
            # begin_time может быть datetime-строкой
            start = ""
            end = ""
            if isinstance(bt, str):
                # "2025-09-01T09:00:00" или "09:00"
                if "T" in bt:
                    start = bt.split("T")[1][:5]
                else:
                    start = bt[:5]
            if isinstance(et, str):
                if "T" in et:
                    end = et.split("T")[1][:5]
                else:
                    end = et[:5]
            if not start:
                continue
            if not end or end <= start:
                # +45 минут
                hh, mm = start.split(":")
                total = int(hh) * 60 + int(mm) + 45
                end = f"{total // 60:02d}:{total % 60:02d}"
            lesson = {
                "id": new_id(),
                "subjectId": subject_ids[subject_name],
                "day": day_idx,
                "type": "Урок",
                "start": start,
                "end": end,
                "room": "",
                "homework": "",
                "done": False,
            }
            lessons.append(lesson)

    state = {"subjects": subjects, "lessons": lessons}

    out_path = os.environ.get("MESH_OUTPUT", "mesh-from-mesh.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    print(f"Сохранено: {len(lessons)} занятий, {len(subjects)} предметов -> {out_path}")
    print("Теперь в «Меше» нажмите «Открыть копию» и выберите этот файл.")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}: {e.reason}")
        if e.code == 401:
            print("Токен устарел или неверен. Получите новый aupd_token.")
        sys.exit(1)
    except Exception as e:
        print("Ошибка:", repr(e))
        sys.exit(1)
