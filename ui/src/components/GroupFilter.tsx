// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { useId } from "react";
import { Link } from "react-router";

type Props = {
  groups: ReadonlyArray<{ slug: string; name: string }>;
  selected: string | null;
  onChange: (slug: string | null) => void;
};

const ALL = "";

/** DESIGN C-24. A native select, so arrow keys and screen readers work without extra code. */
export function GroupFilter({ groups, selected, onChange }: Props) {
  const id = useId();
  if (groups.length === 0) {
    return (
      <p className="group-filter">
        <span>No groups yet.</span> <Link to="/watchlist">Add a group on the Watchlist screen.</Link>
      </p>
    );
  }
  return (
    <div className="group-filter">
      <label htmlFor={id}>Group</label>
      <select
        id={id}
        value={selected ?? ALL}
        onChange={(event) => onChange(event.target.value === ALL ? null : event.target.value)}
      >
        <option value={ALL}>All</option>
        {groups.map((g) => (
          <option key={g.slug} value={g.slug}>
            {g.name}
          </option>
        ))}
      </select>
    </div>
  );
}
