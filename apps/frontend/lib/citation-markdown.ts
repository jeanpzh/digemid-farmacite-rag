import { visitParents } from "unist-util-visit-parents";
import type { PhrasingContent, Root, Text } from "mdast";

// `[S2]`, or `[S2!3]` when the marker belongs to flagged claim #3
// (see annotateFlaggedMarkers in lib/verification-status.ts).
const citationMarkerPattern = /\[(S\d+)(?:!(\d+))?\]/g;
const citationLinkPrefix = "#citation-";

export function citationLabelFromHref(href: unknown) {
  if (typeof href !== "string" || !href.startsWith(citationLinkPrefix)) {
    return null;
  }
  return href.slice(citationLinkPrefix.length).split("!")[0];
}

export function citationClaimIndexFromHref(href: unknown) {
  if (typeof href !== "string" || !href.startsWith(citationLinkPrefix)) {
    return null;
  }
  const [, index] = href.slice(citationLinkPrefix.length).split("!");
  return index === undefined ? null : Number(index);
}

export function citationRemarkPlugin(labels: ReadonlySet<string>) {
  return () => (tree: Root) => {
    visitParents(tree, "text", (node: Text, ancestors) => {
      const parent = ancestors.at(-1) as
        | { children: PhrasingContent[] }
        | undefined;
      const insideProtectedNode = ancestors.some(
        (ancestor) =>
          ancestor.type === "link" || ancestor.type === "linkReference",
      );
      if (insideProtectedNode || !parent) {
        return;
      }

      const index = parent.children.indexOf(node);
      if (index < 0) {
        return;
      }

      const replacements: PhrasingContent[] = [];
      let cursor = 0;
      for (const match of node.value.matchAll(citationMarkerPattern)) {
        const label = match[1];
        const start = match.index ?? 0;
        if (!labels.has(label)) {
          continue;
        }
        if (start > cursor) {
          replacements.push({ type: "text", value: node.value.slice(cursor, start) });
        }
        const claimIndex = match[2];
        replacements.push({
          type: "link",
          url: `${citationLinkPrefix}${label}${claimIndex ? `!${claimIndex}` : ""}`,
          children: [{ type: "text", value: `[${label}]` }],
        });
        cursor = start + match[0].length;
      }

      if (cursor === 0) {
        return;
      }
      if (cursor < node.value.length) {
        replacements.push({ type: "text", value: node.value.slice(cursor) });
      }
      parent.children.splice(index, 1, ...replacements);
    });
  };
}
