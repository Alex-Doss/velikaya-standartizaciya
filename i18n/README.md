# Internationalization Model

This folder defines how the project becomes multilingual without mixing languages inside one document tree.

## Canonical Source

The canonical working source is Russian:

- root `README.md`;
- `paper/`;
- `methodology/`;
- `domains/`;
- `standards/`;
- `automation-architecture/`;
- `implementation/`;
- `research/`;
- `ethics-and-law/`.

Localized entry points and translations live in `docs/<language-code>/`.

## Language Codes

Use ISO-style short codes:

- `ru` - Russian;
- `en` - English;
- `de` - German;
- `uk` - Ukrainian.

Future examples: `fr`, `pl`, `es`, `zh-Hans`, `ar`.

## Adding a New Language

1. Create `docs/<language-code>/README.md`.
2. Copy `templates/language-readme-template.md`.
3. Add the language to `i18n/languages.yml`.
4. Add rows to `i18n/translation-status.csv`.
5. Add key terms to `i18n/glossary.csv`.
6. Keep file paths parallel to the canonical Russian source when possible.

## Translation Policy

- Preserve scientific meaning over literal wording.
- Keep the same headings when a chapter is a direct translation.
- Mark partial translations explicitly in `translation-status.csv`.
- Use Russian as fallback until a translated file is complete.
- Do not translate identifiers, paths or standard IDs unless a local standard requires it.
