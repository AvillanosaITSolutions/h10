# h10

Pulls Walmart search results for a set of keywords and writes them as CSVs in the
same layout as Helium 10 Xray exports (see `base/` for the originals). Runs daily
on GitHub Actions and commits the files to `output/`.

## Run it

```powershell
pip install -r requirements.txt
python -m xray                 # all keywords in config.json -> output/
python -m xray --only SS       # one keyword
```

Files are named `output/Helium_10_Xray_<date> <CODE>.csv`, with the same 27 columns
as the H10 export.

## Keywords

The easiest way is the **Keywords** section of the download page (see below):
add a search term, remove one, or click **Run now**. Adding a keyword makes its
first file right away (about 5 minutes); after that it's included every day.

Or edit `config.json` directly. `code` is the suffix in the file name, `query` is
what's typed into Walmart search:

```json
{ "code": "SS", "query": "satin sheets" }
```

## Schedule

`.github/workflows/xray.yml` runs every day at 12:00 UTC and commits new CSVs to
`output/`. Change the `cron` line to move it. To run it now: GitHub → Actions →
"Walmart Xray export" → Run workflow. Each run's CSVs can also be downloaded from
the run page (`xray-csv` artifact).

## Download page

A simple page lists the latest day's files plus every previous day, with a CSV
download per keyword and a .zip per day. It's served by GitHub Pages at
`https://avillanosaitsolutions.github.io/h10/` and republished automatically
after each daily run (`.github/workflows/pages.yml`).

One-time setup on GitHub:

1. GitHub Pages needs a public repo, or a paid plan for a private one. The page
   itself is public to anyone with the link.
2. Repo → Settings → Pages → Source: **GitHub Actions**.

### Letting someone edit keywords from the page

Anyone with the link can download. Editing keywords needs a GitHub token, which
the page keeps only in that person's browser:

1. GitHub → your profile picture → Settings → Developer settings → Personal access
   tokens → **Fine-grained tokens** → Generate new token.
2. **Resource owner:** AvillanosaITSolutions. **Repository access:** Only select
   repositories → `h10`. Set an expiration you're comfortable with.
3. **Repository permissions:** Contents → Read and write; Actions → Read and write.
   Leave everything else at No access.
4. If the organization requires approval for fine-grained tokens, approve it under
   the org's Settings → Personal access tokens → Pending requests.
5. Send the token privately. She opens the page, clicks **Edit keywords**, pastes
   it, and clicks Connect. **Sign out** removes it from that browser.

The token can change this repo's files and run its workflows, nothing else. To
take access away, delete the token on GitHub.

The page source is `web/index.html`. `python -m xray.site` builds the site into
`site/` from `output/`. To preview it locally:

```powershell
python -m xray.site
python -m http.server 8765 --directory site
```

## Where each column comes from

| Column | Source |
|---|---|
| Product Details, URL, Image URL, Category, Product ID, Price, Ratings, Review Count | Walmart search results / product page |
| Brand, UPC Code, Images, Active Sellers #, NextDay Eligible, 2-Day Delivery, Seller type | Walmart product page |
| Tags in Product Details | `(W+)` Walmart+ badge, `(PS)` Pro Seller, `(SP)` sponsored, `(P)` Walmart Fulfillment Services (best match to H10's `(P)`; agreed on 19 of 22 items checked) |
| Walmart Sales | **Estimate.** Model fitted to the H10 exports in `base/` from review count, rank, rating, price, next-day and sponsored. Revenue = sales x price. |
| Rating Score | rating x 20 (identical to H10) |
| Content / Offer / Listing Score | **Estimate.** Content: title length, images, description, key features. Offer: price and stock. Listing: weighted blend fitted to H10. |
| ASIN, AMZ * | Always `N/A`; Amazon data isn't collected. |

Delivery speed (NextDay / 2-Day) is what Walmart shows its default location
(Sacramento, CA), as in H10.

UPC Codes are written in full (e.g. `762027290160`). The H10 files show
`7.62027E+11` only because they were saved from Excel.

## Recalibrating the estimates

Put fresh H10 Xray exports in `base/` and run:

```powershell
python -m xray.calibrate "base/*.csv"
```

This rewrites `xray/model.json`. Commit it.

## If Walmart blocks it

Walmart sometimes answers automated requests with a "Robot or human?" check. The
app doesn't try to get past it. It retries a few times, then that keyword fails and
the Actions run is marked failed. Keywords that succeeded are still committed.
GitHub's cloud runners are blocked more often than a home connection. If that keeps
happening, run `python -m xray` on a local machine on a schedule instead (Windows
Task Scheduler).
