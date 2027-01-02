# Languages

The site is written in English and also speaks Spanish. People pick a language under Settings. Visitors get the one their browser asks for, and can switch at the bottom of a page. This page is for whoever changes the site or adds a language.

## How it works

Pages and messages stay in English in the code. For another language, each finished sentence is looked up in text files, such as `carpeinkem/languages/es/journal.txt`. A file has English on one line, the translation on the next, and then an empty line:

```
Nothing on the shelf from {year}.
No hay nada en el estante de {year}.
```

- **Templates need no marks.** While a page is made, everything a template fills in is marked, so the site knows which words are its own. What someone typed is never looked up. English pages skip all of this.
- **In the code**, `say("Saved.")` looks up a sentence, and `say("On {name}", name=title)` one with something short around what's filled in.
- **Words in tables** of the code, like `KINDS = {"cat": "Cat"}`, are looked up when they're shown. The table needs a name in capitals.
- **Words in scripts** go in `scripts.txt`.
- **Dates** use `dates.write(day, "%A, %B %-d")`, never `strftime`, when they're made in the code. In templates, `strftime` is fine.
- **Puns, quotes, words of the day and cards** aren't translated. Each language has its own in its `own` folder.
- **Typing events** in Spanish is in `typed.py`, which turns the words for days and times into English before they're read.

A sentence that isn't in the files shows in English.

## When you change or add a page

Run this to see which sentences have no translation yet:

```
python -m carpeinkem.languages.find es
```

Add each to the file for its page. The tests fail while one is missing. What the files can have:

- `{name}` is something that's filled in. A translation can move it, and `{name!}` also looks up what goes there.
- `{%A}`, `{%B}` and the like are parts of a date.
- `<a>` and `</a>` are around a link, and `<a2>` is the second one.
- `weather: Clear` is for a word that means something else in another file.

Don't put a sentence together from parts, such as `"Add " + name`. Other languages need another order.

## Add a language

1. Add its code and name to `LANGUAGES` in `carpeinkem/languages/__init__.py`.
2. Add its days, months and date order to `carpeinkem/languages/dates.py`.
3. Copy the `es` folder, and translate every file in it. Write new puns in `own`.
4. Run the command above with the new code, and then the tests.

Typing events in a new language needs its own words in `typed.py`. Without them, people can still type events in English.
