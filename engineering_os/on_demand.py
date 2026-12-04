"""Bounded candidate matching for an already authorized engineering route."""

from collections import defaultdict


class AmbiguousMatch(ValueError):
    """The request explicitly matches more than one scoped skill."""


class Index:
    """Index literal token groups without loading instructions or tool code."""

    def __init__(self, rows):
        self.rows = {}
        self.postings = defaultdict(set)
        for row in rows:
            identifier = row["id"]
            if identifier in self.rows:
                raise ValueError(f"duplicate on-demand identifier: {identifier}")
            groups = tuple(frozenset(group) for group in row["triggers"])
            if not groups or not all(groups):
                raise ValueError(f"missing match groups for {identifier}")
            self.rows[identifier] = (groups, row)
            for word in groups[0]:
                self.postings[word].add(identifier)

    def select(self, tokens, intent, *, require_unique=False):
        words = set(tokens)
        candidates = set().union(*(self.postings.get(word, ()) for word in words))
        matched = []
        for name in sorted(candidates):
            groups, row = self.rows[name]
            if intent in row["intents"] and all(group & words for group in groups):
                matched.append(row)
                if len(matched) > 1:
                    if require_unique:
                        raise AmbiguousMatch("request matches more than one scoped skill")
                    return None
        return matched[0] if matched else None
