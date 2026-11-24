# Translations

The interface is written in British English. A translation is a Qt file
`mycelia_<language>.qm` placed in this folder (for example `mycelia_it.qm`);
it is loaded at start when it matches the system's language.

To prepare one:

```sh
uv run pyside6-lupdate src/mycelia/gui -extensions py -ts src/mycelia/gui/translations/mycelia_it.ts
uv run pyside6-linguist src/mycelia/gui/translations/mycelia_it.ts   # translate
uv run pyside6-lrelease src/mycelia/gui/translations/mycelia_it.ts
```
