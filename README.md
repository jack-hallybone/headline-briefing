# Headline Briefing

A personal, low-engagement headline page: *[Headline Briefing](https://jack-hallybone.github.io/headline-briefing/)*.

It gives a quick "what's happening" view rather than in-depth news. A few times a day a GitHub Action reads each publisher's public RSS feed and publishes a small page listing recent headlines by source.

:sparkles: Made with Claude Code.

## What is kept, and for how long

- **Per headline:** the title, a summary cut to a word limit, the link, the source name, the publish time and a short id (a hash of the link). Nothing else.
- **24 hours, at most:** the fetcher drops anything older than 24 hours or undated, and the page filters again against the current time when it loads. If the Action stops, the page shows no headlines once the last ones are 24 hours old.
- **Fetching:** https only, redirects included, with a 15-second limit on each whole download and a 5 MB size cap.
- **Never committed:** fetched data goes only into the Pages deploy (`data/` and `build/` are gitignored). The build artifact expires after 1 day, and the Action logs record counts, never headline text.
- **In your browser:** only the ids of headlines you've opened (for read tracking), pruned on every visit to what's still on the page.

## Config

Everything is in `config.toml`. `[defaults]` applies to every source, and any source can override a value.

```toml
[defaults]
max_items = 10           # cap per source
order = "feed"           # "feed" keeps the feed's order; "recent" puts newest first
summary_word_limit = 40  # summaries are cut to this many words

[[sources]]
name = "BBC News"
url = "https://feeds.bbci.co.uk/news/rss.xml"
```

The fetch times are the UTC `cron` lines in `.github/workflows/deploy.yaml`.

## Taking the content down

The page hides old headlines by itself, but `data/data.json` on the site still holds whatever the last run fetched until something replaces it. To remove it:

1. **Actions → Fetch headlines and deploy → Run workflow**, tick **Clear the site**, and run it. This deploys the site with no headlines.
2. Then switch the workflow off (**⋯ → Disable workflow**).

To take the whole site down instead, use **Settings → Pages → Unpublish site**.

GitHub also switches scheduled workflows off by itself after 60 days without activity in a public repo (it emails a warning first). If that happens, the page empties itself after 24 hours, but the last data file stays on the site until you run a clear or re-enable the workflow.

## Keeping the data file out of search engines

The page has a `noindex` tag, but that can't cover `data/data.json`, and GitHub Pages can't send headers. Search engines only read `robots.txt` from the root of the address, so it goes in the **jack-hallybone.github.io** repository (at its top level), not this one:

```
User-agent: *
Disallow: /headline-briefing/data/
```

If that repo already has a `robots.txt`, add the `Disallow` line under its `User-agent: *` group.

## Development

```sh
pip install --require-hashes -r requirements.txt
python -m unittest discover -s tests -t .
python fetch.py --out site/data/data.json   # then serve site/ locally to preview
```

Dependabot opens monthly pull requests for the pinned actions and Python packages.
