// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { Button } from "./Button";
import { Glyph, type Shape } from "./Glyph";

type Props = {
  title: string;
  body?: string;
  action?: { label: string; onClick: () => void };
  icon?: Shape;
};

/** DESIGN C-10. Quiet: a simple icon, a title, one sentence and an optional next step. */
export function EmptyState({ title, body, action, icon }: Props) {
  return (
    <div className="empty" role="status">
      {icon !== undefined ? <Glyph shape={icon} size={20} /> : null}
      <p className="empty__title">{title}</p>
      {body !== undefined ? <p className="empty__body">{body}</p> : null}
      {action !== undefined ? <Button label={action.label} onClick={action.onClick} /> : null}
    </div>
  );
}
