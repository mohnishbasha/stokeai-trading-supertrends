// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { bandSide } from "./bands";

describe("lib/bands (DESIGN section 7)", () => {
  it.each([
    ["Strong Buy", "buy", undefined],
    ["Buy", "buy", undefined],
    ["Neutral, leaning up", "neutral", "up"],
    ["Neutral, leaning down", "neutral", "down"],
    ["Sell", "sell", undefined],
    ["Strong Sell", "sell", undefined],
    ["something new", "neutral", undefined],
    [null, "neutral", undefined],
  ])("maps %s to side %s", (band, side, lean) => {
    expect(bandSide(band)).toEqual({ side, lean });
  });
});
