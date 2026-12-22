# The Joint Editor website

Built with [Zensical](https://zensical.org), pinned because it is still in beta. From this folder:

```bash
uvx zensical@0.1.7 serve            # http://localhost:8000, reloads as you edit
uvx zensical@0.1.7 build --strict   # -> site/
```

- `docs/` holds the pages, in Markdown. `docs/stylesheets/tokens.css` has the colours, `site.css` the rest.
- `overrides/` holds the header and three page layouts: `home.html`, `no-code.html`, `expert.html`. Each starts with what its front matter takes.
- `zensical.toml` lists the No-code lessons. A lesson's card becomes a link once it has a `page`.

## Add a lesson

Copy `docs/walkthrough/no-code-lap.md` or `expert-knob.md`, change its front matter and words, and add it to `nav` in `zensical.toml`.
