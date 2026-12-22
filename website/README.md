# The Joint Editor website

Built with [Zensical](https://zensical.org), pinned because it is still in beta. From this folder:

```bash
uvx zensical@0.1.7 serve            # http://localhost:8000, reloads as you edit
uvx zensical@0.1.7 build --strict   # -> site/
```

- `docs/` holds the pages, in Markdown. `docs/stylesheets/tokens.css` has the colours, `site.css` the rest.
- `overrides/` holds the header and three page layouts: `home.html`, `no-code.html`, `expert.html`. Each starts with what its front matter takes.
- Releasing a version (a `vX.Y.Z` tag) deploys the site as `X.Y` with [mike](https://zensical.org/docs/compatibility/mkdocs/mike/), the newest as `latest`: [docs.yml](../.github/workflows/docs.yml). The version selector only shows there, not under `serve`.
- `zensical.toml` lists the No-code lessons. A lesson's card becomes a link once it has a `page`.

## Add a lesson

Copy `docs/walkthrough/no-code-lap.md` or `expert-knob.md`, change its front matter and words, and add it to `nav` in `zensical.toml`.
