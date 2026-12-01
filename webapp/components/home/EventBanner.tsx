"use client";

import { useState } from "react";

// Static example of the campus event alerts participants asked for.
export default function EventBanner() {
  const [dismissed, setDismissed] = useState(false);

  if (dismissed) return null;

  // The dismiss button floats right so the message can use the full width below it.
  // Side-by-side columns left only a few characters per line with large text (phone
  // font settings), breaking words apart (WCAG 1.4.4). The button is sized in px (still
  // a 44px target) so it stays about one line tall when text is enlarged; a word that
  // doesn't fit beside it moves below it instead of being split. Only the message is
  // the status region, so the button isn't read out as part of it.
  return (
    <div className="flow-root rounded-2xl border border-amber-300 bg-amber-50 p-4 text-amber-950">
      <button
        type="button"
        onClick={() => setDismissed(true)}
        aria-label="Dismiss alert"
        className="float-right -m-2 ml-2 flex h-[44px] w-[44px] items-center justify-center rounded-lg text-xl leading-none text-amber-900 hover:bg-amber-100"
      >
        ×
      </button>

      <p role="status" className="text-sm leading-6">
        <span aria-hidden="true" className="mr-1 text-lg leading-none">
          ⚠
        </span>{" "}
        <span className="font-bold">Basketball tonight at Thomas &amp; Mack, 7 PM.</span>{" "}
        Expect garages near the arena to fill early this evening.
      </p>
    </div>
  );
}
