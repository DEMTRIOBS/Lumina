<div align="center">

<img src="arte/lumina@2x.png" alt="Lumina — a reader for real books" width="720">

Turns PDF and EPUB into a real book you can read in split screen.

[Português](README.md) · **English**

[![CI](https://github.com/DEMTRIOBS/Lumina/actions/workflows/ci.yml/badge.svg)](https://github.com/DEMTRIOBS/Lumina/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/DEMTRIOBS/Lumina?label=download)](https://github.com/DEMTRIOBS/Lumina/releases/latest)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0B1024)
![Python](https://img.shields.io/badge/Python-3.13-6A58DC)

<br><img src="docs/capturas/estante.png" alt="Lumina's bookshelf" width="820">

</div>

This is not a PDF viewer. Lumina takes apart the rigid layout of the page and
rebuilds the text as a book: paragraphs put back together, hyphenation undone,
headers and footers removed, **justified text** and typography under your
control — in a column that fits half a screen, next to your editor, your
browser or your class.

> **Language:** the app's interface is in Brazilian Portuguese. This page
> shows the names of buttons and menus as they appear on screen, with the
> English meaning in parentheses. Books in any language are read normally.

<div align="center">
<img src="docs/demo-en.gif" alt="Lumina demo: bookshelf, reading, themes, code, half screen and phone" width="820">
</div>

## Highlights

- **Real reflow** — joins the lines a PDF delivers loose (Word, web
  generators, EPUB), undoes hyphenation, removes headers, footers and
  watermarks, and recognises headings, lists, quotes, captions and code.
- **Justified text** on both margins, with the last line of the paragraph
  left-aligned, as in a book — recalculated for every window width.
- **Flip or scroll** — the *Folhear* (flip) mode fits the text to the screen
  and turns it sheet by sheet, with no cut line and no orphan heading at the
  bottom; *Rolagem contínua* (continuous scrolling) joins one page to the next
  like running text.
- **PDF and EPUB** — EPUB goes through the same engine: chapters, table of
  contents, code, figures, highlights and progress. Password-protected PDFs
  and scanned pages (using Windows' own OCR) too.
- **Text that flows** — no gap at the end of each page and no word split
  between pages; in a wide window, two sheets side by side.
- **Study with VS Code beside you** — the assistant reads the file open in
  the editor and explains the page applied to your code; one click sends the
  book's code block to VS Code.
- **Spaced repetition** of your highlights (as in Anki), reading statistics,
  dictionary and translation of the selection.
- **The AI you choose** — Claude (Haiku, Sonnet, Opus), OpenAI, Gemini or a
  local model, whichever fits your budget.
- **Figures in the right place**, including vector diagrams; one click opens
  them at full size.
- **Code as in an editor** — 14 languages with syntax highlighting, the PDF's
  line numbers removed, copy/collapse per block.
- **Made for split screen** — snap to half the screen, column mode, always on
  top, opacity, all from the keyboard.
- **Study** — highlights, notes, bookmarks, whole-book search, jump history
  (`Alt+←`) and **export to Markdown** (`Ctrl+E`).
- **Talk to the book** — answers taken from the text itself, with the source
  pages; works with a local model (no key) or Claude, OpenAI and Gemini.
- **Read aloud**, Dark, Light, Sepia, Night and High Contrast themes, and
  resuming exactly on the line where you stopped.

<table>
<tr>
<td><img src="docs/capturas/leitura-figura.png" alt="Reading with a figure"></td>
<td><img src="docs/capturas/leitura-codigo.png" alt="Code block"></td>
</tr>
<tr>
<td><img src="docs/capturas/tema-sepia.png" alt="Sepia theme, justified text"></td>
<td align="center"><img src="docs/capturas/tela-dividida.png" alt="Half screen" width="300"></td>
</tr>
</table>

## Download

The [Releases](https://github.com/DEMTRIOBS/Lumina/releases/latest) page has
two files — pick one:

| File | Who it is for |
|---|---|
| **`LuminaSetup-x.y.exe`** (installer) | Recommended. Installs for your user only, without asking for an administrator password, in `%LOCALAPPDATA%\Programs\Lumina`. Creates a Start menu shortcut (and, if you want, one on the desktop), appears under **Open with** for PDF and EPUB and has an uninstaller in *Settings → Apps*. |
| **`Lumina.exe`** (portable) | A single file that runs on Windows 10/11 without installing anything — good for a USB stick or a PC where you cannot install software. To open a PDF with it, use **Open with → Choose another app**. |

The installer does **not** replace your default PDF reader: Lumina only joins
the *Open with* list (and *Settings → Default apps*, if you want to choose it
there). For EPUB there is a checkbox during installation. Library, highlights
and notes live in `%APPDATA%\Lumina` in both versions, and uninstalling does
not delete that data.

**Updates:** once a day Lumina checks the Releases page (one anonymous request
to GitHub, sending no data at all), also when it stays open for days on end,
and, if there is a new version, shows a
notice with **Atualizar** (Update). It downloads the right file for your copy,
closes, swaps it and reopens by itself. You can turn this off or check right
away in *Configurações → Sobre* (Settings → About).

**Windows warning (SmartScreen):** Lumina is free and the executable has no
paid digital signature, so on first run Windows may show *"Windows protected
your PC"*. Click **More info** → **Run anyway**. The entire source code is in
this repository and both files are built by GitHub Actions itself from it
(see `.github/workflows/release.yml`).

## Running from source

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

### Building the executable

```powershell
pip install -r requirements-dev.txt
python build.py
```

The result is `dist\Lumina.exe` (~40 MB). To publish a version, create a tag
(`git tag v2.1 && git push origin v2.1`): GitHub builds the executable and
attaches it to the Releases page by itself.

### Tests

```powershell
python -m unittest discover -s tests -v
```

The tests generate minimal in-memory PDFs that reproduce real problems found
in books (loose lines, white backgrounds behind the text, code line numbers,
watermark × figures) and run on every push in GitHub Actions.

To check the engine against real books (a file, a folder, or the whole
library, opened read-only):

```powershell
python tools/verificar_motor.py folder_of_books --json after.json
python tools/verificar_motor.py --comparar before.json after.json
```

It counts, per book, the signs of damaged text (sentence cut in half, stray
number, lost heading, page that lost text…) and flags whatever got worse
between two versions of the engine.

---

## Made for split screen

| Shortcut | What it does |
| --- | --- |
| `Ctrl+Shift+←` / `→` | Snaps to exactly half the screen |
| `Alt+C` | Column mode: a narrow strip against the right edge, always visible |
| `Ctrl+Shift+↑` / `↓` | Maximise / restore |
| `Ctrl+T` | Keeps it above other windows |
| `Ctrl+[` / `Ctrl+]` | Less / more opacity |
| `F11` | Focus mode: only the text |

The window remembers its size and position between sessions. Below 720 px the
interface folds itself away: the title leaves the bar, the side panels close
and the text column readjusts.

## Reading

| Shortcut | What it does |
| --- | --- |
| `→` / `Space` | Forward (scrolls, and turns the page at its end) |
| `←` / `Shift+Space` | Back |
| Mouse wheel | Scrolls; at the end of the page, turns it by itself |
| `Home` / `End` | First / last page |
| `Ctrl+G` | Go to a page by number |
| `Alt+←` / `Alt+→` | Undo / redo the last **jump** (table of contents, search, Ctrl+G, AI answer) — as in a browser. With no history, `Alt+←` goes back to the bookshelf |
| `Ctrl +` / `Ctrl -` | Font size |
| `Ctrl+P` | Typography: theme, font, size, line spacing, column width |

When you reopen a book, reading resumes **on the same line** where you
stopped — not just the same page.

The **column width is measured in characters** (68 by default, the classic
readability range), not in pixels — so the text stays comfortable both in full
screen and in a 450 px strip.

### Figures in the right place

Each illustration appears **at the point of the text where it sits on the
page** — if the book puts the figure between two paragraphs, that is where it
stays. Three fixes come with it that you only notice when they are missing:

- a figure sliced into several pieces by the PDF (maps and screenshots almost
  always come like that) is reassembled into a single image;
- logos and watermarks, which repeat page after page in the same spot, are
  left out of the reading;
- a **vector diagram** (flowchart, chart, schematic) comes back whole. Before,
  the drawing was ignored and only its inner labels were left, scattered as
  loose words in the middle of the prose;
- a **chart with its labels written on top** (axes, country names, flowchart
  boxes) comes in as one figure with its labels, instead of leaving "GDP per
  capita" loose before the caption;
- a **display equation** comes in as a crop of the page, exactly as printed —
  including one set in the body font (books made in InDesign or Word),
  recognized by its shape: Greek letters, signs, subscripts and superscripts.
  The "Equation 4-1." caption stays as text;
- a **scanned book with hidden text** (the page is a photo with the file's
  OCR underneath): programs, tables and screenshots come in as crops of the
  page, exactly as printed, with the paper background cleaned. The hidden
  text still counts for search and reading aloud.

A caption touching the figure gets its own style, and the image height is
limited so it does not push the text off the screen — one click opens it at
full size.

In PDFs generated from EPUB, each word of a justified line arrives as a
separate block. They are put back together before the reflow; without that the
chapter came out chopped into one-word paragraphs.

### How to turn the page (Ctrl+P)

Five modes, because each way of studying asks for a different gesture:

| Mode | How it works |
| --- | --- |
| **Rolagem contínua** — continuous scrolling (default) | Running text: the wheel scrolls and, on reaching the end, joins the next page. Going back, the previous page opens at its end |
| **Folhear (cabe na tela)** — flip (fits the screen) | No scrollbar: the text fits the screen and turns sheet by sheet — wheel, arrows, space or a click on the margin. The next sheet starts exactly on the line that did not fit; no line is ever cut, and a heading or a code header is never left alone at the bottom of a sheet. The footer shows `page · sheet 2/4` |
| **Botões flutuantes** — floating buttons | Round arrows appear on the sides **only when you reach the end** of the page. The wheel never turns the page by itself — no skipping half a page by accident |
| **Clique na margem** — click on the margin | Clicking the left/right margin turns the page. Since the column is narrow and centred, the margin is empty space: selecting text still works normally |
| **Rolagem automática** — auto-scroll | The page scrolls by itself and moves on at the end. A floating control with ▶/⏸ and speed from 1 to 10 (`Ctrl+Space`, or any manual scrolling, pauses it) |

In the **Botões** and **Margem** modes, every new page starts at the top —
including when going back. In **Rolagem contínua** and **Folhear**, going back
lands at the end of the previous page (on its last sheet), so reading
continues seamlessly.

### EPUB

EPUB has no fixed pages: Lumina always paginates in the same format (A5,
11-point type), so that "page 40" in highlights, notes and progress is always
the same passage. Title, author, cover and table of contents come from the
file itself.

## Two layers: how to display × what it is about

A general bookshelf mixes novels, calculus, manga, course notes and manuals.
Splitting by **subject** would create dozens of profiles that read the same
(engineering and medicine are the same reading problem). So there are two
independent axes:

**Layer 1 — Rendering type** (changes the display engine):

| Type | What changes |
| --- | --- |
| **Prosa** (prose) | Paragraph indent, 1.75 line spacing, serif, 66-character column |
| **Técnico** (technical) | Stronger heading hierarchy, sans-serif, highlighted warnings |
| **Programação** (programming) | Syntax highlighting, inline mentions, wide column |
| **Matemática** (mathematics) | 1.85 line spacing, larger formulas, **Courier does not become code** |
| **HQ / Mangá** (comics / manga) | The page **is** the image — no reflow. `Ctrl+Shift+Q` turns on **panel-by-panel** reading: one panel at a time filling the whole column, and the page only turns after the last one. Panels are detected in the background and listed in the side panel |
| **Revista** (magazine) | Keeps the original layout (columns, complex layout) |
| **Manual** | Step by step, with emphasis on "Atenção:", "Cuidado:", "Importante:" (Warning, Caution, Important) |

**Layer 2 — Category** (Computing, Engineering, Law, History…): only
organises the bookshelf — filter and label on the card. **It does not change
the reading.**

A book can be `Rendering: Programação` + `Category: Computação`, or
`Rendering: Técnico` + `Category: Engenharia`, or `Rendering: Prosa` +
`Category: Literatura`.

Everything is under `Ctrl+P → Este livro` (This book). Detection is automatic
and uses only measurements of the file (monospaced fraction, formula fonts,
image area, columns, heading density) — never the title, because "Calculus I"
may be scanned course notes and "Django" may not have a single line of code
as text.

### Syntax highlighting

14 languages — Python, JavaScript, TypeScript, Java, C#, PHP, Ruby, Go, Rust,
SQL, HTML, CSS, JSON, YAML and shell — each with its own comment syntax
(`#`, `//`, `--`, `<!-- -->`). Short snippets (`manage.py runserver`) inherit
the book's dominant language by vote.

**Copy and collapse appear when you hover over the block**, as in an editor,
anchored to its top right corner. Only those of the block under the pointer —
always visible, on a page with five snippets there were ten icons floating
over the text. The code comes out clean: no `>>> `, no `$ `, no line numbers.
`Ctrl+Shift+C` copies every block on the page at once.

## Organising in folders

The bookshelf works like a file explorer: nested folders with no depth limit,
and each book lives in **one** folder.

```
📚 Todos os livros            (All books)
📄 Sem pasta                  ← books not organised yet (No folder)
📁 Estudo de Python
   📁 Django
   📁 Ciência de Dados
📁 Faculdade
   📁 Cálculo I
   📁 Programação Orientada a Objetos
```

- **Nova pasta** (New folder) with the `＋` in the sidebar, or **Nova
  subpasta** (New subfolder) in the `⋯` menu of any folder
- **Move** books and folders with the `⋯` menu → choose the destination in the
  tree
- **Rename a book** in the `⋯` menu: PDFs with no metadata fall back to the
  file name, which is sometimes just a number
- **Incluir subpastas** (Include subfolders, the switch at the top): opening
  *Faculdade* shows the books of every subject at once
- **Collapse the folder menu** with the `‹` at the top of the tree: the
  bookshelf gets the full width and navigation continues through the folder
  selector. The `☰` brings the tree back
- Added PDFs go into the **folder that is open**
- **Deleting a folder never deletes books** — they go back to "Sem pasta"
- Typing in the filter searches the **whole library**, ignoring the current
  folder, and each result shows which folder it is in

In a narrow window the tree becomes a drop-down selector, so it does not eat
the useful reading width, and books are listed **one below the other** — small
cover on the left, title, progress and actions on the same line. In half
screen the upright card showed one book at a time; lying down, it shows the
whole shelf.

## Study

| Shortcut | What it does |
| --- | --- |
| `Ctrl+F` | Search the **whole book** · `F3` next result |
| `Ctrl+B` | Table of contents, bookmarks and notes |
| `Ctrl+H` | Highlight the selection |
| `Ctrl+N` | Write a note on the page |
| `Ctrl+D` | Bookmark the page |
| `Ctrl+I` | Study assistant |
| `Ctrl+L` | Read the page aloud |
| `Ctrl+E` | **Exports** highlights, notes and bookmarks to Markdown, grouped by chapter |

A note (`Ctrl+N`) saves itself when you close it with `Esc` or the X — only
the Cancelar (Cancel) button discards it.

Selecting text brings up a floating bar with highlight, erase highlight, copy,
annotate and send to the assistant.

**Highlights in four colours** — the theme colour (`Ctrl+H`) and the green,
blue and orange dots next to the highlight button. The meaning is yours
(definition, question, example…). Highlighting over a highlight changes its
colour without losing its review card, and the Markdown export carries the
colour along (🟢 🔵 🟠).

**Daily reading goal** — in *Revisão e estatísticas* (Review and statistics,
`Ctrl+R`) → Estatísticas, choose how many minutes a day you want to read. The
tab shows today's progress, on how many days of the month the goal was met and
the goal line on the chart; while reading, a notice appears just once a day,
when the goal is reached.

---

## Read aloud

Uses the speech synthesis that already comes with Windows — nothing to
install. In **⚙ Configurações → Voz** (Settings → Voice): choice of voice,
speed, pitch and **volume up to 200%**.

The Windows engine stops at 100% and still sounds quiet, because narration has
its own session in the mixer. Above that the audio is synthesised to a file,
peak-normalised and amplified with a limiter — it gets much louder without
distorting. This preparation takes a few seconds for a whole page and happens
**in the background**: reading keeps scrolling while the audio is prepared.

---

## Reading on your phone

Continue on your phone the book you were reading on the computer — no app to
install, no account and no internet. Lumina opens a small server **inside your
Wi‑Fi network** and the phone reads through its browser.

1. On the computer, click the phone icon at the top of the bookshelf (**Ler no
   celular** — Read on phone) and turn the switch on.
2. Point the phone's camera at the **QR code** (or type the address shown).
   Both devices must be on the same Wi‑Fi.
3. The first time, Windows asks whether Lumina may use the network: choose
   **Allow**.

The phone shows the same bookshelf, with covers, progress, search and the
**Continuar lendo** (Continue reading) shortcut. You can sort the books
(recent, title, author or progress) and see only those of one folder. The
reader is made for touch:

- text recomposed for the screen width, with figures in place and code
  highlighted (scrolling sideways, without breaking the page);
- **scrolling or pages**: under "Aa", choose between scrolling the text or
  turning pages by tapping the sides of the screen (or swiping);
- **full screen**: the button in the corner of the footer hides the browser
  bar. On iPhone, use Share › **Add to Home Screen** — Lumina then opens in
  full screen, like an app;
- **search in the book** (magnifier): ignores accents and capitals, shows the
  passage and page of each result and takes you there with one tap;
- **bookmarks**: the ribbon icon at the top marks or unmarks the page;
- **highlights**: select a passage and choose the colour; tap a highlight to
  change its colour or erase it. Highlights and notes made on the computer
  appear here, and those made on the phone appear on the computer (and in the
  review);
- **notes**: the pencil in the footer opens the page's note, to write, edit
  or delete it; it shows up on the computer right away;
- **review**: the **Revisar** (Review) button on the bookshelf shows how many
  cards are due today and opens spaced repetition, with the same scheduling
  as the computer;
- **listen** (headphones): the phone reads aloud with the device's own voice,
  highlights the paragraph being read and carries on through the pages. Speed
  goes from 0.8× to 2×. The voice depends on the phone — if it has no voice
  installed for the book's language, the button does not appear or the reading
  comes out with an accent;
- light, sepia, dark and night themes (or following the device), font size,
  line spacing, four fonts, margins, paragraph spacing, alignment, hyphenation
  and a control to **dim the screen** beyond the device's minimum — your
  choices are kept on the phone;
- table of contents with **Marcadores** (Bookmarks) and **Grifos**
  (Highlights) tabs, a progress bar with a jump to any page, footnotes in one
  tap and figures in full screen with pinch zoom;
- a tap in the middle of the screen hides or shows the controls; when you
  scroll, they disappear by themselves.

Over the internet address (below), "Aa" has the option **Manter a tela
acesa durante a leitura** (Keep the screen on while reading). Over home Wi‑Fi the phone's browser does not
let a page keep the screen from turning off: for long reading sessions (or to
listen to the book), increase the screen lock time in the device's settings.

**The position is the same on both sides**: the page where you stopped on the
phone is the one the computer opens, and vice versa. Time read on the phone
also counts towards the statistics and the daily goal.

Scanned books (image only) appear as pages — or as text, if Windows OCR is
available. A password-protected PDF opens on the phone if the password has
already been remembered on the computer.

### Privacy and security

- The server stays **off** until you turn it on and only exists while Lumina
  is open. Over Wi‑Fi nothing leaves your network: no outside service is
  called (internet access, below, is a separate choice).
- **Only devices paired through the QR code get in.** The code in the QR is
  valid for a single device and for 10 minutes; once used, the window shows
  another one.
- Each device receives **its own key**, stored where no web page can read it.
  It **changes by itself** every hour of use. If a key that has already been
  replaced shows up again (a sign that it was copied), the device is blocked
  on the spot and the computer warns you.
- The **Ler no celular** window lists the devices allowed in, with **Remover**
  (Remove) on each one and **Desconectar todos** (Disconnect all). A device
  unused for 30 days leaves the list. The phone itself shows how it is
  connected and has "Desconectar este aparelho" (Disconnect this device).
- Whoever keeps trying without a key is barred for a few minutes.
- The phone cannot touch your files or your bookshelf: it only reads the books
  and saves the reading position, bookmarks, highlights, notes and review
  answers.
- Use it on networks you trust (your home network). The conversation between
  the devices is not encrypted (HTTP), as with any local service of this kind.

### Reading away from home (internet access)

In the same window, the **Acesso pela internet** (Internet access) switch
creates a temporary public address (https) for your library. It is meant for
reading over mobile data or on another Wi‑Fi. The computer must stay on, with
Lumina open.

- The same locks apply: only a device paired through the window's QR code gets
  in. Wi‑Fi pairing is not valid over the internet, nor the other way round.
- The address is provided by Cloudflare (a "trycloudflare" tunnel), and the
  traffic passes through its servers.
- **The address changes every time access turns on** (when Lumina is
  reopened or the computer restarts), and devices paired over the internet
  need to read the QR code again. Left on, access comes back on when Lumina
  opens, and the window shows **"O endereço da internet mudou"** (The internet
  address changed) with a **Mostrar QR code** (Show QR code) button.
- The first time, Lumina downloads Cloudflare's tunnel program (55 MB) from
  the official page, and only accepts it if the file matches the published
  one.
- It stays on while Lumina is open (only devices that read the QR code get
  in), and the bookshelf's phone icon stays lit while internet access is on.
  To close the door, turn it off in **Ler no celular** (Read on phone).

**Fixed address (optional).** With a free Cloudflare account and a domain
registered in it, the address stops changing: the phone is paired once and the
home-screen shortcut always works.

1. In the Cloudflare dashboard, open **Zero Trust › Networks › Tunnels** and
   create a tunnel.
2. Under **Public hostname**, choose the address (for example
   `read.yourdomain.com`) and point it to the HTTP service `localhost:8765`.
3. In Lumina, under **Ler no celular › Usar um endereço fixo…** (Use a fixed
   address), paste the address and the tunnel key (the long text starting with
   `eyJ`). The key is stored encrypted on this computer.

With a fixed address, internet access comes back on when Lumina opens and
does not turn itself off.

### Reading without the computer (downloaded books)

Over the internet address, "Aa" has **Baixar este livro** (Download this
book): the book is stored on the phone
itself and opens even with the computer off or out of reach.

- The position, bookmarks, highlights and notes made this way wait in a
  queue and are sent by themselves when the computer is back.
- The phone's bookshelf gets the line **Ler sem o computador** (Read without
  the computer), with the size of each book and the option to remove one or
  all of them. The limit is 1 GB.
- Removing the device on the computer or tapping "Desconectar este
  aparelho" deletes the downloaded books.
- Searching the book and reviewing cards need the computer on.
- Downloaded books are tied to the address they were downloaded from. Since
  the temporary address changes every time, this only really works well with
  the **fixed address**. Over home Wi‑Fi (http) the browser does not allow
  downloads.

Did it not open? Check that both devices are on the same Wi‑Fi (and not on the
guest network), that the computer's network is marked as **Private** in
Windows and that no VPN is on. With more than one network on the computer, the
window lets you choose which address to show.

---

## Talking to the book

Ask about the open book and the answer comes **from its text**, with the
source pages and a button to jump there.

The rule of the architecture is: **Lumina answers, the AI writes.** What
decides what is true is an index of the book — deterministic and auditable,
with no model at all. The model comes in afterwards, only to word what the
index has already found. It never searches and never fills a gap.

This exists because of a measurement. Asked about something outside the
material it received, and explicitly told to say "I don't know", the 0.5B
model took 50 s to invent a class that does not exist and went into a loop.
Inside the material, it answered correctly in 12 s. The difference between
useful and dangerous is entirely whether or not it has the text in hand.

### The Guardian

The search returns an **absolute** confidence (not relative to the best
result — that was the obvious mistake, which would give top marks even when
the book does not cover the subject):

| Confidence | What happens |
|---|---|
| ≥ 0.70 | the book covers it — the AI writes, citing the pages |
| 0.45–0.70 | the book touches on it — shows the **raw passages**, no AI |
| < 0.45 | "I did not find this information in this book" — it does not make things up |

Measured on the Django book on the shelf: covered questions scored between
0.60 and 1.00; outside questions, between 0.00 and 0.33.

### The Verifier

After the model writes, every technical identifier in the answer (CamelCase,
snake_case, ALL_CAPS) is looked up in the source passages. Did it cite a name
that was not there? The answer is discarded and the passages are shown raw.

### What if the question is not about the book?

A router decides the destination **without consulting any AI** — regex over
the question, instant and predictable (7/7 in the tests):

- `O que é uma ForeignKey?` (What is a ForeignKey?) → **book**
- `Rodei manage.py migrate e deu OperationalError` (I ran manage.py migrate
  and got OperationalError) → **AI** (general knowledge)
- `O livro fala de QuerySet mas meu código deu AttributeError` (The book talks
  about QuerySet but my code raised AttributeError) → **hybrid**, with the two
  halves separated and labelled

Every answer is labelled with its origin. You always see whether it came from
the book or from the model's head.

### Unified search (Ctrl+F)

There are no longer two searches. `Ctrl+F` uses the index and returns
everything in a single panel, marking **how** each result was found:

| Mark | Origin |
|---|---|
| (no mark) | the word is written there |
| `~` | same subject, other words |
| `≈` | related concept |

Typing `relacionamento entre tabelas` (relationship between tables) finds the
passages about `ForeignKey`, `OneToOneField` and `ManyToManyField` — without
any of those words having been typed. The expansion comes from a co-occurrence
table built during indexing (not a graph, not an embedding): concepts that
appear together in a block become linked, and common words get a bridge to the
concepts they live with. That is what translates "consulta" (query) into
`QuerySet`.

The literal result always comes first — someone who types an exact word wants
to see it — but sorted by relevance, with the block that **defines** the term
ahead of the one that merely repeats it.

### Contextual conversation

The subject carries over between questions:

```
O que é uma ForeignKey?          → conf 1.00, pages 43/44/56
E como ele funciona?             → inherits "ForeignKey"
Tem exemplo?                     → still ForeignKey
E qual a diferença para OneToOne? → still ForeignKey, now with OneToOne
```

(What is a ForeignKey? · And how does it work? · Is there an example? · And
how is it different from OneToOne?)

It inherits the **subject**, not the whole question. Accumulating the entire
sentence seemed obvious and degraded the search with every exchange —
confidence fell from 1.00 to 0.55 in two questions, because "how", "example"
and "work" dilute the coverage. The answer shows what was understood, so you
can check it.

### The index

Blocks of 300–700 characters (not pages: one page mixes three subjects), with
page, chapter, type and concepts. TF-IDF with a coverage reranker — no
embeddings, which would require a second model and minutes of inference.

It is built in the background when the book opens, **starting from the page
you are on**, and is cached: 321 pages → 607 blocks in 2 s, 157 KB on disk.
From the second opening on, instant.

---

## Study assistant

A queue with automatic fallback: **whoever you choose → the others as
backup → offline mode**. If one fails (no network, invalid key, quota
exceeded), the next takes over — the Processar (Process) button is never left
without an answer.

### Local AI, with nothing to configure

No key, no sign-up and no separate program to install. The reader sorts it
out by itself, in three steps:

1. **Is there already a server on the machine?** Ollama, LM Studio, Jan and
   LocalAI are looked for on their default ports. If one is found, it uses
   **the smallest model that server has** — summarising and listing concepts
   does not call for long reasoning, and a small model answers in ~1 s where a
   7B one would take almost a minute on CPU. Zero download.
2. **There isn't one?** A button in ⚙ Configurações downloads the engine
   (17 MB) and a 0.5B model (380 MB) to `%APPDATA%\Lumina\ia`. Just once. From
   then on it works offline.
3. **Did you not want to install it?** Extractive mode answers anyway.

The model runs in a separate process and **starts only on the first
question**, shutting itself down after ten idle minutes — 600 MB are not held
hostage by an assistant that may not be used today.

In **⚙ Configurações → Assistente de IA** (Settings → AI assistant) you can
choose who answers first. If you have an API key but prefer that nothing
leaves the machine, choose **IA local** (Local AI) and the key becomes just a
backup.

Offline mode uses neither network nor key: it summarises by term frequency,
extracts concepts with bigrams, builds flashcards from definition sentences
and answers questions by extractive search.

### Reading the content of the window beside it

The program's name says little — the browser serves a calculus video as well
as a Python tutorial. By turning on **⚙ → Contexto → "Ler o texto das janelas
ao lado"** (Context → "Read the text of the windows beside it"), Lumina reads
the actual text of that window and gets the subject right.

It is not OCR and it does not capture an image of the screen: the text comes
from the **Windows accessibility tree**, the same one screen readers use —
exact text, in milliseconds. Measured: **5 hits out of 6, in 0.6 ms**, against
2 out of 6 guessing from the program's name. Classification is by rules, not
by AI — with the same text, the 0.5B model got 2 right and took 400 ms.

The reading is done **when you switch windows**, not every second, and runs
in the background (20–240 ms). The text read never goes to disk or to a
server: it lives for 45 seconds in memory and is discarded.

It has a switch **separate** from the rest of the context, and is off by
default: accepting "see which program is open" is not accepting "read what is
written in it".

**With VS Code beside it:** the window title is already enough
(`views.py — project` → programming, Python). VS Code only publishes the
editor's content with its screen reader mode turned on (`Shift+Alt+F1`);
without it, Lumina reads the file explorer, the tabs and the terminal.

### The AI's guess in context detection

When the rules, the book's profile and your memory of past choices **tie**,
the local model makes a guess. Only then — in cases already decided it is not
even consulted, because it would spend 0.2 s repeating what a table already
knew.

The guess presents itself as a guess: *"code.exe beside it, but the clues were
split. The local AI would bet on Programação mode — try it?"*. Measured with
the 0.5B model, this tie-break is right about half the time, which is why it
never becomes a certainty and never applies itself.

**Every application is a trial.** After you accept, the same bar becomes
*"applied · don't like it?"* with **Desfazer** (Undo) for 20 seconds — mode,
category and colours go back to what they were. Undoing also teaches: that
mode stops being suggested for that program.

Changed the window beside it? It suggests again, for the new one — including
when you return to one you had refused before.

The model consulted is **always the local one**, never the API key: this runs
every few seconds while you read, and sending the titles of your windows to a
server on every pass would be indefensible.

---

## Your data

Everything is in `%APPDATA%\Lumina\`:

- `meu_leitor.db` — library, progress, highlights, notes, bookmarks
- `capas_cache\` — thumbnails

Opening a PDF through Windows' **"Open with → Lumina"** (or dragging it onto
the `.exe`) already adds the book to the bookshelf and opens it for reading.

### Backup and restore

In **⚙ Configurações → Sobre → Seus dados** (Settings → About → Your data):

- **Fazer backup…** (Back up) writes a single `.zip` with progress,
  highlights, notes, bookmarks, review cards, folders, preferences and covers.
  The books themselves (PDF/EPUB) are not included — they are large and
  already live somewhere else — and neither are API keys and PDF passwords:
  those are encrypted for your Windows account and a `.zip` is made to travel.
- **Restaurar…** (Restore) checks the file, shows what is in it and schedules
  the swap for the next time Lumina opens. The previous library is kept in
  `meu_leitor.antes-da-restauracao.db`, and the current computer's API keys
  are preserved.

Changed computers? Restore the backup and add the books again (or point to
their new path on the bookshelf): since each book is recognised by its
content, progress and highlights reappear.

Updating the `.exe` does **not** delete anything. Books are identified by the
content of the file, so moving or renaming the PDF preserves progress and
notes. If the file disappears, the bookshelf offers to point to the new path
without losing the history — and warns you if the chosen file is a different
edition, because the highlights would land in the wrong place.

Databases from version 1.0 (`biblioteca.json`, `config.json`) are imported
automatically on first run.

---

Architecture and implementation decisions: see `structure.txt` (in
Portuguese).
