# Dark Pattern Detector

A Chrome extension (Manifest V3) that finds deceptive design on the page you are viewing (fake urgency, scarcity, confirmshaming, hidden costs and forced sign-ups), explains each finding, and lets you say whether it is right. A FastAPI backend with PostgreSQL stores scans and feedback; an admin reviews the feedback, approved examples go into a training set, and each rebuilt model version is scored on a fixed test set so you can see whether it got better.

Built as the take-home assignment for the Chrome Extension Developer role at emagine, 2 December 2026.

![Findings highlighted on Agoda after one round of feedback](docs/screenshots/02-page-v2.png)

## Try it (about 10 minutes)

You need Python 3.12 or newer, PostgreSQL 14 or newer (or Docker or Podman), and Chrome. Every command starts in the repository folder.

**1. Get the code.**

```sh
git clone https://github.com/r44j-vadeghar/dark-pattern-detector.git
cd dark-pattern-detector
```

**2. Create the database.** With a local PostgreSQL:

```sh
createdb dark_patterns
```

Or with the container in `compose.yaml`:

```sh
docker compose up -d
export DATABASE_URL=postgresql://dark_patterns:dark_patterns@localhost:5433/dark_patterns
```

**3. Start the backend.**

```sh
cd backend
uv sync                      # or: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8000
```

The first start creates the tables, loads the test set and builds model version 1. http://localhost:8000/api/health answers `{"ok": true, "model_version": 1}`.

**4. Load the extension.** Open `chrome://extensions`, turn on **Developer mode**, press **Load unpacked** and choose the `extension` folder. Pin **Dark Pattern Detector** from the puzzle-piece menu.

**5. Scan a live page.** Open [Agoda's hotels in Bengaluru](https://www.agoda.com/search?city=4923) and pick any dates, wait for the list to load, then open the extension and press **Scan this page**. Findings are outlined on the page and listed in the popup with their category, text, confidence and reasons. Click one to scroll to it; hover a badge on the page to see why it was flagged. Live pages change every day, so the findings will differ from the ones below.

| Page                                                        | URL                          |
| ----------------------------------------------------------- | ---------------------------- |
| Admin (token `dev-admin-token` unless `ADMIN_TOKEN` is set) | http://localhost:8000/admin/ |
| API docs                                                    | http://localhost:8000/docs   |

## The feedback loop on a live page

Agoda, 2 December 2026. Version 1 flags "Special Price - Limited time only!" and "Hurry! 47% of properties on our site are fully booked!" as fake urgency, but it misses the booking pressure under each hotel ("Last booked 35 mins ago", "3 still available") and prices shown "Per night before taxes and fees".

1. **Scan.** As in step 5 above. Version 1 finds 4.
2. **Read why.** Each finding lists its reasons in the popup and in the badge's tooltip on the page.
3. **Send feedback.** On a finding, press **Correct**, **Not a dark pattern** or **Wrong category**; here, **Correct** on "Hurry! 47% …". For a miss, select "Last booked 46 mins ago" on the page, open **Report one it missed**, press **Use selected text**, choose **Scarcity** and press **Send for review**. Do the same for "3 still available" (**Scarcity**) and "Per night before taxes and fees" (**Hidden costs**).
4. **Stored for review.** Each report is saved as pending with the URL, the model version that ran and an anonymous install id. Nothing changes for users yet.
5. **Review.** In the admin page, **Feedback review** shows each report with its checks: other people who sent the same report, reports that disagree, and whether the text is in the test set. Approve with the label to learn, or reject.
6. **Rebuild.** In **Model versions**, press **Rebuild from the dataset**. Version 2 is scored on the same fixed test set and shown beside version 1: F1 goes from 80% to 86.2%, recall from 75.9% to 86.2%.
7. **Scan again.** Reload Agoda and scan. 4 findings become 18: every "still available", "Last booked … ago" and "Per night before taxes and fees" under every hotel, not only the ones reported, each with the reason "Matches an example a reviewer confirmed". "Hurry! 47% …" rises from 50% to 95% sure.
8. **Roll back.** If a version is worse, **Make active** on an older one switches back.

|                                                            |                                                               |
| ---------------------------------------------------------- | ------------------------------------------------------------- |
| ![Agoda on version 1](docs/screenshots/08-page-v1.png)     | ![Agoda on version 2](docs/screenshots/02-page-v2.png)        |
| Agoda on version 1: fake urgency only                      | Agoda on version 2: booking pressure and drip pricing learned |
| ![Popup, version 1](docs/screenshots/01-popup-v1.png)      | ![Popup, version 2](docs/screenshots/07-popup-v2.png)         |
| Popup on version 1                                         | Popup on version 2                                            |
| ![Reporting a miss](docs/screenshots/04-report-missed.png) | ![Why it was flagged](docs/screenshots/03-reason-learned.png) |
| Reporting a pattern it missed                              | The reason, naming the example a reviewer confirmed           |
| ![Feedback review](docs/screenshots/05-admin-review.png)   | ![Model versions](docs/screenshots/06-admin-versions.png)     |
| Feedback waiting for review, with its checks               | Version 2 against version 1 on the test set                   |

Screenshots from this exact run, 2 December 2026, in Chrome driven by Playwright.

## Live sites checked

Checked in headless Chrome on 2 December 2026.

| Site                                                                | Result                                                                                                                                                                 |
| ------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Agoda, hotel search                                                 | Fake urgency found ("Limited time only!", "Hurry! 47% of properties … fully booked!"); booking pressure and drip pricing missed by version 1, learned through the loop |
| Flipkart, product search                                            | Scarcity found ("Only few left" on each listing)                                                                                                                       |
| Flipkart, product page                                              | Nothing found; "+₹19 Protect Promise Fee" is a fee version 1 misses, a good one to report                                                                              |
| Amazon, Booking.com, Myntra, Nykaa, MakeMyTrip, Meesho, Ajio, Croma | Refused the automated browser, so not checked. They load in a normal Chrome window, where the extension works the same way                                             |

Confirmshaming and forced sign-ups mostly appear at sign-in, at checkout or in pop-ups, which a scan of a search page does not reach. Open a shop's sign-in or checkout page, or a newsletter pop-up, and scan there; the tests cover each rule for all five categories.

## Configuration

| Variable            | Default                                          | Used for                                         |
| ------------------- | ------------------------------------------------ | ------------------------------------------------ |
| `DATABASE_URL`      | `postgresql://localhost:5432/dark_patterns`      | The database                                     |
| `ADMIN_TOKEN`       | `dev-admin-token` (with a warning in the log)    | The `X-Admin-Token` header for admin endpoints   |
| `TEST_DATABASE_URL` | `postgresql://localhost:5432/dark_patterns_test` | Tests only; this database is wiped on every test |

To start again from version 1, stop the backend, then `dropdb dark_patterns && createdb dark_patterns` and start it again.

## What is in the repository

```
extension/      Chrome extension: popup, content script, icons (no build step)
backend/        FastAPI app, rule engine, schema, tests
  app/main.py       app setup, CORS, the /admin page
  app/routes/       scans.py, feedback.py, models.py (dataset and versions)
  app/deps.py       database connection and admin token checks
  app/detector.py   rules, learned examples, scoring, evaluation
  app/db.py         connection, schema setup, model versions
  app/schema.sql    tables
  app/test_set.json fixed, hand-labelled test set (44 sentences)
admin/          Admin review page (plain HTML, CSS, JS), served at /admin
docs/           architecture.md, api.md, openapi.json, screenshots/
compose.yaml    Optional PostgreSQL in a container
```

## Tests

```sh
cd backend
createdb dark_patterns_test   # once
.venv/bin/python -m pytest
```

21 tests: each detection rule and context signal, learning from a missed pattern and from a false alarm, the evaluation numbers, the full loop through the API (scan, feedback, review, rebuild, better results, roll back), feedback validation (duplicates, wrong category, missing category), the test set never entering training, nested elements reported once, every copy of a repeated pattern reported, and admin access.

## How detection works

The brief allows a rule-based approach, NLP or machine learning, and asks for a working end-to-end MVP over a complex AI solution. This build uses rules plus a light NLP layer that learns from reviewed feedback:

- **Rules:** 14 weighted patterns across the five categories, each with a plain-language reason. Several matches combine into one confidence score.
- **Behaviour on the page:** a ticking timer, a timer that restarts on reload, the "no" button of an offer, a fee with an amount at checkout, a password field with no guest option. Each one raises the confidence of a matching rule.
- **Learning from feedback (NLP):** text is normalised (lower case, numbers and punctuation removed) and compared with every reviewer-approved example by sequence similarity. A close match to a "not a dark pattern" example removes a false alarm; a close match to a missed pattern finds it, and the reason names the example.
- **Versions and scores:** each rebuild is a new model version, scored for precision, recall and F1 on a fixed test set that is never trained on.

No machine-learning model is trained yet. With a handful of approved examples a classifier would only memorise them. The training set is already stored with labels, so a classifier can be added later as another model version and compared on the same test set (see Future improvements).

## What is implemented

| Task in the brief                                                                                                                        | Where                                                                  |
| ---------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| 1. MV3 extension that scans the active page, extracts text and UI elements, lists findings in the popup                                  | `extension/`                                                           |
| 2. Five categories with category, text, confidence and reason                                                                            | `backend/app/detector.py`, popup                                       |
| 3. Highlights on the page, the reason on click, a website-level summary                                                                  | `extension/content.js`, popup summary, `GET /api/sites/{host}/summary` |
| 4. Feedback: correct, incorrect, wrong category, missed; stored with the detection, scan, model version, URL and an anonymous install id | popup, `POST /api/feedback`                                            |
| 5. APIs to receive detections, submit and list feedback, keep history, validate feedback                                                 | [`docs/api.md`](docs/api.md)                                           |
| 6. Admin review, validated dataset, rebuilt versions, performance per version                                                            | `admin/`, `POST /api/models/rebuild`, `GET /api/models`                |

The design and the reasons for each choice are in [`docs/architecture.md`](docs/architecture.md).

## Limitations

- **Page text goes to the server.** Detection runs in the backend so that one engine scores both live pages and the test set. A public version would need a privacy notice, or the engine moved into the extension.
- **The server address is fixed** to `http://localhost:8000` in `extension/popup.js` and the manifest's host permissions.
- **Rules are English only** and tuned to common phrasings. Text inside images, canvas, iframes and closed shadow roots is not read.
- **Hidden costs are judged on one page.** The brief describes charges revealed during checkout; the detector flags fee lines on checkout pages, but it does not compare the price on the product page with the total at payment.
- **Forced action is judged by wording and by a password field without a guest option**, not by following the flow.
- **Learning is by similarity**, so an approved example fixes close variants ("5 others have this in their cart right now", "4 other shoppers have this in their basket") but not differently worded ones: after learning "No hidden fees at checkout.", "We never add hidden charges" is still a false alarm.
- **The test set is small (44 sentences, 7 in the wording of live travel and shopping pages)**, so the scores show direction, not precision.
- **One shared admin token**, no user accounts or audit log; no rate limiting on feedback beyond one report per install per text.

## Future improvements

- Move the engine into the extension and send only feedback to the server. Rules and examples are data, which an MV3 extension may download (only remote code is forbidden), so new versions would still reach users without a store update.
- Track prices across product, cart and payment pages to catch charges that appear late.
- Once there are a few hundred approved examples, train a small text classifier (TF-IDF with logistic regression, then a distilled transformer) on the same dataset and compare it with the rules as another model version.
- Weigh reports by reviewer trust and agreement, and sample approved items for a second review.
- An LLM explanation for borderline detections, shown as a suggestion to the reviewer.
- Admin accounts with roles, an audit log, and rate limits per install.
- Firefox support and a side panel that stays open while you browse.
