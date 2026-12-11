# Privacy Policy

Effective 2026-12-10. Copyright Serverless Ventures LLC. Noncommercial use only.

Super Trends is software you run yourself. This page describes what the software
does with data. Whoever operates an instance is responsible for that instance and
may have their own policy.

## What the project collects

Nothing. The software sends no telemetry, analytics, or usage data to Serverless
Ventures LLC or anyone else.

## What an instance stores

- Market data from the provider the operator configures, scores, picks, run
  records, and outcomes, in the operator's own database.
- A watchlist of ticker symbols, if you keep one.
- Logs of requests and runs, kept by the operator's settings.

It never asks for or stores your holdings, account size, risk tolerance, or
goals.

If the operator opts in to simulated paper trades on an Alpaca paper account
(off by default), the instance also stores the paper orders it sent, their
status and profit and loss, and an audit trail of order events. The paper key
pair is set on the server only, from the environment or a Kubernetes Secret.
It is never entered in the UI, never stored in the database, and never logged.
Orders go only to Alpaca's paper host, under Alpaca's own privacy terms.

## What your browser stores

- Your theme choice and chart overlay toggles, in local storage.
- An API token only if you choose to save it; by default it is kept in memory and
  dropped when you close the tab.

The UI sets no tracking cookies and loads no third-party scripts, fonts, or images.

## Where data goes

An instance makes outbound calls only to the market data provider, the
fundamentals provider, and the language model endpoint that the operator
configures. Ticker symbols and market data are sent to those providers; nothing
about you is.

## Contact

Questions about this policy: open an issue in the source repository. Security
reports: see [SECURITY.md](SECURITY.md).

© 2026 Serverless Ventures LLC. All rights reserved.
