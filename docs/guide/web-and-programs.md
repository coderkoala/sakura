# Web and other programs

All of this is off until you switch it on, and only a local model can use it.

## Web search

The local model knows nothing after about October 2025. Sakura can look things up for it. This is off until you turn it on:

```bash
sakura web          # the mode, whether the search service answers, what was looked up last
sakura web on       # Sakura looks things up by itself
sakura web ask      # it asks once in each conversation. This needs the gateway, so it does not suit one-line questions
sakura web off      # it answers from memory, and says so when that may be out of date
```

`web on` typed in the gateway works at once. Then just ask: "who leads the UN", "is it out yet", "read example.org". The
pages behind an answer are listed below it, and `[2]` in the text is the second one.

What leaves this computer:

- the words of a search. They go to the SearXNG on this computer, which asks search engines. Those see your address, as with any search;
- a visit to each page that is read, without cookies or an account, under the name Sakura.

What does not leave it: notes, files, results of other tools and earlier answers based on them. When a search has a word
from there that you did not type, Sakura shows you the exact search and waits for `approve`, even when the web is on. A
search that has something like a key or a password in it is not sent. Very common words and numbers of one or two digits do not count
as yours. This compares words: it stops accidents and simple tricks, not a model that hides text on purpose.

Limits: 6 lookups for a question, 2.5 MB and 8 seconds for a page. Pages that need scripts or an account cannot be read, and a site that
refuses is left alone. `sakura audit show ID` has the address, time, size and SHA-256 of every page. When an answer names a page for a number that is
not on it, the line below the answer says which number. The model converted it, worked it out or remembered it, so check that one yourself.

The search service is a container. To start one on another computer:

```bash
mkdir -p ~/.config/sakura && cp examples/searxng/settings.yml ~/.config/sakura/searxng.yml
docker run -d --name sakura-searxng --restart unless-stopped -p 127.0.0.1:8888:8080 \
  -e SEARXNG_SECRET="$(openssl rand -hex 32)" \
  -v ~/.config/sakura/searxng.yml:/etc/searxng/settings.yml:ro searxng/searxng:latest
```

`examples/searxng/settings.yml` is in the folder that you installed Sakura from.

## Feeds

Weather and the like come from fixed addresses. Each feed is off at first, and asks for the same thing whoever you are.

```bash
sakura feeds                              # which there are, and the exact address each one asks
sakura feeds on weather                   # Kathmandu, five days
sakura feeds on towns                     # 22 towns of Nepal
sakura feeds on air
sakura feeds on rates                     # Nepal Rastra Bank
sakura feeds on support                   # until when each Ubuntu gets updates
sakura feeds on news                      # headlines from Nepal, by Onlinekhabar
sakura feeds on world                     # headlines from the world, by the BBC
sakura feeds show weather
sakura feeds off air                      # also forgets what came
```

Then ask: "will it rain tomorrow", "do I need a mask today", "convert 100 USD to NPR". Amounts are worked out here and not sent.
The weather in a city abroad tells the service where you may be going, so each such question asks you first.

## Pages to watch

```bash
sakura watch add Laptop https://shop.example/laptop --find "Price" --below 90000
sakura watch add Release https://project.example/releases --hours 12
sakura watch                              # what each said last
sakura watch now Laptop
sakura watch drop Laptop
```

Only the address you give is asked, and nothing is sent with it. A site that refuses is not asked again until you say
`sakura watch again NAME`.

## The browser window

Sakura can use a browser window next to you: open a page, read it, follow links, and press or fill in something after your OK. It
is for pages where you are signed in and for doing things there. For facts it looks things up on the web instead. It is off until you
set it up:

```bash
sakura browser setup       # says what it downloads (Patchright, and its Chromium), asks first, and switches the window on
sakura browser sync        # copies your sign-ins from Firefox. Says how many sites, asks first. --only SITE..., --except SITE...
sakura browser sync reddit.com  # copy just this site (or several / full URLs) into the window's profile
sakura browser             # the mode, whether the window is open, when sign-ins were copied
sakura browser open lite.example   # your own hand: opens the window without any question
sakura browser pause       # Sakura touches nothing until: sakura browser resume
sakura browser close       # or just close the window
sakura browser clear       # deletes the window's profile with its sign-ins, after asking. Firefox is not touched
sakura browser off         # no tools for the model any more
```

It needs Node 22 or newer. Use the gateway for it (`sakura`), because approving goes on there with the same question:

```text
sakura> open tools.example and put the concrete mixer in my basket for 3 days
sakura> approve            # looking: once in each conversation
sakura> approve            # typing "3": the card shows the whole text and the field
sakura> approve            # pressing 'Add to basket'
```

- **Every press and every text needs its own `approve`.** Following a plain link counts as looking. A link called "Delete" or "Sign out" does not.
- **A second time is marked.** When Sakura already pressed the same thing, the card says `AGAIN` and when that was. When a press changed
  nothing on the page, the model is told so and must not simply press again.
- **Yours alone:** passwords, codes, card numbers, "are you a human" checks, and questions that the page puts up. Fill those in in the window, then
  tell Sakura to go on.
- **Taking turns.** Sakura waits while you move the mouse or type in the window.
- **The address** is one that you typed, a site that you named, or a link on the page. The model cannot make one up.
- Only the local model can use it. `sakura audit list` shows which pages were opened and what was pressed, without the text of either.

What to know before `sync`: the model then reads pages as you. A page can contain text that tries to give it orders; that is why
every press asks. Leave out what must not go wrong, for example `--except mybank.example`. A site can also be named directly:
`sakura browser sync reddit.com` (or `https://www.reddit.com/r/nepal`), and it still shows the count and asks before copying.
Saved passwords, container tabs and sign-ins that end with Firefox are not copied, and a few sites may sign one of the two out.

## Tools from other programs (MCP servers)

An MCP server is a program that offers tools to an assistant: one for a folder of files, one for GitHub, one for a calendar. Sakura uses the ones that you
write down in `~/.config/sakura/mcp.toml` and have looked at. There are none at first.

```bash
sakura mcp template > ~/.config/sakura/mcp.toml    # an example with comments; edit it
sakura mcp trust files       # starts it once, shows every tool with its whole description, and asks you
sakura mcp                   # what is declared, and which tools ask
sakura mcp check             # starts each one: does it answer, and is everything as you trusted it
sakura mcp forget files      # Sakura does not use it any more
```

```toml
[servers.files]
about = "my documents: letters, lists, trips"     # what it is for, in your words
command = ["/usr/bin/npx", "-y", "@modelcontextprotocol/server-filesystem@2.5.0", "/home/you/Documents"]
looks = ["read_text_file", "read_multiple_files", "list_directory", "directory_tree", "search_files", "list_allowed_directories"]
leave_out = ["read_file", "delete_file", "delete_directory"]    # Sakura does not get these
```

Then ask as usual: "what is on my shopping list", "add rice to it".

- **Nothing before you have seen it.** A server that is not trusted is not started, and its tools do not exist. A tool whose description or arguments have
  changed since is not run, and neither is anything of a server whose `command` or `env` you changed, until you trust it again.
- **Every call asks**, with all of its arguments on the card. A tool that you name in `looks` does not, except when an argument has words from a note, a file or this
  computer that you did not type. What that same server said does not count, nor what stands in its `command`, so it can go from one of its results to the next.
- **What a server says about itself decides nothing.** `trust` shows that a tool claims to only look. Whether it goes into `looks` is up to you.
- **It runs with your rights,** like any program you start. Sakura refuses paths to keys and passwords in every argument, gives it only a small part of the
  environment, and stops it when Sakura ends. It cannot see what the program does or sends elsewhere, and says so: "reported no error" is all it can check.
- Only the local model can use these tools, and they cost no room in its prompt until a message fits one.

| Key | Meaning | Left out |
| --- | --- | --- |
| `about` | what it is for, in your words, up to 160 characters. The model reads this all the time: without it, it often does not think of the server | nothing |
| `command` | the program with its whole path (`command -v npx` shows it, and the template has it already) and its words, one each. When a path has a version in it, as with `mise`, take the one that stays the same after an update: `~/.local/share/mise/shims/npx`, written out. There is no shell, so no `~` and no `$HOME` | required |
| `looks` | tools that only look, by the names that the server gives them | none: all of them ask |
| `leave_out` | tools that Sakura does not get | none |
| `env` | names of variables that it gets from your environment, such as `"GITHUB_TOKEN"`. Never a value | only the usual ones, such as `HOME` and `PATH` |
| `timeout_s` | how long one call may take, up to 3600 | 60 |

Name the version of a package. Without one, `npx` runs whatever is newest today. A mistake in the file disables the whole file, and `sakura mcp` says what it
is; so does a file that other users can write to. The file is read when Sakura starts. `SAKURA_MCP` points to another one. Servers that are reached over the
network are not supported.

- **A server's own question.** If a tool needs to ask you something before it goes on (MCP form-mode elicitation), Sakura
  shows the server's message and fields on a card, naming the server and tool, in the gateway or an interactive `sakura do`.
  You answer or decline; Sakura validates your answers against the server's schema and sends them back, then the call goes
  on. Answers are not written to the job or command logs. A server that asks for sampling (to use the model), roots,
  resources, prompts or a URL-mode web page is still refused, and a tool that asks with no terminal to answer in fails
  without running. A tool question is separate from the exact-arguments approval of the call itself.
