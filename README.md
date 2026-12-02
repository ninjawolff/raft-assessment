# Raft order agent challenge

A natural-language agent over the supplied dummy customer API. The OpenRouter
model interprets the question into a constrained JSON plan. Python parses every
order, applies exact filters, performs the arithmetic, and formats the answer.

## Run

Requires Python 3.10+ and an OpenRouter API key. From this directory:

```bash
export OPENROUTER_API_KEY='your-key-here'
./run.sh
```

The launcher installs Flask into a local virtual environment on first run if
it isn't already installed. Subsequent runs use the existing installation.

Once running, ask a question at `orders>`, or pass one to the same launcher:

```bash
./run.sh 'Show me all orders where the buyer was located in Ohio and total value was over 500'
./run.sh 'What was the total sales volume from computer peripherals?'
```

The launcher starts and stops the local API. If you received the challenge's
original `dummy_customer_api.py`, replace the included demo file with the
original; the agent accepts its `raw_orders` response and unstructured strings.
The demo file is a compatible stand-in reconstructed from the screenshot, not
the challenge's original source. Every server startup generates new orders.

### Architecture

```mermaid
flowchart LR
    Q[Question] --> L[OpenRouter plan]
    L --> V[Validate plan]
    V --> A[Customer API]
    A --> P[Parse and calculate]
    P --> R[Answer]
```

The model receives a schema and the question, **never the customer data**.
Validation rejects unknown fields, invalid operators, invalid numbers, and
unsupported categories. The customer API response is fully parsed before
any answer, so malformed orders cannot silently change aggregates. Every
question retrieves the current API data. This avoids assuming a fixed sample
when the backend generates random orders or changes between requests.

The `computer_peripherals` category uses the explicit `PERIPHERALS` set in
`agent.py`; edit that set if your intended category differs. An order's `Items`
field lists product names but does not give individual prices. Accordingly,
for item or category queries the agent reports matching orders, matching item
entries, and the **combined value of entire matching orders**. It explicitly
does not claim that value is item-specific sales revenue.

Run deterministic local checks with `.venv/bin/python -m unittest discover -s tests -v`
after the launcher creates the virtual environment. If Flask is installed in
your main Python environment, `python -m unittest discover -s tests -v` works too.
Live OpenRouter calls require your key and are not part of these tests.

If you run your own customer API separately, set `CUSTOMER_API_URL` to its
orders endpoint and run `python agent.py`. The launcher is intended for the
bundled challenge API on port 5001.
