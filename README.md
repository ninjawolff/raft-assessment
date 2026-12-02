# Raft order agent

A local order-question app with a browser UI and CLI. The requested
`openai/gpt-oss-120b:exacto` model interprets each question into a validated
plan. Python reads every order from the customer API and performs the filtering
and arithmetic. The model never sees the order records.

## What the assessment includes

The required agent answers natural-language questions using the supplied
customer API and runs with one command. The extra features are available in
both the browser and CLI where applicable:

| Feature | What it adds | Browser | CLI |
| --- | --- | --- | --- |
| Answer evidence | Shows matching orders, filters, and the calculation behind an answer | **Records behind the answer** | Evidence printed after each answer |
| Data quality | Counts bad and duplicate records, blocking calculations on invalid data | **Data quality** | `--quality` |
| Saved question checks | Repeats the assessment questions against fixed, hand-checked results | **Saved checks** | `--checks-offline` or `--checks` |
| Editable product categories | Changes which exact products belong to each category | **Product categories** | `--categories`, `--products`, `--category-*` |
| Forecast comparison | Tests three traditional statistical methods on held-out orders | **Next order forecast** | `--forecast` |
| Order history | Saves and inspects checked API datasets; compares a forecast of the next dataset after 10 snapshots | **Order history** | `--snapshot`, `--history`, `--history-show`, `--forecast-history` |
| Dark and light mode | Remembers a display preference in the browser | **Dark mode** / **Light mode** | Browser only |

The language model is used only to interpret a question or perform the **live**
saved question checks. The forecasts, offline checks, data quality report,
category editing, and order history work without an OpenRouter key.

## Start the app and enter your key

Requires Python 3.10+ and Bash (Windows users can run it in WSL). Extract this
ZIP, open a terminal inside `raft-order-agent`, and start the UI with:

```bash
./run.sh
```

Open **http://127.0.0.1:8000**. The launcher starts the dummy customer API on
port 5001, installs Flask in `.venv` if needed, and stops the API when you press
Ctrl+C. Keep this terminal open while using the UI. Asking questions or
running live saved checks requires a key.

Enter your OpenRouter key in the same terminal **before** starting `./run.sh`:

```bash
read -r -s -p 'OpenRouter key: ' OPENROUTER_API_KEY
echo
export OPENROUTER_API_KEY
./run.sh
```

The hidden `read` prompt keeps the key out of your terminal history. It stays
in that terminal's environment until the shell closes; no `.env` file is
created or committed. If you open a second terminal for the CLI, repeat those
three key commands there. Never put the key in the README or source files.
To remove the key from the current shell, run `unset OPENROUTER_API_KEY`.

If you have the original `dummy_customer_api.py` supplied by the challenge,
replace the included demo file with it before starting. The demo was recreated
from the screenshot and generates a fresh sample at each startup. The agent
accepts the challenge API's `raw_orders` text format.

## Browser UI

The navigation at the top jumps to the main features. The **Dark mode** button
switches themes and remembers the choice in that browser.

| Section | How to use it |
| --- | --- |
| **Ask** | Type a natural-language question and click **Ask the agent**, or click either example question. A key is required. |
| **Records** | A list question opens its matching records automatically. For a summary, expand **Records behind the answer**. It shows the exact filters, calculation, order IDs, buyers, locations, totals, and items. On phones, each record is a labeled card. |
| **Next order forecast** | View the next order estimate and chart. Compare linear regression, the training mean, and the last observed total in the table. The method with the smallest held-out mean absolute error (MAE) supplies the headline estimate. **Refresh forecast** rereads the API without OpenRouter. |
| **Order history** | The UI saves the current checked dataset at startup. Click **Save current snapshot** after the API data changes, or **Refresh history** to reread the saved list. Expand a snapshot to inspect its actual buyer, location, total, and items. An identical dataset is not saved twice. After 10 distinct snapshots, the next snapshot estimate appears with a three-method error comparison. |
| **Saved checks** | **Check calculations offline** verifies the fixed examples without a model call. **Check with OpenRouter** also tests whether the model produces the expected query plan. This makes two model requests and requires a key. Passing and failing parts appear under each question. |
| **Product categories** | Create a category using lowercase words and underscores (for example, `office_supplies`), add exact item names using suggestions from current orders, remove an item with ×, or delete a category. Changes apply to new questions immediately. |
| **Data quality** | Check counts of received, valid, malformed, and duplicate orders. **Recheck data** rereads the API. Bad records block answers and forecasts instead of being ignored. |

For a quick UI walkthrough, first look at **Data quality**, then ask one of
the questions below. Expand **Records behind the answer** to check exactly
which orders contributed. Run **Check calculations offline**, inspect the
**Next order forecast** table, and open **Order history** to inspect the
snapshot saved on startup. To edit a category, create `office_supplies`,
select an exact item from the suggestions, and ask a question using that
category name. Use **Dark mode** in the header to change the appearance.

Try these two assessment questions in the **same session**, so both use the
same generated sample:

```text
Show me all orders where the buyer was located in Ohio and total value was over 500
What was the total sales volume from computer peripherals?
```

## CLI

Stop the UI with Ctrl+C, then start an interactive CLI session:

```bash
./run.sh --cli
```

Type a question at `orders>`; enter `exit` to quit. Every answer prints its
matching order IDs and how many orders were checked. You can also run one
question in a single command:

```bash
./run.sh --cli 'Show me all orders where the buyer was located in Ohio and total value was over 500'
```

These commands expose the remaining features; run each from the extracted
`raft-order-agent` folder:

```bash
./run.sh --cli --quality
./run.sh --cli --forecast
./run.sh --cli --snapshot
./run.sh --cli --history
./run.sh --cli --history-show 1
./run.sh --cli --forecast-history
./run.sh --cli --checks-offline
./run.sh --cli --checks
./run.sh --cli --categories
./run.sh --cli --products
./run.sh --cli --category-create office_supplies
./run.sh --cli --category-add office_supplies 'sticky notes'
./run.sh --cli --category-remove office_supplies 'sticky notes'
./run.sh --cli --category-delete office_supplies
```

`--checks` makes two OpenRouter requests; the other non-question commands do
not require a key. Failed checks and blocked data return a nonzero exit status.
`--products` lists item names currently found in the API to help you edit
categories.
`--snapshot` saves a validated copy of the current API orders; `--history`
lists stored datasets newest first; `--history-show ID` prints every order
in one saved dataset; `--forecast-history` compares methods on saved dataset
totals after at least 10 distinct snapshots. These commands work without an
OpenRouter key. To create another distinct snapshot with the bundled demo,
stop and restart the launcher, then save again; each launch generates a fresh
sample. The UI also captures one on startup.
Each `./run.sh --cli ...` run starts a fresh demo API sample. For several
questions over identical orders, use the interactive CLI or leave the UI
running and, from a second terminal in this folder, run `python agent.py`.
Use `python agent.py --quality`, `--forecast`, or `--categories` there as well.

To see the history comparison with the bundled demo, stop the UI, then save
10 different samples. Each launcher run creates one fresh API sample:

```bash
for i in $(seq 1 10); do ./run.sh --cli --snapshot; done
./run.sh --cli --history
./run.sh --cli --forecast-history
```

This is a demonstration of the feature, not a meaningful sales forecast:
the demo samples are random. The UI's **Save current snapshot** button does
not create new data by itself. If the API has not changed, it reports that
the snapshot already exists. For genuine history, capture a distinct dataset
whenever your actual customer API updates.

## How the extra features work

### Saved checks and categories

`saved_checks.json` contains five fixed orders, the two assessment questions,
their expected query plans, matching IDs, and hand-calculated totals. Offline
checks use those saved plans to verify parsing and calculations; live checks
ask OpenRouter for each plan first. Both modes use the **default** category
fixture, so your category edits do not change the expected results. The checks
never use the random customer API sample.

`categories.default.json` ships with the initial `computer_peripherals` list.
The first edit writes `categories.json` beside the app. This local file is in
`.gitignore`, so normal Git commits do not include your edits. To restore the
default categories, stop the app and remove `categories.json`; restart the app.
Category item names must match the API's item names, regardless of case.

The API reports an order total, not prices for individual items. An item or
category answer therefore gives matching order and item counts plus the value
of **entire matching orders**. It never treats that value as item-only revenue.

### Forecast comparison

The order forecast compares three methods: a linear regression of total on
numeric order ID, a constant training mean, and the last training order's
total. Each predicts the newest 20% of orders without using those orders for
training. The method with the smallest held-out mean absolute error (MAE)
wins; ties favor the mean, then the last observed value. All three methods
then refit or update on all records to estimate the next order. The comparison
table shows both errors and next estimates, including the winning method.

Use **Refresh forecast** in the browser or `./run.sh --cli --forecast` to see
the result. MAE is the average dollar difference between a prediction and an
actual held-out order; lower is better. A random dataset can make the mean or
last observed value beat the trend, so the displayed winner can change.

### Order history

Order history lives in `order_history.sqlite3` beside the source by default.
It stores buyer names, locations, totals, item names, and capture times, so
keep it on a trusted computer. The database is gitignored and is excluded from
the distributed ZIP. Set `ORDER_HISTORY_DB=/path/to/history.sqlite3` before
launching if you want a different location. The source data must pass quality
checks before it can be captured. Unchanged datasets are deduplicated even if
their order in the API response changes. The UI lists the latest 100 saved
datasets and fetches the full records only when you expand one. The CLI can
show a record by ID even when it is older.

The history forecast compares the same three methods on the chronological
totals of up to 1,000 distinct snapshots, holding out the newest 20%. It
estimates the **total in a future captured dataset**, not accumulated revenue.
The bundled demo creates random samples when it starts; repeated demo captures
are not a meaningful sales trend. A lower held-out error is evidence about
these samples, not a guarantee of future accuracy. Neither forecast calls the
language model.

## Design, tests, and direct use

```mermaid
flowchart TD
    Q[Browser or CLI question] --> L[OpenRouter plan]
    L --> V[Validate against current categories]
    V --> D[Parse and check API records]
    D --> A[Calculate answer and evidence]
    D --> F[Three-method forecast comparison]
    D --> H[SQLite order snapshots]
    H --> F
    S[Fixed saved checks] --> V
```

All orders are checked for malformed fields and duplicate IDs before an answer
or forecast. The model output must conform to the allowed plan fields and
category names. UI responses are rendered as text, not HTML.

After the launcher has installed Flask, run local tests:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

If Flask was already installed in the system Python and `.venv` was not
created, use `python -m unittest discover -s tests -v`. Tests do not use your
OpenRouter key; run `--checks` separately to verify the live model.

To use an already-running API instead of the bundled demo, set
`CUSTOMER_API_URL` to its orders endpoint and run `python web_app.py` or
`python agent.py`. The launcher itself always starts the bundled API.


<img width="1343" height="3457" alt="snipmint-2026-12-02_10-06-27" src="https://github.com/user-attachments/assets/296aca48-df8e-466e-9cee-1f31193fd553" />

