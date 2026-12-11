# Terms of Use

Effective 2026-12-10. Copyright Serverless Ventures LLC. Noncommercial use only.

These terms summarize how you may use Super Trends. The governing documents are
the [license](LICENSE) (PolyForm Noncommercial 1.0.0), [COMMERCIAL.md](COMMERCIAL.md)
for commercial use, and the [disclaimer](DISCLAIMER.md). If this page and one of
those documents differ, that document wins.

## What Super Trends is

- Source-available software for running your own market analysis. It is not a
  service, and the project publishes no picks.
- It is not investment advice, not a recommendation tailored to you, and not an
  offer to buy or sell any security. The algorithm can be wrong. See
  [DISCLAIMER.md](DISCLAIMER.md).
- It is not a broker. It places no live orders.
- The operator of an instance can opt in to simulated paper trades on an Alpaca
  paper account. This is off by default, involves no real money, and is a test
  of the algorithm, not a service. Brokerage keys for it stay on the server
  (environment or a Kubernetes Secret); the UI never asks for them. The
  operator is responsible for their own Alpaca account and Alpaca's terms. See
  [docs/RISK_AND_TRADING.md](docs/RISK_AND_TRADING.md).

## Your use

- You may use, copy, and change the software for noncommercial purposes under the
  license. Commercial use needs a separate license; see [COMMERCIAL.md](COMMERCIAL.md).
- Anyone you share the software with must receive the license terms and the line
  "Copyright Serverless Ventures LLC. Noncommercial use only."
- You need your own market data license. The project distributes no market data,
  and your data vendor's terms decide what you may display or share.
- You are responsible for your own decisions and for any instance you run,
  including who can reach it.
- Before giving others access to a running instance, sharing its picks publicly,
  or charging for them, talk to a securities lawyer.

## No warranty

The software is provided as is, without warranty of any kind, as stated in the
license. Serverless Ventures LLC is not liable for losses from using it.

## Changes

These terms may change with a new release. The version in the source repository
at the release you run applies to that release.

© 2026 Serverless Ventures LLC. All rights reserved.
