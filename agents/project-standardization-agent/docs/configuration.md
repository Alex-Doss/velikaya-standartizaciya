# Configuration

Локальный config хранится вне репозитория:

```text
D:\VELIKAYA STANDARTISACIYA\.config\project-standardization-agent\config.json
```

## Поля

- `github.default_repository_url` - репозиторий, куда публиковать стандартизированные пакеты.
- `github.branch_prefix` - префикс веток публикации.
- `github.token` - GitHub token. Не публикуется.
- `scan.roots` - каталоги или диски для поиска.
- `scan.max_depth` - максимальная глубина обхода.
- `scan.min_score` - минимальная оценка кандидата для автопубликации.
- `standardization.workspace_dir` - локальная рабочая зона для пакетов.
- `standardization.target_directory` - каталог внутри GitHub-репозитория.
- `schedule.interval_minutes` - период запуска.
- `schedule.auto_publish` - разрешить автопубликацию по расписанию.

## Рекомендация

Для первого запуска укажите один небольшой каталог со старыми проектами, выполните ручной scan и только после проверки включайте расписание.
