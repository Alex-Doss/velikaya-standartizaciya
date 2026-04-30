# Публикация на GitHub из Cursor

В проект добавлен скрипт `tools/publish.ps1`, который делает:

1. `git add -A`
2. `git commit`
3. `git pull --rebase --autostash`, если ветка уже отслеживает GitHub
4. `git push -u origin <branch>`

Секреты и токены в репозиторий не записываются. Авторизация должна идти через Cursor, Git Credential Manager, GitHub CLI или стандартный вход GitHub.

Если нужно использовать токен без сохранения в Git, задайте его только в текущей сессии терминала:

```powershell
$env:GITHUB_TOKEN = "your-token"
```

`publish.ps1` также понимает переменную `GH_TOKEN`.

## Ручная публикация

В Cursor откройте командную палитру:

`Terminal: Run Task` -> `GitHub: publish changes`

Или выполните в терминале:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\publish.ps1 -Message "Update research structure"
```

## Автопубликация при сохранении

Надежный вариант без дополнительных расширений:

`Terminal: Run Task` -> `GitHub: start auto publish watcher`

Эта задача запускает `tools/watch-and-publish.ps1`. Пока терминал открыт, скрипт следит за изменениями файлов и вызывает `tools/publish.ps1 -Auto`.

Скрипт:

- пропускает запуск, если изменений нет;
- не запускается чаще одного раза в 120 секунд;
- не хранит токен в настройках;
- пишет временные lock/timestamp-файлы только в `.git/`.

## Опционально: Run on Save

В `.vscode/settings.json` также оставлена настройка для расширения `Run on Save`. В текущей проверке Cursor CLI не смог найти `emeraldwalk.runonsave` в marketplace, поэтому основной способ для этого проекта - встроенная задача `GitHub: start auto publish watcher`.

Если в вашей сборке Cursor расширение доступно, его можно попробовать установить:

```powershell
cursor --install-extension emeraldwalk.runonsave
```

Или вручную:

1. Откройте Extensions в Cursor.
2. Найдите `Run on Save` от `emeraldwalk`.
3. Установите расширение.
4. Перезапустите Cursor.

Для удобной работы с Git рекомендованы расширения из `.vscode/extensions.json`.

## Если GitHub просит логин

Войдите в GitHub в Cursor или выполните один из вариантов:

```powershell
gh auth login
```

или настройте Git Credential Manager при первом `git push`.
