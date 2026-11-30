"use client";

import {
  CitationPart,
  type CitationFlag,
} from "@/components/workspace/citation-part";
import type { Citation } from "@/lib/validation/rag-stream";
import {
  citationClaimIndexFromHref,
  citationLabelFromHref,
  citationRemarkPlugin,
} from "@/lib/citation-markdown";
import { MessageResponse } from "@/components/ai-elements/message";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export function MarkdownCitationResponse({
  citationFlags,
  citations,
  isStreaming,
  active,
  activeCitationId,
  className,
  onCitationClick,
  messageId,
  text,
}: {
  active: boolean;
  activeCitationId: string | null;
  /** Flags keyed by claim index, for markers tagged `[Sx!i]`. */
  citationFlags?: ReadonlyMap<number, CitationFlag>;
  className?: string;
  citations: Citation[];
  isStreaming: boolean;
  onCitationClick: (
    citation: Citation,
    citations: Citation[],
    messageId: string,
  ) => void;
  messageId: string;
  text: string;
}) {
  const citationByLabel = new Map(
    citations.map((citation) => [citation.label, citation]),
  );

  return (
    <MessageResponse
      className={cn(className)}
      components={{
        a: ({ children, href, node: _node, ...props }) => {
          void _node;
          const label = citationLabelFromHref(href);
          const citation = label ? citationByLabel.get(label) : undefined;
          const claimIndex = citationClaimIndexFromHref(href);
          return citation ? (
            <CitationPart
              active={active && activeCitationId === citation.id}
              citation={citation}
              flag={claimIndex === null ? undefined : citationFlags?.get(claimIndex)}
              onClick={() => onCitationClick(citation, citations, messageId)}
            />
          ) : (
            <a href={href} {...props}>
              {children as ReactNode}
            </a>
          );
        },
      }}
      isAnimating={isStreaming}
      remarkPlugins={[citationRemarkPlugin(new Set(citations.map((citation) => citation.label)))]}
    >
      {text}
    </MessageResponse>
  );
}
