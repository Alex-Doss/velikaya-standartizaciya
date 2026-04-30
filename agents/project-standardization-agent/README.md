# Project Standardization Agent

Локальный GUI-агент для поиска старых и новых проектов на компьютере, предварительной оценки, приведения к общему стандарту и публикации результата в выбранную ветку GitHub.

Агент создан для следующего этапа «Великой Стандартизации»: постепенно прогонять личные проекты через единый стандарт описания, безопасности, структуры, документации и публикации.

## Что умеет

- искать одиночные `.py` и `.php` файлы;
- искать каталоги проектов со сложной структурой;
- оценивать найденные проекты по признакам готовности и риска;
- находить возможные секреты до публикации;
- создавать стандартизированную копию проекта без изменения оригинала;
- добавлять `PROJECT_STANDARD.yml`, `STANDARDIZATION_REPORT.md`, `README_STANDARDIZATION.md`;
- добавлять базовые файлы качества для Python/PHP, если их нет;
- публиковать результат в отдельную ветку GitHub;
- работать по расписанию через GUI.

## Безопасность

Оригинальные проекты не изменяются. Агент копирует выбранный проект в локальную рабочую зону и дорабатывает копию.

Секреты хранятся вне репозитория. Локальный config создан вне `velikaya-standartizaciya`:

```text
D:\VELIKAYA STANDARTISACIYA\.config\project-standardization-agent\config.json
```

В репозиторий добавлен только безопасный пример:

```text
agents/project-standardization-agent/config.example.json
```

## Запуск

Из корня репозитория:

```powershell
python .\agents\project-standardization-agent\src\project_standardization_agent.py
```

Или с явным config:

```powershell
python .\agents\project-standardization-agent\src\project_standardization_agent.py --config "D:\VELIKAYA STANDARTISACIYA\.config\project-standardization-agent\config.json"
```

## Рабочий процесс

1. Добавить каталоги или диски для поиска.
2. Нажать `Scan`.
3. Посмотреть оценку кандидатов.
4. Выбрать проект.
5. Нажать `Standardize selected`.
6. Проверить созданный пакет.
7. Нажать `Publish selected package`.

## Ветка

Этот агент публикуется в ветке:

```text
agent/project-standardization-agent
```
