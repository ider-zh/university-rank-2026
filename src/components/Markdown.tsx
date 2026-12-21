import { Fragment } from 'react';
import { inlineTokens, parseMarkdown } from '../lib/school-profile.mjs';
import type { InlineToken } from '../lib/school-profile-types';

function Inline({ tokens }: { tokens: InlineToken[] }) {
  return (
    <>
      {tokens.map((token, index) => {
        if (token.type === 'strong') return <strong key={index}>{token.value}</strong>;
        if (token.type === 'em') return <em key={index}>{token.value}</em>;
        return <Fragment key={index}>{token.value}</Fragment>;
      })}
    </>
  );
}

/**
 * Renders the restricted Markdown subset as React text nodes. No HTML is ever
 * injected, so a malformed profile cannot introduce markup or scripts.
 */
export default function Markdown({ text, className }: { text: string; className?: string }) {
  const blocks = parseMarkdown(text);
  return (
    <div className={className}>
      {blocks.map((block, blockIndex) => (
        <p key={blockIndex} className={blockIndex > 0 ? 'mt-4' : undefined}>
          {block.lines.map((line, lineIndex) => (
            <Fragment key={lineIndex}>
              {lineIndex > 0 && <br />}
              <Inline tokens={line} />
            </Fragment>
          ))}
        </p>
      ))}
    </div>
  );
}

/** Single-line value with hard breaks, used inside infobox rows. */
export function MarkdownLines({ text }: { text: string }) {
  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  return (
    <>
      {lines.map((line, index) => (
        <Fragment key={index}>
          {index > 0 && <br />}
          <Inline tokens={inlineTokens(line)} />
        </Fragment>
      ))}
    </>
  );
}