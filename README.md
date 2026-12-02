# Raft order agent challenge

Ask questions about the dummy customer API through a browser or the CLI. The
OpenRouter model turns each question into a small, validated query plan. Python
parses the orders, filters them, and performs the calculations. The browser also
shows the source orders, data quality, and a simple forecast.

## Setup and one-command run

Requires Python 3.10+, Bash, and an OpenRouter key. In the extracted
`raft-order-agent` directory:

```bash
export OPENROUTER_API_KEY='your-key-here'
./run.sh
```

The key stays in your terminal environment; do not add it to the repository.
On Windows, use WSL for the Bash launcher. If Flask is missing, the launcher
creates `.venv` and installs `requirements.txt` there. It starts the sample API
on `127.0.0.1:5001` and the web app on `127.0.0.1:8000`. Press Ctrl+C to stop
both. A second run starts with a newly generated sample of orders.

If you have the challenge's original `dummy_customer_api.py`, replace the
included file before running. The bundled file is a compatible demo recreated
from the screenshot, not the original source. The agent accepts `raw_orders`
and unstructured order strings from the challenge API.

## Browser UI

Open **http://127.0.0.1:8000** after running `./run.sh`.

1. Type an order question and click **Ask the agent**, or click an example:
   - `Show me all orders where the buyer was located in Ohio and total value was over 500`
   - `What was the total sales volume from computer peripherals?`
2. Open **Evidence** below the answer to see filters, the calculation, and
   every matching order ID with its buyer, location, total, and items. An empty
   result shows zero matches; an unsupported question says no orders were read.
3. Read **Next order forecast** for the predicted next total, the recent-order
   chart, and held-out error beside a constant-mean baseline. Click **Refresh
   forecast** to recalculate without an OpenRouter call.
4. Read **Data quality** to see records received, valid unique orders,
   malformed records, and duplicate IDs. Click **Recheck data** to read the API
   again. If records are bad or duplicated, questions and forecasts stop
   instead of silently using a partial set.

The UI checks quality on page load and after each question. It shows order data
as text rather than interpreting it as HTML.

## Command-line interface

The same launcher starts the API for the CLI. Use a single quoted question or
enter interactive mode:

```bash
./run.sh --cli 'Show me all orders where the buyer was located in Ohio and total value was over 500'
./run.sh --cli 'What was the total sales volume from computer peripherals?'
./run.sh --cli
```

In interactive mode, type questions at `orders>` and enter `exit` to quit.
Every answer includes the matching order IDs and the number of orders checked.
To access the other features from the CLI:

```bash
./run.sh --cli --quality
./run.sh --cli --forecast
```

`--quality` prints record counts and each bad row; it exits with an error if
the data is blocked. `--forecast` prints the predicted total, holdout error,
baseline error, and a caution about random sample data. Neither command calls
OpenRouter. Each launcher run creates a new sample, so ask both comparison
questions in the **same interactive session** if you want the same orders.

## What the numbers mean

The customer API names items but gives no per-item prices or categories. The
`PERIPHERALS` set in `agent.py` defines which items count as peripherals. For
an item or category question, the agent reports the number of matching orders,
matching item entries, and the combined value of **entire matching orders**.
That last figure is not item-specific revenue. The Evidence panel shows the
orders that went into the calculation.

`prediction.py` fits a linear regression to numeric order IDs and order
totals. It holds out the newest 20% of orders to measure mean absolute error,
compares that with a constant-mean prediction, then fits all orders for the
next-order estimate. It caps negative estimates at zero. Random demo data may
have no useful trend; a model that fails to beat the baseline is not a sound
forecast for real decisions.

## Design and tests

```mermaid
flowchart TD
    Q[Browser or CLI question] --> L[OpenRouter query plan]
    L --> V[Validate fields and values]
    V --> D[Customer API and data checks]
    D --> C[Filter and calculate]
    C --> E[Answer and order evidence]
    D --> F[Regression forecast]
```

The model sees the question and permitted plan fields, not the customer data.
Unknown fields and invalid numbers are rejected. Every order is parsed and
checked for duplicate IDs before calculating any answer or forecast.

After the first launcher run has installed Flask, run the tests with:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

If Flask is installed in your main Python environment and no `.venv` was
created, use `python -m unittest discover -s tests -v`. Tests mock the model,
so a live OpenRouter request still requires your key.

To connect to an already running customer API instead of starting the bundled
one, set `CUSTOMER_API_URL` to its orders endpoint and run `python web_app.py`
or `python agent.py`. The `run.sh` launcher is designed for the bundled API.
