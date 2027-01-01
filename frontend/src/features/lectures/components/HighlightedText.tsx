import { Fragment } from 'react';
import { buildHighlightedParts } from '../lib/transcript';

interface HighlightedTextProps {
  text: string;
  query: string;
}

/** Render transcript text as escaped React text, with safe <mark> matches. */
export function HighlightedText({ text, query }: HighlightedTextProps) {
  const parts = buildHighlightedParts(text, query);

  return (
    <>
      {parts.map((part, index) =>
        part.highlighted ? (
          <mark
            key={`${index}-${part.text.length}`}
            className="rounded-sm bg-amber-200 px-0.5 text-slate-950 dark:bg-amber-400/35 dark:text-amber-50"
          >
            {part.text}
          </mark>
        ) : (
          <Fragment key={`${index}-${part.text.length}`}>{part.text}</Fragment>
        ),
      )}
    </>
  );
}
