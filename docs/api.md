# API

Base URL `http://localhost:8000`. Interactive docs are served by the backend at `/docs` (Swagger UI) and `/redoc`; the same schema is saved in [`openapi.json`](openapi.json).

Endpoints marked **admin** need the header `X-Admin-Token` (the `ADMIN_TOKEN` environment variable, `dev-admin-token` in development). A missing or wrong token gets `401`. Bad input gets `422` with the field that failed.

## Endpoints

| Method | Path                             | Who       | What it does                                                                                                                                                                         | Errors                                   |
| ------ | -------------------------------- | --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------- |
| GET    | `/api/health`                    | anyone    | Server is up; active model version.                                                                                                                                                  |                                          |
| POST   | `/api/scans`                     | extension | Receives a page's candidate texts and features, runs the active model, stores the scan and its detections, returns them.                                                             | 422                                      |
| GET    | `/api/scans?host=&limit=`        | admin     | Detection history, newest first, with the number found per scan.                                                                                                                     | 401                                      |
| GET    | `/api/scans/{id}`                | admin     | One scan with all its detections.                                                                                                                                                    | 401, 404                                 |
| GET    | `/api/sites/{host}/summary`      | extension | Website-level summary: scans so far, first and last scan, counts per category in the latest scan, feedback reports for the site.                                                     |                                          |
| POST   | `/api/feedback`                  | extension | Submits feedback: `correct`, `incorrect`, `wrong_category` or `missed`. Stored as `pending`.                                                                                         | 404 (detection), 409 (already sent), 422 |
| GET    | `/api/feedback?status=pending`   | admin     | Feedback records with validation checks: `agreeing_clients`, `conflicting_reports`, `in_test_set`, `proposed_label`. `status` is `pending`, `approved`, `rejected` or empty for all. | 401                                      |
| POST   | `/api/feedback/{id}/review`      | admin     | Approve (with an optional label override) or reject. Approval adds the text to the training set unless it is in the test set.                                                        | 401, 404, 409 (already reviewed), 422    |
| GET    | `/api/dataset?split=train`       | admin     | Labelled examples, `train` or `test`.                                                                                                                                                | 401                                      |
| GET    | `/api/models`                    | anyone    | Every model version with its test-set metrics, newest first.                                                                                                                         |                                          |
| POST   | `/api/models/rebuild`            | admin     | Builds a new version from the current training set, scores it on the test set and makes it active.                                                                                   | 401                                      |
| POST   | `/api/models/{version}/activate` | admin     | Makes an older or newer version active again.                                                                                                                                        | 401, 404                                 |

Categories are `fake_urgency`, `scarcity`, `confirmshaming`, `hidden_costs`, `forced_action`; a label can also be `none` (not a dark pattern).

## Examples

### Scan a page

```http
POST /api/scans
Content-Type: application/json

{
  "url": "https://shop.example/checkout",
  "title": "Checkout",
  "client_id": "docs-example-01",
  "page": { "is_checkout": true, "has_password_field": false, "has_guest_option": false },
  "candidates": [
    { "ref": "dp-1", "text": "Only 2 left in stock" },
    { "ref": "dp-2", "text": "Convenience fee ₹49", "parent": null },
    { "ref": "dp-3", "text": "Add to cart" }
  ]
}
```

Each candidate may carry `features`: `ticking`, `resets_on_reload`, `is_decline` (all booleans), and `parent`, the `ref` of the nearest enclosing candidate.

```json
{
  "scan_id": 3,
  "model_version": 2,
  "host": "shop.example",
  "detections": [
    {
      "id": 17,
      "ref": "dp-1",
      "category": "scarcity",
      "text": "Only 2 left in stock",
      "confidence": 0.7,
      "reasons": ["Claims very few items are left"],
      "source": "rules"
    },
    {
      "id": 18,
      "ref": "dp-2",
      "category": "hidden_costs",
      "text": "Convenience fee ₹49",
      "confidence": 0.69,
      "reasons": ["Adds a fee on top of the item price", "Shown at checkout with an amount added to the total"],
      "source": "rules"
    }
  ],
  "summary": { "fake_urgency": 0, "scarcity": 1, "confirmshaming": 0, "hidden_costs": 1, "forced_action": 0 }
}
```

### Feedback on a detection

```http
POST /api/feedback

{ "kind": "incorrect", "client_id": "docs-example-01", "url": "https://shop.example/checkout",
  "text": "No hidden fees at checkout.", "detection_id": 21 }
```

`wrong_category` also needs `suggested_category`. The server takes the text and category from the stored detection, not from the request.

### Report a missed pattern

```http
POST /api/feedback

{ "kind": "missed", "client_id": "docs-example-01", "url": "https://shop.example/product",
  "text": "3 others have this in their cart", "suggested_category": "scarcity", "scan_id": 3 }
```

Both answer `201 {"id": 4, "status": "pending"}`.

### Review

```http
POST /api/feedback/4/review
X-Admin-Token: dev-admin-token

{ "decision": "approve", "label": "scarcity", "note": "Social proof pressure" }
```

```json
{ "id": 4, "status": "approved", "label": "scarcity", "added_to_dataset": true, "dataset_item_id": 39 }
```

### Rebuild

```http
POST /api/models/rebuild
X-Admin-Token: dev-admin-token

{ "notes": "Learned the cart message" }
```

```json
{
  "version": 2,
  "max_train_item_id": 40,
  "train_size": 2,
  "is_active": true,
  "metrics": {
    "test_size": 44,
    "precision": 0.96,
    "recall": 1.0,
    "f1": 0.98,
    "accuracy": 0.973,
    "per_category": { "scarcity": { "tp": 7, "fp": 0, "fn": 0 }, "hidden_costs": { "tp": 4, "fp": 1, "fn": 0 } }
  }
}
```

(`per_category` lists all five categories; two are shown here.)
