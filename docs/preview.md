# Try a read-only review

[Open Case Link](https://alterlk.github.io/case-link/) in a current browser. No installation, sign-in, repository grant or API key is required. Reviews are voluntary. There is no automatic issue action.

## Three ways to try it

- **Practice** gives three written examples. No GitHub API requests are made. Practice can reveal a confusing control or a poor question.
- **Public GitHub issues** accepts a public `owner/repository`. Select **Find similar titles** to read up to three pages of 100 records in descending creation order. The GitHub issues endpoint includes pull requests. Remove them and repeated IDs, then compare each open issue with strictly earlier issues in the sample, including closed ones.
- **Selected pairs** arrive in a link with a fragment like `#repo=owner/repository&pairs=24-9,18-6`. The reviewer sees the repository and numbers before loading anything from the API. On request the page resolves up to three pairs from GitHub, checks repository, issue type, identity and chronology, and shows the current titles. The link specifies the examples. A sender can choose them manually or with a local ranker. The link cannot establish their provenance. It contains no titles, ratings or reviewer identifiers. Share only appropriate public references.

Use practice if the review would require private data. An inaccessible issue, a moved repository or changed scope is a reason to stop. Check the source discussions before acting. An earlier issue with a similar title can describe an entirely different problem.

## What the page ranks

The recent queue uses a small local lexical baseline. Case-folded terms occur at most once per title. We remove common words, weight terms by inverse document frequency on the earlier prefix, then compute cosine similarity. A suggestion requires two earlier items, two informative matching terms, a score of at least 0.24 and a unique best result. Order by the lead over the runner-up. Return at most three, possibly none.

The cutoff is a display heuristic. Short titles, shared templates, synonyms, language-specific tokenization and the history limit all affect it. Scores have no probabilistic interpretation. The browser never downloads a model. For the BGE ranking, independent ballots and fixed-capacity comparison, use the [local shadow study](shadow.md).

## What to send back

Choose **Possible duplicate**, **Related context**, **Discard link** or **Need more detail**. Change an answer or stop after one pair. The optional fields distinguish current work from past examples. The page prepares a short summary. Copy it to reply privately to the person who invited you, or inspect a draft public issue on the Case Link repository. The second option needs a GitHub account to submit and exposes your account and posted feedback publicly.

If you prefer, answer just one question in your own words. Which detail would change your next action? Please leave out names and raw ticket details.

- The summary contains the review mode, number offered, decision counts, optional categories and permission to include ratings in public totals. The default is no. A public issue alone does not grant permission to reproduce a quote or identify an organisation in a report.
- The page has no analytics, cookies set by the app, persistent answer store or feedback endpoint. GitHub Pages serves static files. A public queue fetch goes directly to the [GitHub API](https://docs.github.com/en/rest/issues/issues) with credentials omitted. The API response can include bodies and account information. The app keeps only numbers, titles, states and dates for ranking and display. Reload to clear the review. Hosts, email and GitHub have their own logging and retention policies.
- Practice and the public queue keep their answers while the page is open. Loading another repository replaces the public review. A shared link can appear in browser history and correspondence. Avoid entering anything private. Do not forward or upload original tickets.

## What a response establishes

Count voluntary responses separately from invitations. A relevant suggestion can be useful without sharing a root cause. A willingness to return is different from a second use. Distinguish direct feedback from a verified live action, then confirm what changed with the reviewer before discussing a workflow outcome. Do not estimate time saved, adoption, precision or team impact from this convenience sample.

For a follow-up, agree with the maintainer on the scope, baseline, review criteria, retention period and permitted reporting. Compare equivalent workloads including check time and missed cases. Keep personal details and raw responses outside source control.

## Review budget

The review budget panel reads the held-out counts in [the evaluation](evidence.html).
Choose a community and budget to compare the four queue rules. The line above
the bars compares top-two gap with raw similarity. The bars show
labelled first matches as a share of the available slots. Local decisions
stay separate from this benchmark.

If the frozen evaluation changes, run `node scripts/preview-data.mjs` from
the root to extract the new counts. The preview tests compare all 28 slices
and the selection-set counts with the original dashboard.

## Run locally

From a checkout, use a static server with JavaScript module support.

```sh
python -m http.server 8000 --bind 127.0.0.1 --directory docs
node --test scripts/preview.test.mjs
```

Browse to [the local preview](http://127.0.0.1:8000/). The tests use Node's built-in runner and synthetic API responses.
