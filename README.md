# AE-SPM publication feeds

A GitHub Action runs every day, pulls Sergei V. Kalinin's publications from
[OpenAlex](https://openalex.org) by ORCID (0000-0001-5354-6152), and writes RSS
feeds into `feeds/`. The Publications page of https://ae-spm.labs.utk.edu/
shows them with WordPress's RSS block.

- `feeds/recent.xml`: newest 50 papers
- `feeds/YYYY.xml`: one feed per year
- `feeds/all.xml`: every paper
- `feeds/papers.json`: the same data as JSON

Run it by hand: Actions tab, "Update publication feeds", "Run workflow".
Nothing needs to be updated manually.
