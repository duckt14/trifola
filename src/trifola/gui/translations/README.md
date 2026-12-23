# Translations

The interface is written in British English. A translation is a Qt file
`trifola_<language>.qm` placed in this folder (for example `trifola_it.qm`);
it is loaded at start when it matches the system's language.

To prepare one:

```sh
uv run pyside6-lupdate src/trifola/gui -extensions py -ts src/trifola/gui/translations/trifola_it.ts
uv run pyside6-linguist src/trifola/gui/translations/trifola_it.ts   # translate
uv run pyside6-lrelease src/trifola/gui/translations/trifola_it.ts
```
