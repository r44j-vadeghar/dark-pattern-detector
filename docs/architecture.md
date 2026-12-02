# Architecture

Dated 2 December 2026.

## The pieces

```mermaid
flowchart LR
    subgraph Browser
        P[Popup<br/>popup.html / popup.js]
        C[Content script<br/>content.js]
        W[Web page]
    end
    subgraph Server["FastAPI backend"]
        A[REST API<br/>app/routes/]
        D[Detector<br/>app/detector.py]
        UI[Admin page<br/>/admin]
    end
    DB[(PostgreSQL)]

    P -- inject + messages --> C
    C -- reads DOM, highlights --> W
    P -- POST /api/scans --> A
    A -- text + features --> D
    D -- detections --> A
    P -- POST /api/feedback --> A
    UI -- review, rebuild --> A
    A <--> DB
```

| Piece           | Where                     | What it does                                                                                                                                                                                                                                                                                                                              |
| --------------- | ------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Extension popup | `extension/popup.*`       | Starts a scan, lists detections with category, text, confidence and reasons, shows the site summary, and sends feedback (correct, not a dark pattern, wrong category, missed).                                                                                                                                                            |
| Content script  | `extension/content.js`    | Injected only when you press Scan (`activeTab` + `scripting`). Collects visible short texts and their nesting, measures behaviour the server cannot see (is a timer ticking, did it restart after a reload, is this the "no" button, does the page ask for a password without a guest option), and draws highlights with a "why" tooltip. |
| API             | `backend/app/routes/`     | Receives scans, runs the detector, stores scans and detections, takes feedback, and serves the admin page.                                                                                                                                                                                                                                |
| Detector        | `backend/app/detector.py` | Rules plus learned examples. Pure functions, tested without a database.                                                                                                                                                                                                                                                                   |
| Admin page      | `admin/`                  | Reviews feedback, shows the dataset, rebuilds model versions and compares their scores.                                                                                                                                                                                                                                                   |

## How a scan works

1. The popup injects `content.css` and `content.js` into the active tab.
2. The content script walks the DOM and keeps each element whose visible text is 3 to 200 characters long, taking the innermost element that holds the text. It records the nearest candidate ancestor of each, so nested matches can be merged.
3. Text that looks like a timer is read twice, 1.2 seconds apart. If it changed, it is ticking. Its deadline is saved in `chrome.storage.local`; if a later scan computes a deadline more than 3 seconds later than the first one, the timer restarted on reload, which is the strongest sign of fake urgency.
4. The popup sends the candidates and page features to `POST /api/scans`.
5. The server runs the active model version over every candidate, keeps the strongest match in each nested chain, saves the scan and detections, and returns them with a count per category.
6. The content script outlines each detection in its category colour and adds a badge; clicking the badge shows the reasons.

## The detector

Every candidate gets a score per category.

- **Rules.** 14 regular expressions, each with a weight and a plain reason (`Claims very few items are left`). Several matches in one category combine as a noisy-OR: `1 - (1 - w1)(1 - w2)...`.
- **Context.** Behaviour from the content script adds weight: a ticking timer (+0.3), a timer that restarted (+0.9), the decline button (+0.2), a fee with an amount on a checkout page (+0.3), a password field with no guest option (+0.3). Context only strengthens a category some rule already matched.
- **Threshold.** A category at 0.5 or more is reported; the highest one wins.
- **Learned examples.** The active model version also holds every approved training example up to its build. Text is normalised (lower case, numbers become `#`, punctuation removed) and compared with each example by sequence similarity. At 0.72 or more the closest example decides: a label of `none` suppresses the detection (a fixed false alarm), any other label sets the category with confidence `0.55 + 0.4 × similarity` (a learned pattern). The reason names the example, so a reviewer can see why.

## The feedback loop

```mermaid
flowchart LR
    F[User feedback<br/>status: pending] --> R{Admin review}
    R -- reject --> X[Kept for the record,<br/>never trained on]
    R -- approve, label chosen --> T[(Training set)]
    T --> B[Rebuild]
    B --> V[New model version<br/>scored on the test set]
    V -- active --> S[Next scans]
    V -. roll back .-> O[Older version]
```

- **Nothing users send is trusted on its own.** Feedback is stored as `pending`. The server checks it on arrival: feedback on a detection must point at a real detection and takes its text from the database, not from the client; "wrong category" must name a different category; "missed" must name one; the same person cannot send the same report twice (a unique index, caught by name).
- **The reviewer sees evidence.** For each report the admin page shows how many other people sent the same report, how many disagree, which model version flagged it, and whether the same text is in the test set.
- **Approval chooses the label.** The proposed label follows the report (incorrect becomes `none`, wrong category and missed become the suggested category, correct keeps the detected one), and the reviewer can change it.
- **The test set never leaks.** 44 hand-labelled sentences (7 in the wording of live travel and shopping pages) are the fixed test set. An approved report whose normalised text equals a test sentence is recorded as approved but not added to training.
- **Versions are snapshots.** A rebuild records the highest training item id it includes, so every version can be rebuilt and compared exactly. Each version stores precision, recall, F1 and accuracy on the test set, overall and per category. Any version can be made active again.

## Tables

| Table            | Holds                                                                                                                                                                              |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `model_versions` | `version`, `max_train_item_id`, `train_size`, `metrics` (JSON), `is_active` (one at a time, by a partial unique index), `notes`                                                    |
| `scans`          | Each scan: `url`, `host`, `title`, anonymous `client_id`, `model_version`, `candidate_count`                                                                                       |
| `detections`     | Each detection of a scan: `ref`, `category`, `text`, `confidence`, `reasons` (JSON), `source` (`rules` or `learned`)                                                               |
| `feedback`       | Each report: `kind`, the detection and scan it refers to, `detected_category`, `suggested_category`, `text`, `normalized`, `status`, `final_label`, `reviewer_note`, `reviewed_at` |
| `dataset_items`  | Labelled text: `split` (`train` or `test`), `source` (`seed` or `feedback`), `label`, link to the feedback it came from                                                            |

## Design decisions

| Decision                                                    | Why                                                                                                                                                                                                                                                                                         |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Detection runs on the server                                | One implementation scores both live pages and the test set, so the numbers on the admin page describe exactly what users get. Improving the model needs no extension update. The cost is that page text goes to the server and the backend must be running (see Limitations in the README). |
| Behaviour is measured in the browser                        | Only the page can tell whether a timer ticks or restarts, or whether a password field has no guest option. These become features the server weighs.                                                                                                                                         |
| Rules plus nearest examples instead of a trained classifier | The brief asks for a working loop first. With tens of examples a classifier would overfit; examples that a reviewer can read and that show up in the reason are easier to trust and to undo. The dataset is already in the shape a classifier would need later.                             |
| A fixed test set, separate from training                    | Scoring a version on its own training examples would always look perfect.                                                                                                                                                                                                                   |
| Plain HTML, CSS and JavaScript, no build step               | Matches the suggested stack, and a reviewer can load the extension unpacked straight from the repository.                                                                                                                                                                                   |
| `activeTab` + `scripting`, no `<all_urls>` content script   | The extension reads a page only when you press Scan.                                                                                                                                                                                                                                        |
| PostgreSQL with plain SQL                                   | JSON columns for reasons and metrics, real constraints for one active version and one report per person.                                                                                                                                                                                    |
| Admin protected by a shared token                           | Enough for a single reviewer; compared in constant time. Real accounts are a future improvement.                                                                                                                                                                                            |
