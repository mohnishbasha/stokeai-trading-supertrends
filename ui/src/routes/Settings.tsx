// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId, useState, type FormEvent } from "react";
import { Button } from "../components/Button";
import { Disclaimer } from "../components/Disclaimer";
import { useScoringConfig } from "../lib/api/hooks";
import { TOKEN_WARNING, tokenStatusText, useUiStore, type Theme } from "../store/ui";
import { AlpacaSection } from "./AlpacaSection";
import { ConfigSection } from "./ConfigSection";
import { Page } from "./page";
import { ProvidersSection } from "./ProvidersSection";

const THEMES: ReadonlyArray<{ value: Theme; label: string }> = [
  { value: "dark", label: "Dark" },
  { value: "light", label: "Light" },
  { value: "system", label: "System" },
];

/** Token entry (TS-UI-003). The input is cleared on save; the token is never rendered. */
function TokenSection() {
  const token = useUiStore((s) => s.token);
  const tokenStorage = useUiStore((s) => s.tokenStorage);
  const setToken = useUiStore((s) => s.setToken);
  const clearToken = useUiStore((s) => s.clearToken);
  const acknowledge = useUiStore((s) => s.acknowledgeTokenWarning);
  const [value, setValue] = useState("");
  const [remember, setRemember] = useState(tokenStorage === "local");
  const ids = { heading: useId(), input: useId(), warning: useId() };

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (remember) acknowledge();
    setToken(value, { remember });
    setValue("");
  };

  return (
    <section aria-labelledby={ids.heading} className="card">
      <h2 id={ids.heading} className="card__heading">
        Super Trends API token
      </h2>
      <p>
        This token lets this browser run, add, and remove in Super Trends. It is NOT the Alpaca key: Alpaca keys are set on the server
        only (see Alpaca below).
      </p>
      <p>{tokenStatusText({ token, tokenStorage })}</p>
      {token === null ? <p>Read-only mode: you can view everything but cannot run, add, or remove.</p> : null}
      <form onSubmit={save} className="settings__form">
        <label htmlFor={ids.input}>API token</label>
        <input
          id={ids.input}
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
        <label>
          <input type="checkbox" checked={remember} aria-describedby={ids.warning} onChange={(e) => setRemember(e.target.checked)} />
          Remember this token in this browser
        </label>
        <p id={ids.warning} className="settings__warning">
          {TOKEN_WARNING}
        </p>
        <Button label="Save token" variant="primary" type="submit" />
        <Button label="Clear token" variant="quiet" onClick={clearToken} />
      </form>
    </section>
  );
}

function ThemeSection() {
  const theme = useUiStore((s) => s.theme);
  const setTheme = useUiStore((s) => s.setTheme);
  return (
    <fieldset className="card settings__theme">
      <legend>Theme</legend>
      {THEMES.map((option) => (
        <label key={option.value}>
          <input type="radio" name="theme" value={option.value} checked={theme === option.value} onChange={() => setTheme(option.value)} />
          {option.label}
        </label>
      ))}
    </fieldset>
  );
}

function AboutSection() {
  const config = useScoringConfig();
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="card">
      <h2 id={headingId} className="card__heading">
        About
      </h2>
      {config.data !== undefined ? (
        <p className="mono">
          Scoring config version {config.data.version}, hash {config.data.hash}
        </p>
      ) : config.isError ? (
        <p>The scoring config could not be loaded.</p>
      ) : (
        <p>Loading the scoring config.</p>
      )}
      <Disclaimer variant="short" />
    </section>
  );
}

export function Settings() {
  return (
    <Page title="Settings">
      <TokenSection />
      <ThemeSection />
      <ConfigSection />
      <ProvidersSection />
      <AlpacaSection />
      <AboutSection />
    </Page>
  );
}
